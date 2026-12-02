"""Registry of available offer sources."""

from __future__ import annotations

from trip_offers.sources.base import FetchOptions, Source
from trip_offers.sources.manual import ManualOffers
from trip_offers.sources.theflightdeal import TheFlightDeal

SOURCES: dict[str, type[Source]] = {
    TheFlightDeal.name: TheFlightDeal,
    ManualOffers.name: ManualOffers,
}


def get_source(name: str) -> Source:
    try:
        return SOURCES[name]()
    except KeyError:
        known = ", ".join(sorted(SOURCES)) or "none"
        raise KeyError(f"unknown source {name!r}; available: {known}") from None


__all__ = ["SOURCES", "FetchOptions", "Source", "get_source"]
