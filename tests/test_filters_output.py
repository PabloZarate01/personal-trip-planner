from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from trip_offers.filters import OfferFilter
from trip_offers.models import Fare, Offer
from trip_offers.output import render

FETCHED = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def make_offer(**overrides: object) -> Offer:
    fields: dict[str, object] = {
        "source": "test",
        "title": "Carrier: Here – There. $100. Roundtrip",
        "url": "https://deals.example/a",
        "fetched_at": FETCHED,
        "carrier": "Carrier",
        "origin": "Philadelphia",
        "destination": "Monterey, California",
        "trip_type": "roundtrip",
        "fares": (Fare(Decimal(444), "USD", "Regular"), Fare(Decimal(314), "USD", "Basic")),
        "published_on": date(2026, 11, 15),
        "tags": ("PHL",),
    }
    fields.update(overrides)
    return Offer(**fields)  # type: ignore[arg-type]


def test_lowest_fare() -> None:
    assert make_offer().lowest_fare == Fare(Decimal(314), "USD", "Basic")
    assert make_offer(fares=()).lowest_fare is None


@pytest.mark.parametrize(
    ("offer_filter", "expected"),
    [
        (OfferFilter(origin="phila"), True),
        (OfferFilter(origin="phl"), True),  # Matches a tag.
        (OfferFilter(origin="monterey"), False),
        (OfferFilter(destination="california"), True),
        (OfferFilter(max_price=Decimal(314)), True),
        (OfferFilter(max_price=Decimal(313)), False),
    ],
)
def test_filter(offer_filter: OfferFilter, expected: bool) -> None:
    assert offer_filter.matches(make_offer()) is expected


def test_filter_both_directions_matches_either_end() -> None:
    offer = make_offer(both_directions=True)
    assert OfferFilter(origin="monterey").matches(offer)
    assert OfferFilter(destination="philadelphia").matches(offer)


def test_max_price_excludes_offers_without_fares() -> None:
    assert not OfferFilter(max_price=Decimal(1_000)).matches(make_offer(fares=()))


def test_render_json_round_trips() -> None:
    [data] = json.loads(render([make_offer()], "json"))
    assert data["fares"][1] == {"amount": "314", "currency": "USD", "label": "Basic"}
    assert data["published_on"] == "2026-11-15"
    assert data["fetched_at"] == "2026-11-16T12:00:00+00:00"


def test_render_table() -> None:
    lines = render([make_offer()], "table").splitlines()
    assert lines[0].startswith("Lowest price")
    assert "314 USD" in lines[2]
    assert "Philadelphia -> Monterey, California" in lines[2]


def test_render_markdown_escapes_pipes() -> None:
    text = render([make_offer(carrier="A|B")], "markdown")
    assert "A\\|B" in text
    assert "[test](https://deals.example/a)" in text
    assert "must be verified before booking" in text


def test_render_empty() -> None:
    assert render([], "table") == "No offers found."
    assert render([], "json") == "[]"


def test_render_unknown_format() -> None:
    with pytest.raises(ValueError, match="unknown format"):
        render([], "xml")
