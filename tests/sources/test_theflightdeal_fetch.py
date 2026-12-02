"""Fetching and the CLI, with the network mocked by fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from tests.conftest import FakeSleep, read_fixture
from trip_offers.cli import EXIT_OK, EXIT_REFUSED, main
from trip_offers.lib.cache import DiskCache
from trip_offers.lib.http import PoliteClient
from trip_offers.sources import FetchOptions, get_source
from trip_offers.sources.theflightdeal import BASE_URL

ROBOTS = "User-agent: *\nDisallow: /wp-admin/\n"


@pytest.fixture
def site() -> respx.MockRouter:
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as router:
        router.get("/robots.txt").respond(200, text=ROBOTS)
        router.get("/").respond(200, html=read_fixture("theflightdeal", "listing_page1.html"))
        router.get("/page/2/").respond(
            200, html=read_fixture("theflightdeal", "listing_page2.html")
        )
        router.get("/page/3/").respond(200, html=read_fixture("theflightdeal", "edge_cases.html"))
        yield router


@pytest.fixture
def client(tmp_path: Path, fake_sleep: FakeSleep) -> PoliteClient:
    with (
        DiskCache(tmp_path / "http.sqlite") as cache,
        PoliteClient(cache=cache, min_interval=0, sleep=fake_sleep) as client,
    ):
        yield client


def test_fetch_one_page(client: PoliteClient, site: respx.MockRouter) -> None:
    offers = get_source("theflightdeal").fetch(client, FetchOptions(pages=1))
    assert len(offers) == 5
    assert [call.request.url.path for call in site.calls] == ["/robots.txt", "/"]


def test_fetch_follows_older_posts_and_stops_at_last_page(
    client: PoliteClient, site: respx.MockRouter
) -> None:
    offers = get_source("theflightdeal").fetch(client, FetchOptions(pages=5))
    assert len(offers) == 5 + 4 + 3
    assert len({offer.url for offer in offers}) == len(offers)
    requested = [call.request.url.path for call in site.calls]
    assert requested == ["/robots.txt", "/", "/page/2/", "/page/3/"]


def test_fetch_uses_cache_on_second_run(client: PoliteClient, site: respx.MockRouter) -> None:
    source = get_source("theflightdeal")
    source.fetch(client, FetchOptions(pages=1))
    source.fetch(client, FetchOptions(pages=1))
    assert [call.request.url.path for call in site.calls] == ["/robots.txt", "/"]


def test_fetch_deduplicates_repeated_posts(client: PoliteClient) -> None:
    page1 = read_fixture("theflightdeal", "listing_page1.html")
    with respx.mock(base_url=BASE_URL) as router:
        router.get("/robots.txt").respond(200, text=ROBOTS)
        router.get("/").respond(200, html=page1)
        router.get("/page/2/").respond(200, html=page1)  # A post moved across pages.
        offers = get_source("theflightdeal").fetch(client, FetchOptions(pages=2))
    assert len(offers) == 5


def test_cli_json_with_filters(site: respx.MockRouter, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "fetch",
            "theflightdeal",
            "--pages",
            "2",
            "--min-interval",
            "0",
            "--to",
            "norway",
            "--max-price",
            "700",
            "--format",
            "json",
        ]
    )
    assert code == EXIT_OK
    data = json.loads(capsys.readouterr().out)
    assert [item["destination"] for item in data] == ["Trondheim, Norway"]
    assert data[0]["fares"][0] == {"amount": "655", "currency": "USD", "label": "Basic Economy"}


def test_cli_markdown(site: respx.MockRouter, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            [
                "fetch",
                "theflightdeal",
                "--min-interval",
                "0",
                "--from",
                "seattle",
                "--pages",
                "2",
                "--format",
                "markdown",
            ]
        )
        == EXIT_OK
    )
    out = capsys.readouterr().out
    assert "| 127 USD | Seattle <-> San Diego | Alaska Air | roundtrip | 2026-11-14 |" in out


def test_cli_refuses_bot_challenge(capsys: pytest.CaptureFixture[str]) -> None:
    challenge = "<html><head><title>Just a moment...</title></head></html>"
    with respx.mock(base_url=BASE_URL) as router:
        router.get("/robots.txt").respond(200, text=ROBOTS)
        router.get("/").respond(403, html=challenge)
        code = main(["fetch", "theflightdeal", "--min-interval", "0", "--no-cache"])
    assert code == EXIT_REFUSED
    assert "bot challenge" in capsys.readouterr().err


def test_cli_refuses_when_robots_disallows(capsys: pytest.CaptureFixture[str]) -> None:
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as router:
        router.get("/robots.txt").respond(200, text="User-agent: *\nDisallow: /\n")
        listing = router.get("/").respond(200, html="")
        code = main(["fetch", "theflightdeal", "--min-interval", "0", "--no-cache"])
    assert code == EXIT_REFUSED
    assert listing.call_count == 0
    assert "robots.txt disallows" in capsys.readouterr().err


def test_cli_lists_source(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["sources"]) == EXIT_OK
    names = [line.split()[0] for line in capsys.readouterr().out.splitlines()]
    assert names == ["manual", "theflightdeal"]


@pytest.mark.network
def test_live_listing_still_parses(tmp_path: Path) -> None:
    """Run with `pytest -m network` to check the live site still matches the parser."""
    with (
        DiskCache(tmp_path / "http.sqlite") as cache,
        PoliteClient(cache=cache) as client,
    ):
        try:
            offers = get_source("theflightdeal").fetch(client, FetchOptions(pages=1))
        except httpx.TransportError as exc:  # pragma: no cover - depends on the network
            pytest.skip(f"network unavailable: {exc}")
    assert offers, "no offers parsed from the live page"
    assert sum(1 for offer in offers if offer.fares) / len(offers) > 0.8


def test_cli_date_filters_hold_back_undated_offers(
    site: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["fetch", "theflightdeal", "--min-interval", "0", "--format", "json"]
    dates = ["--depart-between", "2027-04-22..2027-04-28", "--min-days", "5"]
    assert main([*args, *dates]) == EXIT_OK
    captured = capsys.readouterr()
    assert json.loads(captured.out) == []
    assert "5 matching offers publish no travel dates" in captured.err

    assert main([*args, *dates, "--include-undated"]) == EXIT_OK
    assert len(json.loads(capsys.readouterr().out)) == 5


def test_cli_suggests_more_pages_when_nothing_matches(
    site: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["fetch", "theflightdeal", "--min-interval", "0", "--to", "Atlantis"])
    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert "No offers found." in captured.out
    assert "try --pages 5" in captured.err


@pytest.mark.parametrize("value", ["2027-04-22", "2027-04-28..2027-04-22", "soon..later"])
def test_cli_rejects_bad_date_ranges(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["fetch", "theflightdeal", "--depart-between", value])
    assert "START..END" in capsys.readouterr().err
