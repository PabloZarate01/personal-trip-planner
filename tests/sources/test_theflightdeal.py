from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from tests.conftest import read_fixture
from trip_offers.models import Fare
from trip_offers.sources.theflightdeal import (
    BASE_URL,
    ParsedTitle,
    parse_date,
    parse_listing,
    parse_title,
)

FETCHED = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
PAGE2_URL = f"{BASE_URL}page/2/"


def listing(name: str, page_url: str = BASE_URL):
    html = read_fixture("theflightdeal", name)
    return parse_listing(html, page_url=page_url, fetched_at=FETCHED)


def usd(amount: int | str, label: str | None = None) -> Fare:
    return Fare(Decimal(amount), "USD", label)


# -- listing pages ---------------------------------------------------------------------


def test_page1_parses_every_deal_and_skips_featured_carousel() -> None:
    page = listing("listing_page1.html")
    assert len(page.offers) == 5
    assert all("real-time-newsletter" not in offer.url for offer in page.offers)
    assert page.next_url == PAGE2_URL


def test_page1_first_offer_fields() -> None:
    offer = listing("listing_page1.html").offers[0]
    assert offer.source == "theflightdeal"
    assert offer.title == (
        "Scandinavian Airlines: San Francisco – Trondheim, Norway. $655 (Basic Economy) / "
        "$735 (Regular Economy). Roundtrip, including all Taxes"
    )
    assert offer.url == (
        "https://www.theflightdeal.com/2026/11/15/scandinavian-airlines-san-francisco-trondheim-"
        "norway-655-basic-economy-735-regular-economy-roundtrip-including-all-taxes/"
    )
    assert offer.carrier == "Scandinavian Airlines"
    assert offer.origin == "San Francisco"
    assert offer.destination == "Trondheim, Norway"
    assert offer.both_directions is False
    assert offer.trip_type == "roundtrip"
    assert offer.fares == (usd(655, "Basic Economy"), usd(735, "Regular Economy"))
    assert offer.lowest_fare == usd(655, "Basic Economy")
    assert offer.published_on == date(2026, 11, 15)
    assert offer.tags == ("San Francisco",)
    assert offer.fetched_at == FETCHED


def test_page1_special_cases() -> None:
    by_origin = {offer.origin: offer for offer in listing("listing_page1.html").offers}
    assert by_origin["New York"].fares == (usd(841),)  # Single fare, no label.
    assert by_origin["Philadelphia"].both_directions is True
    assert by_origin["Philadelphia"].destination == "Monterey, California"
    assert by_origin["Los Angeles"].destination == "Gdansk, Poland"  # Double space in source.
    assert by_origin["Washington D.C."].destination == "Gothenburg, Sweden"  # Period in route.


def test_page2_series_prefix_and_thousands() -> None:
    page = listing("listing_page2.html", PAGE2_URL)
    assert page.next_url == f"{BASE_URL}page/3/"
    shorthaul, united, jetblue, alaska = page.offers

    assert shorthaul.carrier == "Delta"
    assert (shorthaul.origin, shorthaul.destination) == ("Philadelphia", "Atlanta")
    assert shorthaul.both_directions is True
    assert shorthaul.tags == ("Other Cities", "Philadelphia", "The Shorthaul")

    assert united.fares[1] == usd(1119, "Regular Economy")
    assert jetblue.destination == "St. Maarten"
    assert jetblue.published_on == date(2026, 11, 13)
    assert alaska.carrier == "Alaska Air"


def test_edge_cases() -> None:
    page = listing("edge_cases.html", f"{BASE_URL}page/9/")
    assert page.next_url is None
    assert [offer.url for offer in page.offers] == [
        "https://www.theflightdeal.com/2026/11/01/example-air-madrid-lisbon/",
        "https://www.theflightdeal.com/2026/10/30/site-news/",
        "https://www.theflightdeal.com/2026/10/29/x/",
    ]
    one_way, news, calgary = page.offers

    assert one_way.trip_type == "one-way"
    assert one_way.fares == (Fare(Decimal("49.99"), "EUR"),)
    assert one_way.tags == ()

    assert news.title == "Site News: our newsletter has moved"
    assert (news.carrier, news.origin, news.fares, news.published_on) == (None, None, (), None)
    assert news.tags == ("Site News",)

    assert calgary.fares == (Fare(Decimal(199), "CAD"),)
    assert calgary.published_on is None


def test_empty_or_unrelated_html() -> None:
    page = parse_listing(
        "<html><body><p>Maintenance</p></body></html>", page_url=BASE_URL, fetched_at=FETCHED
    )
    assert page.offers == []
    assert page.next_url is None


# -- headline and date parsing -----------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Korean Air: Dallas – Beijing, China. $908. Roundtrip, including all Taxes",
            ParsedTitle("Korean Air", "Dallas", "Beijing, China", False, "roundtrip", (usd(908),)),
        ),
        (
            "United: Seattle - Reykjavik, Iceland. $491 (Basic Economy) / $731 (Regular "
            "Economy). Roundtrip, including all Taxes",
            ParsedTitle(
                "United",
                "Seattle",
                "Reykjavik, Iceland",
                False,
                "roundtrip",
                (usd(491, "Basic Economy"), usd(731, "Regular Economy")),
            ),
        ),
        (
            "Example: Winston-Salem – Boston (and vice versa). $99.50. Oneway",
            ParsedTitle("Example", "Winston-Salem", "Boston", True, "one-way", (usd("99.50"),)),
        ),
        ("Site News: something happened", ParsedTitle()),
        ("No colon at all. $100. Roundtrip", ParsedTitle()),
    ],
)
def test_parse_title(title: str, expected: ParsedTitle) -> None:
    assert parse_title(title) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("November 15, 2026", date(2026, 11, 15)),
        ("  May 1,   2026\t", date(2026, 5, 1)),
        ("february 29, 2028", date(2028, 2, 29)),
        ("February 30, 2026", None),
        ("15/11/2026", None),
        ("", None),
    ],
)
def test_parse_date(text: str, expected: date | None) -> None:
    assert parse_date(text) == expected
