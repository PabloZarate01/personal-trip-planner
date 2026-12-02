"""Recognize places in free text and decide whether two places match.

Places form a tree: country > region > metro area > airport. A search for "Japan" matches
an offer to Tokyo, a search for "NRT" matches an offer that only says "Tokyo", and a
search for "Jalisco" matches Guadalajara. Every function here is pure.

The table covers common airports and every alias asked for so far. Text that names no
known place falls back to plain substring search in the filters.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

PlaceKind = Literal["country", "region", "metro", "airport"]

# Higher means more specific.
_SPECIFICITY: dict[PlaceKind, int] = {"country": 0, "region": 1, "metro": 2, "airport": 3}


@dataclass(frozen=True, slots=True)
class Place:
    key: str  # Unique: "airport:NRT", "metro:TYO", "region:MX-JAL", "country:JP".
    name: str
    kind: PlaceKind
    parent: str | None
    aliases: tuple[str, ...]  # Normalized with ``normalize_text``.


def normalize_text(text: str) -> str:
    """Lowercase, drop accents and punctuation: "Tokio, Japón" -> "tokio japon"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^0-9a-z]+", " ", without_marks).split())


def _place(key: str, name: str, parent: str | None, *aliases: str) -> Place:
    kind, _, code = key.partition(":")
    names = {normalize_text(alias) for alias in (name, *aliases)}
    if kind in ("airport", "metro"):
        names.add(code.casefold())
    return Place(key, name, kind, parent, tuple(sorted(names)))  # type: ignore[arg-type]


# fmt: off
PLACES: tuple[Place, ...] = (
    # Mexico
    _place("country:MX", "Mexico", None, "México"),
    _place("region:MX-JAL", "Jalisco", "country:MX"),
    _place("airport:GDL", "Guadalajara", "region:MX-JAL"),
    _place("airport:PVR", "Puerto Vallarta", "region:MX-JAL", "Vallarta"),
    _place("metro:MEX", "Mexico City", "country:MX", "Ciudad de México", "CDMX", "Mexico DF"),
    _place("airport:NLU", "Felipe Ángeles", "metro:MEX", "AIFA"),
    _place("airport:MTY", "Monterrey", "country:MX"),
    _place("airport:CUN", "Cancún", "country:MX"),
    _place("airport:TIJ", "Tijuana", "country:MX"),
    _place("airport:SJD", "Los Cabos", "country:MX", "San José del Cabo", "Cabo San Lucas"),
    _place("airport:OAX", "Oaxaca", "country:MX"),
    _place("airport:MID", "Mérida", "country:MX"),
    _place("airport:BJX", "León", "country:MX", "Bajío", "Guanajuato"),
    _place("airport:QRO", "Querétaro", "country:MX"),
    # Japan
    _place("country:JP", "Japan", None, "Japón", "Japon"),
    _place("metro:TYO", "Tokyo", "country:JP", "Tokio"),
    _place("airport:NRT", "Narita", "metro:TYO"),
    _place("airport:HND", "Haneda", "metro:TYO"),
    _place("metro:OSA", "Osaka", "country:JP"),
    _place("airport:KIX", "Kansai", "metro:OSA"),
    _place("airport:ITM", "Itami", "metro:OSA"),
    _place("airport:NGO", "Nagoya", "country:JP"),
    _place("airport:FUK", "Fukuoka", "country:JP"),
    _place("airport:CTS", "Sapporo", "country:JP", "New Chitose"),
    _place("airport:OKA", "Okinawa", "country:JP", "Naha"),
    # United States
    _place("country:US", "United States", None, "USA", "Estados Unidos", "EEUU", "EE UU"),
    _place("region:US-NM", "New Mexico", "country:US", "Nuevo México"),
    _place("metro:NYC", "New York", "country:US", "Nueva York", "NYC"),
    _place("airport:JFK", "John F. Kennedy", "metro:NYC"),
    _place("airport:EWR", "Newark", "metro:NYC"),
    _place("airport:LGA", "LaGuardia", "metro:NYC"),
    _place("airport:LAX", "Los Angeles", "country:US", "Los Ángeles"),
    _place("airport:SFO", "San Francisco", "country:US"),
    _place("metro:CHI", "Chicago", "country:US"),
    _place("airport:ORD", "O'Hare", "metro:CHI"),
    _place("airport:MDW", "Midway", "metro:CHI"),
    _place("metro:WAS", "Washington", "country:US", "Washington DC", "Washington D.C."),
    _place("airport:IAD", "Dulles", "metro:WAS"),
    _place("airport:DCA", "Reagan National", "metro:WAS"),
    _place("metro:HOU", "Houston", "country:US"),
    _place("airport:IAH", "Houston Intercontinental", "metro:HOU"),
    _place("airport:DFW", "Dallas", "country:US", "Fort Worth", "Dallas Fort Worth"),
    _place("airport:MIA", "Miami", "country:US"),
    _place("airport:SEA", "Seattle", "country:US"),
    _place("airport:BOS", "Boston", "country:US"),
    _place("airport:ATL", "Atlanta", "country:US"),
    _place("airport:PHL", "Philadelphia", "country:US", "Filadelfia"),
    # Elsewhere
    _place("country:ES", "Spain", None, "España"),
    _place("airport:MAD", "Madrid", "country:ES"),
    _place("airport:BCN", "Barcelona", "country:ES"),
    _place("country:PT", "Portugal", None),
    _place("airport:LIS", "Lisbon", "country:PT", "Lisboa"),
    _place("country:FR", "France", None, "Francia"),
    _place("metro:PAR", "Paris", "country:FR", "París"),
    _place("airport:CDG", "Charles de Gaulle", "metro:PAR"),
    _place("country:GB", "United Kingdom", None, "UK", "Reino Unido", "England", "Inglaterra"),
    _place("metro:LON", "London", "country:GB", "Londres"),
    _place("airport:LHR", "Heathrow", "metro:LON"),
    _place("airport:LGW", "Gatwick", "metro:LON"),
    _place("country:CO", "Colombia", None),
    _place("airport:BOG", "Bogotá", "country:CO"),
    _place("country:PE", "Peru", None, "Perú"),
    _place("airport:LIM", "Lima", "country:PE"),
)
# fmt: on

