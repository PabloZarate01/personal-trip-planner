"""Group the days of a trip by where the nights are spent, and find the stay booked for each.

Consecutive days whose night is in the same place (``Tokio, Ueno`` and ``Tokio, Asakusa``
both count as Tokio) form a stage. A stage's stay is the reservation whose item names a kind
of lodging and that place, such as ``Hotel Tokio, 3 noches``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from trip_app.plan.dates import fold
from trip_app.plan.models import ItineraryDay
from trip_app.trips import Reservation

# Words that mark a reservation as a place to sleep, folded (no accents, lowercase).
STAY_WORDS = (
    "hotel",
    "hostal",
    "hostel",
    "hospedaje",
    "alojamiento",
    "airbnb",
    "ryokan",
    "posada",
    "departamento",
    "apartment",
    "lodging",
    "stay",
)
_STAY = re.compile(r"\b(" + "|".join(STAY_WORDS) + r")\b")


@dataclass(frozen=True)
class Stage:
    """A run of consecutive days with their nights in one place."""

    place: str  # As written in the first day's night: "Tokio" from "Tokio, Ueno". Can be "".
    days: tuple[ItineraryDay, ...]
    stay: Reservation | None = None

    @property
    def nights(self) -> int:
        """Nights spent here: one per day, more for a heading that covers several days."""
        total = 0
        for day in self.days:
            if not day.sleep:
                continue
            total += (day.end - day.day).days + 1 if day.day and day.end else 1
        return total


def place_of(sleep: str | None) -> str:
    """``"Tokio, Ueno"`` -> ``"Tokio"``; also cuts at `` · `` and `` - ``."""
    if not sleep:
        return ""
    return re.split(r",|\s+·\s+|\s+-\s+|\s+\(", sleep, maxsplit=1)[0].strip()


def stay_for(place: str, reservations: Iterable[Reservation]) -> Reservation | None:
    """The reservation for a place to sleep in ``place``, if one names it."""
    key = fold(place)
    if len(key) < 3:
        return None
    pattern = re.compile(rf"\b{re.escape(key)}\b")
    for reservation in reservations:
        item = fold(reservation.item)
        if _STAY.search(item) and pattern.search(item):
            return reservation
    return None


def group_stages(
    days: Iterable[ItineraryDay], reservations: Iterable[Reservation] = ()
) -> tuple[Stage, ...]:
    """The days in order, grouped into stages. A day without a night joins the stage before."""
    reservations = tuple(reservations)
    groups: list[tuple[str, list[ItineraryDay]]] = []
    for day in days:
        place = place_of(day.sleep)
        if groups and (not place or fold(place) == fold(groups[-1][0]) or not groups[-1][0]):
            if place and not groups[-1][0]:
                groups[-1] = (place, groups[-1][1])
            groups[-1][1].append(day)
        else:
            groups.append((place, [day]))
    return tuple(
        Stage(place=place, days=tuple(group), stay=stay_for(place, reservations))
        for place, group in groups
    )
