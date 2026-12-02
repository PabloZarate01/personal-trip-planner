from __future__ import annotations

import pytest

from trip_offers.places import (
    PLACES,
    ancestors,
    normalize_text,
    places_match,
    resolve_place,
    text_matches_place,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tokio, Japón", "tokio japon"),
        ("  O'Hare  ", "o hare"),
        ("MÉXICO", "mexico"),
        ("", ""),
    ],
)
def test_normalize_text(text: str, expected: str) -> None:
    assert normalize_text(text) == expected


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("GDL", "airport:GDL"),
        ("Guadalajara, Mexico", "airport:GDL"),
        ("guadalajara", "airport:GDL"),
        ("Jalisco", "region:MX-JAL"),
        ("NRT", "airport:NRT"),
        ("Tokyo Narita", "airport:NRT"),
        ("HND", "airport:HND"),
        ("Haneda", "airport:HND"),
        ("Tokyo, Japan", "metro:TYO"),
        ("Tokio", "metro:TYO"),
        ("Japan", "country:JP"),
        ("Japón", "country:JP"),
        ("Mexico City", "metro:MEX"),
        ("Albuquerque, New Mexico", "region:US-NM"),
        ("Newark", "airport:EWR"),
    ],
)
def test_resolve_place(text: str, key: str) -> None:
    place = resolve_place(text)
    assert place is not None
    assert place.key == key


@pytest.mark.parametrize("text", ["", "Atlantis", "Hiroshima, Japan", "Liberia, Costa Rica"])
def test_unknown_places_are_not_guessed(text: str) -> None:
    """An unknown city in a known country must not resolve to the country."""
    assert resolve_place(text) is None


def test_tree_is_consistent() -> None:
    keys = {place.key for place in PLACES}
    assert len(keys) == len(PLACES)
    for place in PLACES:
        assert place.parent is None or place.parent in keys
        assert ancestors(place)[-1].kind == "country"
        assert all(alias == normalize_text(alias) for alias in place.aliases)


@pytest.mark.parametrize(
    ("query", "candidate", "expected"),
    [
        ("Japan", "Tokyo", True),
        ("Tokyo", "NRT", True),
        ("NRT", "Tokyo", True),  # An offer to "Tokyo" may land at Narita.
        ("NRT", "HND", False),
        ("Tokyo", "Osaka", False),
        ("Jalisco", "GDL", True),
        ("Mexico", "Albuquerque, New Mexico", False),
        ("New York", "Newark", True),
    ],
)
def test_places_match(query: str, candidate: str, expected: bool) -> None:
    wanted, found = resolve_place(query), resolve_place(candidate)
    assert wanted is not None
    assert found is not None
    assert places_match(wanted, found) is expected


@pytest.mark.parametrize(
    ("query", "field", "expected"),
    [
        ("Tokio", "Tokyo, Japan", True),
        ("Japón", "Tokyo, Japan", True),
        ("NRT", "Tokyo (Narita), Japan", True),
        ("Tokyo", "Hiroshima, Japan", False),  # Unknown city: no false match via the country.
        ("Japan", "Japan (various cities)", True),
        ("GDL", "Guadalajara, Mexico", True),
        ("Jalisco", "Puerto Vallarta, Mexico", True),
        ("phila", "Philadelphia", True),  # Unknown query: plain substring, as before.
        ("california", "Monterey, California", True),
        ("Tokyo", None, False),
        ("Tokyo", "", False),
    ],
)
def test_text_matches_place(query: str, field: str | None, expected: bool) -> None:
    assert text_matches_place(query, field) is expected
