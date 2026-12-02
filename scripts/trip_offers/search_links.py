"""Links that open a flight search on KAYAK, Skyscanner or Despegar, filled in.

These sites can't be read automatically (see docs/sources.md), but a person can open a
search there in one click and check prices by hand. Pure functions; links were checked
by opening them in a browser on 2026-11-16 (round trips).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from trip_offers.places import Place, resolve_place

# Skyscanner uses its own code for some multi-airport cities.
_SKYSCANNER_CITY = {"TYO": "tyoa"}


@dataclass(frozen=True, slots=True)
class SearchLink:
    site: str
    url: str


def place_code(text: str | None) -> str | None:
    """The IATA airport or city code for a place, or None for countries, regions and
    unknown text (a search needs a specific place)."""
    if not text:
        return None
    place: Place | None = resolve_place(text)
    if place is None or place.kind not in ("airport", "metro"):
        return None
    return place.key.partition(":")[2]


def search_links(
    origin: str | None, destination: str | None, depart: date | None, back: date | None = None
) -> list[SearchLink]:
    """Round-trip (or one-way, without ``back``) search links, or [] if something's missing."""
    start, end = place_code(origin), place_code(destination)
    if start is None or end is None or depart is None or (back is not None and back < depart):
        return []
    kayak = f"https://www.kayak.com.mx/flights/{start}-{end}/{depart.isoformat()}"
    sky_start = _SKYSCANNER_CITY.get(start, start.lower())
    sky_end = _SKYSCANNER_CITY.get(end, end.lower())
    skyscanner = (
        f"https://www.skyscanner.com.mx/transporte/vuelos/{sky_start}/{sky_end}/{depart:%y%m%d}/"
    )
    kind = "roundtrip" if back else "oneway"
    despegar = (
        f"https://www.despegar.com.mx/shop/flights/results/{kind}/{start}/{end}/"
        f"{depart.isoformat()}/"
    )
    if back is not None:
        kayak += f"/{back.isoformat()}"
        skyscanner += f"{back:%y%m%d}/"
        despegar += f"{back.isoformat()}/"
    despegar += "1/0/0"
    return [
        SearchLink("KAYAK", kayak),
        SearchLink("Skyscanner", skyscanner),
        SearchLink("Despegar", despegar),
    ]