_BY_KEY: dict[str, Place] = {place.key: place for place in PLACES}


def _contains_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def ancestors(place: Place, places: dict[str, Place] = _BY_KEY) -> tuple[Place, ...]:
    """The place itself, then its parents up to the country."""
    chain = [place]
    while chain[-1].parent is not None:
        chain.append(places[chain[-1].parent])
    return tuple(chain)


def resolve_place(text: str, places: Iterable[Place] = PLACES) -> Place | None:
    """The most specific place named in ``text``, or None.

    "Osaka, Japan" with no Osaka entry returns None rather than Japan: an offer to an
    unknown city in Japan must not match a search for Tokyo.
    """
    normalized = normalize_text(text)
    if not normalized:
        return None
    found: list[tuple[int, int, Place, str]] = []
    for place in places:
        for alias in place.aliases:
            if _contains_phrase(normalized, alias):
                found.append((_SPECIFICITY[place.kind], len(alias), place, alias))
    if not found:
        return None
    _, _, best, alias = max(found, key=lambda item: (item[0], item[1]))
    if best.kind == "country":
        leftover = f" {normalized} ".replace(f" {alias} ", " ").split()
        if leftover:
            return None
    return best


def places_match(query: Place, candidate: Place) -> bool:
    """True when one place contains the other (or they are the same)."""
    return query in ancestors(candidate) or candidate in ancestors(query)


def text_matches_place(query: str, field: str | None) -> bool:
    """Whether an offer field (free text) matches a search, using places when known."""
    if not field:
        return False
    wanted = resolve_place(query)
    if wanted is not None:
        found = resolve_place(field)
        if found is not None:
            return places_match(wanted, found)
        # The field names no known place: accept any alias of the searched place.
        normalized = normalize_text(field)
        return any(
            _contains_phrase(normalized, alias)
            for place in _descendants_and_self(wanted)
            for alias in place.aliases
        )
    return normalize_text(query) in normalize_text(field)


def _descendants_and_self(place: Place) -> tuple[Place, ...]:
    return tuple(other for other in PLACES if place in ancestors(other))
