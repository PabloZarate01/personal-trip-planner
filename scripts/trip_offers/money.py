"""Show prices in the traveler's own currency, with a rate the user sets. Pure functions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from trip_offers.models import Fare


@dataclass(frozen=True, slots=True)
class ExchangeRates:
    """How many units of ``target`` one unit of each other currency is worth.

    ``as_of`` is when the user last checked the rates, shown next to converted prices.
    """

    target: str
    rates: Mapping[str, Decimal] = field(default_factory=dict)
    as_of: date | None = None


def convert(fare: Fare, rates: ExchangeRates) -> Fare | None:
    """The fare in ``rates.target``, rounded to whole units, or None if there's no rate."""
    if fare.currency == rates.target:
        return fare
    rate = rates.rates.get(fare.currency)
    if rate is None or rate <= 0:
        return None
    amount = (fare.amount * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return Fare(amount, rates.target, fare.label)
