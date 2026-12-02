"""Grouping itinerary days by where the nights are spent."""

from __future__ import annotations

from datetime import date

import pytest

from trip_app.plan.models import ItineraryDay, ItineraryEntry, SourceRef
from trip_app.plan.stages import group_stages, place_of, stay_for
from trip_app.trips import Reservation

SRC = SourceRef(note="itinerary", line=1)


def _day(day: int, sleep: str | None, end: int | None = None) -> ItineraryDay:
    return ItineraryDay(
        title="",
        source=SRC,
        day=date(2027, 4, day),
        end=date(2027, 4, end) if end else None,
        sleep=sleep,
    )


def _booking(item: str, status: str = "pending") -> Reservation:
    return Reservation(item=item, status=status, deadline=None)


@pytest.mark.parametrize(
    ("sleep", "place"),
    [
        ("Tokio, Ueno", "Tokio"),
        ("Osaka · Namba", "Osaka"),
        ("Kioto (ryokan)", "Kioto"),
        ("En el avión", "En el avión"),
        (None, ""),
    ],
)
def test_place_of(sleep: str | None, place: str) -> None:
    assert place_of(sleep) == place


def test_consecutive_nights_in_a_place_form_one_stage() -> None:
    days = [
        _day(21, "En el avión"),
        _day(22, "Tokio, Ueno"),
        _day(23, "tokio, Asakusa"),
        _day(24, None),  # No night written: stays with Tokyo.
        _day(25, "Ósaka, Namba", end=27),
    ]
    stages = group_stages(days)
    assert [(s.place, len(s.days), s.nights) for s in stages] == [
        ("En el avión", 1, 1),
        ("Tokio", 3, 2),
        ("Ósaka", 1, 3),
    ]


def test_a_place_that_comes_back_is_a_new_stage() -> None:
    stages = group_stages([_day(17, "Tijuana"), _day(18, "Los Ángeles"), _day(28, "Tijuana")])
    assert [s.place for s in stages] == ["Tijuana", "Los Ángeles", "Tijuana"]


def test_the_stay_is_a_lodging_reservation_that_names_the_place() -> None:
    bookings = [
        _booking("Shinkansen Tokio → Osaka"),  # Names the place, but isn't lodging.
        _booking("Hotel Osaka, 3 noches", "booked"),
        _booking("Hospedaje en Tokio"),
    ]
    assert stay_for("Tokio", bookings) == bookings[2]
    assert stay_for("Osaka", bookings) == bookings[1]
    assert stay_for("osaka", bookings) == bookings[1]
    assert stay_for("Kioto", bookings) is None
    assert stay_for("", bookings) is None


def test_place_must_match_a_whole_word() -> None:
    assert stay_for("Lima", [_booking("Hotel Limassol")]) is None


@pytest.mark.parametrize(
    ("time", "kind"),
    [
        ("13:44", "exact"),
        ("9.30", "exact"),
        ("10:00-12:00", "exact"),
        ("~07:30", "approx"),
        ("Tarde", "label"),
        ("Por definir", "label"),
        (None, None),
    ],
)
def test_entry_time_kind(time: str | None, kind: str | None) -> None:
    assert ItineraryEntry(text="x", source=SRC, time=time).time_kind == kind
