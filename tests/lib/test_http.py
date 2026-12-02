from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from tests.conftest import FakeSleep
from trip_offers.lib.cache import DiskCache
from trip_offers.lib.http import (
    BlockedError,
    DisallowedByRobotsError,
    FetchError,
    PoliteClient,
    build_user_agent,
)

BASE = "https://deals.example"
ROBOTS = "User-agent: *\nDisallow: /private/\n"
CHALLENGE = (
    "<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
    "<body><script>window._cf_chl_opt={}</script></body></html>"
)


@pytest.fixture
def cache(tmp_path: Path) -> DiskCache:
    with DiskCache(tmp_path / "http.sqlite") as cache:
        yield cache


@pytest.fixture
def client(cache: DiskCache, fake_sleep: FakeSleep) -> PoliteClient:
    with PoliteClient(cache=cache, min_interval=0, sleep=fake_sleep) as client:
        yield client


@pytest.fixture
def mock() -> respx.MockRouter:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.get("/robots.txt").respond(200, text=ROBOTS)
        yield router


def test_fetches_and_sends_user_agent(client: PoliteClient, mock: respx.MockRouter) -> None:
    route = mock.get("/deals/").respond(200, text="ok")
    assert client.get_text(f"{BASE}/deals/", ttl=60) == "ok"
    assert route.calls.last.request.headers["User-Agent"].startswith("personal-trip-planner/")


def test_second_call_is_served_from_cache(client: PoliteClient, mock: respx.MockRouter) -> None:
    route = mock.get("/deals/").respond(200, text="ok")
    client.get_text(f"{BASE}/deals/", ttl=60)
    client.get_text(f"{BASE}/deals/", ttl=60)
    assert route.call_count == 1


def test_cached_page_keeps_original_fetch_time(
    client: PoliteClient, mock: respx.MockRouter
) -> None:
    mock.get("/deals/").respond(200, text="ok")
    fresh = client.get_page(f"{BASE}/deals/", ttl=60)
    cached = client.get_page(f"{BASE}/deals/", ttl=60)
    assert (fresh.from_cache, cached.from_cache) == (False, True)
    assert abs((cached.fetched_at - fresh.fetched_at).total_seconds()) < 1
    assert cached.fetched_at.tzinfo is not None


def test_use_cache_false_refetches(client: PoliteClient, mock: respx.MockRouter) -> None:
    route = mock.get("/deals/").mock(
        side_effect=[httpx.Response(200, text="one"), httpx.Response(200, text="two")]
    )
    client.get_text(f"{BASE}/deals/", ttl=60)
    assert client.get_text(f"{BASE}/deals/", ttl=60, use_cache=False) == "two"
    assert route.call_count == 2


def test_robots_disallow_raises_without_request(
    client: PoliteClient, mock: respx.MockRouter
) -> None:
    route = mock.get("/private/x").respond(200, text="secret")
    with pytest.raises(DisallowedByRobotsError):
        client.get_text(f"{BASE}/private/x", ttl=60)
    assert route.call_count == 0


def test_retries_on_503_honoring_retry_after(
    client: PoliteClient, mock: respx.MockRouter, fake_sleep: FakeSleep
) -> None:
    mock.get("/deals/").mock(
        side_effect=[
            httpx.Response(503, headers={"Retry-After": "7"}),
            httpx.Response(200, text="ok"),
        ]
    )
    assert client.get_text(f"{BASE}/deals/", ttl=60) == "ok"
    assert 7.0 in fake_sleep.calls


def test_gives_up_after_max_retries(cache: DiskCache, fake_sleep: FakeSleep) -> None:
    with (
        respx.mock(base_url=BASE) as mock,
        PoliteClient(cache=cache, min_interval=0, max_retries=2, sleep=fake_sleep) as client,
    ):
        mock.get("/robots.txt").respond(200, text=ROBOTS)
        route = mock.get("/deals/").respond(500)
        with pytest.raises(FetchError, match="3 attempts"):
            client.get_text(f"{BASE}/deals/", ttl=60)
    assert route.call_count == 3
    assert fake_sleep.calls == [2.0, 4.0]


def test_does_not_retry_404(client: PoliteClient, mock: respx.MockRouter) -> None:
    route = mock.get("/gone/").respond(404)
    with pytest.raises(FetchError, match="404"):
        client.get_text(f"{BASE}/gone/", ttl=60)
    assert route.call_count == 1


def test_bot_challenge_raises_blocked(client: PoliteClient, mock: respx.MockRouter) -> None:
    route = mock.get("/deals/").respond(403, html=CHALLENGE)
    with pytest.raises(BlockedError, match="not bypassing"):
        client.get_text(f"{BASE}/deals/", ttl=60)
    assert route.call_count == 1


def test_challenge_is_not_cached(
    client: PoliteClient, cache: DiskCache, mock: respx.MockRouter
) -> None:
    mock.get("/deals/").respond(403, html=CHALLENGE)
    with pytest.raises(BlockedError):
        client.get_text(f"{BASE}/deals/", ttl=60)
    assert cache.get(f"{BASE}/deals/", ttl=60) is None


def test_robots_is_cached_on_disk(cache: DiskCache, fake_sleep: FakeSleep) -> None:
    with respx.mock(base_url=BASE) as mock:
        robots = mock.get("/robots.txt").respond(200, text=ROBOTS)
        mock.get("/a").respond(200, text="a")
        for _ in range(2):  # Two clients share the disk cache, as two CLI runs would.
            with PoliteClient(cache=cache, min_interval=0, sleep=fake_sleep) as client:
                client.get_text(f"{BASE}/a", ttl=0, use_cache=False)
    assert robots.call_count == 1


def test_user_agent_contact(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "(" not in build_user_agent()
    monkeypatch.setenv("TRIP_OFFERS_CONTACT", "https://example.org/me")
    assert build_user_agent().endswith("(+https://example.org/me)")
