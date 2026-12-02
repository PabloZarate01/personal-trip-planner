from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.test_filters_output import make_offer
from trip_offers.filters import OfferFilter, trip_lengths
from trip_offers.models import DateRange, Fare, Offer
from trip_offers.money import ExchangeRates, convert

APRIL = DateRange(date(2027, 4, 22), date(2027, 4, 28))


def _dated(depart: tuple[int, int], back: tuple[int, int]) -> Offer:
    return make_offer(
        origin="Guadalajara, Mexico",
        destination="Tokyo, Japan",
        tags=(),
        depart_window=DateRange(date(2027, 4, depart[0]), date(2027, 4, depart[1])),
        return_window=DateRange(date(2027, 4, back[0]), date(2027, 4, back[1])),
    )


def test_aliases_find_the_gdl_tokyo_offer() -> None:
    offer = _dated((20, 23), (27, 30))
    for origin, destination in [("GDL", "NRT"), ("Guadalajara", "Tokio"), ("Jalisco", "Japón")]:
        assert OfferFilter(origin=origin, destination=destination).matches(offer)
    assert not OfferFilter(origin="MEX").matches(offer)


def test_date_windows() -> None:
    offer = _dated((20, 23), (27, 30))
    assert OfferFilter(depart_between=APRIL, return_between=APRIL).matches(offer)
    late = DateRange(date(2027, 5, 1), date(2027, 5, 9))
    assert OfferFilter(depart_between=late).judge(offer) == "excluded"


def test_trip_lengths_count_both_ends() -> None:
    assert trip_lengths(_dated((22, 22), (28, 28))) == (7, 7)
    assert trip_lengths(_dated((20, 23), (27, 30))) == (5, 11)
    assert trip_lengths(make_offer()) is None


@pytest.mark.parametrize(
    ("min_days", "max_days", "verdict"),
    [(7, 7, "match"), (12, None, "excluded"), (None, 4, "excluded"), (3, 20, "match")],
)
def test_duration(min_days: int | None, max_days: int | None, verdict: str) -> None:
    offer = _dated((20, 23), (27, 30))
    assert OfferFilter(min_days=min_days, max_days=max_days).judge(offer) == verdict


def test_offers_without_dates_are_unconfirmed_not_dropped() -> None:
    undated = make_offer(origin="Guadalajara", destination="Tokyo")
    dated = _dated((22, 22), (28, 28))
    other = make_offer(origin="Guadalajara", destination="Lisbon")
    offer_filter = OfferFilter(destination="Tokio", depart_between=APRIL, min_days=7)
    assert offer_filter.judge(undated) == "unconfirmed"
    assert offer_filter.split([undated, dated, other]) == ([dated], [undated])
    assert offer_filter.apply([undated, dated]) == [dated]


def test_place_and_price_filters_win_over_missing_dates() -> None:
    offer_filter = OfferFilter(destination="Tokyo", depart_between=APRIL)
    assert offer_filter.judge(make_offer(destination="Lisbon")) == "excluded"
    assert OfferFilter(max_price=Decimal(1), depart_between=APRIL).judge(make_offer()) == "excluded"


def test_date_range_rejects_backwards_ranges() -> None:
    with pytest.raises(ValueError, match="before"):
        DateRange(date(2027, 4, 28), date(2027, 4, 22))


RATES = ExchangeRates("MXN", {"USD": Decimal("18.6")}, as_of=date(2026, 11, 16))


@pytest.mark.parametrize(
    ("fare", "expected"),
    [
        (Fare(Decimal(330), "USD", "Basic"), Fare(Decimal(6138), "MXN", "Basic")),
        (Fare(Decimal("100.03"), "USD"), Fare(Decimal(1861), "MXN")),  # 1860.558 rounds up.
        (Fare(Decimal(9000), "MXN"), Fare(Decimal(9000), "MXN")),
        (Fare(Decimal(500), "EUR"), None),  # No rate set for EUR.
    ],
)
def test_convert(fare: Fare, expected: Fare | None) -> None:
    assert convert(fare, RATES) == expected


def test_convert_ignores_non_positive_rates() -> None:
    assert convert(Fare(Decimal(1), "USD"), ExchangeRates("MXN", {"USD": Decimal(0)})) is None
