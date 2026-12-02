"""Filters applied to offers after fetching, the same way for every source.

Origin and destination are matched through ``places``, so "GDL", "Guadalajara" and
"Jalisco" find the same offers. Date filters can't judge offers whose source publishes
no travel dates; those are reported as ``unconfirmed`` instead of being dropped.
All functions are pure.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from trip_offers.models import DateRange, Offer
from trip_offers.places import text_matches_place

Verdict = Literal["match", "unconfirmed", "excluded"]


@dataclass(frozen=True, slots=True)
class OfferFilter:
    origin: str | None = None
    destination: str | None = None
    max_price: Decimal | None = None
    depart_between: DateRange | None = None
    return_between: DateRange | None = None
    min_days: int | None = None  # Trip length, counting the departure and return days.
    max_days: int | None = None

    @property
    def has_date_filters(self) -> bool:
        return any(
            value is not None
            for value in (self.depart_between, self.return_between, self.min_days, self.max_days)
        )

    def judge(self, offer: Offer) -> Verdict:
        """``match``, ``excluded``, or ``unconfirmed`` when only missing dates stop a match."""
        if self.origin and not _any_match(self.origin, _origin_fields(offer)):
            return "excluded"
        if self.destination and not _any_match(self.destination, _destination_fields(offer)):
            return "excluded"
        if self.max_price is not None:
            lowest = offer.lowest_fare
            if lowest is None or lowest.amount > self.max_price:
                return "excluded"
        return self._judge_dates(offer)

    def matches(self, offer: Offer) -> bool:
        return self.judge(offer) == "match"

    def apply(self, offers: Iterable[Offer]) -> list[Offer]:
        return [offer for offer in offers if self.matches(offer)]

    def split(self, offers: Iterable[Offer]) -> tuple[list[Offer], list[Offer]]:
        """Offers that match, and offers that would match if they had travel dates."""
        matched: list[Offer] = []
        unconfirmed: list[Offer] = []
        for offer in offers:
            verdict = self.judge(offer)
            if verdict == "match":
                matched.append(offer)
            elif verdict == "unconfirmed":
                unconfirmed.append(offer)
        return matched, unconfirmed

    def _judge_dates(self, offer: Offer) -> Verdict:
        unknown = False
        if self.depart_between is not None:
            if offer.depart_window is None:
                unknown = True
            elif not offer.depart_window.overlaps(self.depart_between):
                return "excluded"
        if self.return_between is not None:
            if offer.return_window is None:
                unknown = True
            elif not offer.return_window.overlaps(self.return_between):
                return "excluded"
        if self.min_days is not None or self.max_days is not None:
            lengths = trip_lengths(offer)
            if lengths is None:
                unknown = True
            else:
                shortest, longest = lengths
                if self.min_days is not None and longest < self.min_days:
                    return "excluded"
                if self.max_days is not None and shortest > self.max_days:
                    return "excluded"
        return "unconfirmed" if unknown else "match"


def trip_lengths(offer: Offer) -> tuple[int, int] | None:
    """Shortest and longest possible trip in days (both ends counted), if dates are known."""
    if offer.depart_window is None or offer.return_window is None:
        return None
    shortest = (offer.return_window.start - offer.depart_window.end).days + 1
    longest = (offer.return_window.end - offer.depart_window.start).days + 1
    if longest < 1:
        return None
    return max(shortest, 1), longest


def _origin_fields(offer: Offer) -> list[str | None]:
    fields = [offer.origin, *offer.tags]
    # A deal valid in both directions can start at either end.
    if offer.both_directions:
        fields.append(offer.destination)
    return fields


def _destination_fields(offer: Offer) -> list[str | None]:
    fields: list[str | None] = [offer.destination]
    if offer.both_directions:
        fields.append(offer.origin)
    return fields


def _any_match(query: str, fields: Iterable[str | None]) -> bool:
    return any(text_matches_place(query, field) for field in fields)
