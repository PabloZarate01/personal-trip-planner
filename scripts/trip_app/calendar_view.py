"""Turn days off, trip windows and planned trips into what the calendar page draws."""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from trip_app.trips import Trip
from trip_calendar.models import MONTH_NAMES, WEEKDAY_NAMES, DayOff, Window

FULL_MONTH_NAMES = tuple(calendar.month_name[month] for month in range(1, 13))


@dataclass(frozen=True, slots=True)
class TripBlock:
    """A dated trip from the trips folder, as the calendar shows it."""

    slug: str
    title: str
    start: date
    end: date
    status: str | None
    vacation_dates: tuple[date, ...]  # Vacation days the trip's note says to request.
    already_off: tuple[date, ...]  # Listed as vacation, but already a weekend or day off.
    uncovered: tuple[date, ...]  # Work days in the trip that aren't listed as vacation.

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def vacation_days(self) -> int:
        return len(self.vacation_dates)


@dataclass(frozen=True, slots=True)
class DayCell:
    day: date
    weekend: bool
    days_off: tuple[DayOff, ...]
    free: bool  # Inside a window that costs no vacation.
    selected: bool  # Inside the selected window.
    vacation: bool  # A vacation day the selected window needs.
    today: bool
    trips: tuple[TripBlock, ...] = ()  # Planned trips that include this day.
    requested: tuple[TripBlock, ...] = ()  # Trips that take this day as vacation.

    @property
    def classes(self) -> str:
        flags = {
            "weekend": self.weekend,
            "off": bool(self.days_off),
            "free": self.free,
            "selected": self.selected,
            "vacation": self.vacation,
            "trip": bool(self.trips),
            "requested": bool(self.requested),
            "today": self.today,
        }
        return " ".join(name for name, on in flags.items() if on)

    @property
    def label(self) -> str:
        """Text for the tooltip and screen readers."""
        parts = [f"{WEEKDAY_NAMES[self.day.weekday()].title()} {self.day.isoformat()}"]
        parts.extend(day_off.name for day_off in self.days_off)
        parts.extend(f"trip: {trip.title}" for trip in self.trips)
        if self.requested:
            parts.append("vacation day planned for " + ", ".join(t.title for t in self.requested))
        if self.vacation:
            parts.append("vacation day to request")
        elif self.weekend and not self.days_off:
            parts.append("weekend")
        return " · ".join(parts)


@dataclass(frozen=True, slots=True)
class MonthGrid:
    year: int
    month: int
    weeks: tuple[tuple[DayCell | None, ...], ...]

    @property
    def name(self) -> str:
        return FULL_MONTH_NAMES[self.month - 1]


@dataclass(frozen=True, slots=True)
class Summary:
    weekday_days_off: int
    windows: int
    free_windows: int
    longest: Window | None


def window_key(window: Window) -> str:
    """A stable id for a window, used in URLs: ``2027-04-22..2027-04-29``."""
    return f"{window.start.isoformat()}..{window.end.isoformat()}"


def find_window(windows: Iterable[Window], key: str | None) -> Window | None:
    if not key:
        return None
    return next((window for window in windows if window_key(window) == key), None)


def _dates(start: date, end: date) -> Iterable[date]:
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def trip_blocks(
    trips: Iterable[Trip], year: int, days_off: Iterable[DayOff], weekend: frozenset[int]
) -> list[TripBlock]:
    """The dated, not cancelled trips that touch ``year``, earliest first.

    ``days_off`` should cover ``year``; checks for days already off stay inside it.
    """
    off = {day_off.day for day_off in days_off}

    def is_off(day: date) -> bool:
        return day.weekday() in weekend or day in off

    blocks = []
    for trip in trips:
        if trip.start is None or trip.status == "cancelled":
            continue
        end = trip.end if trip.end and trip.end >= trip.start else trip.start
        if trip.start.year > year or end.year < year:
            continue
        vacation = set(trip.vacation_days)
        blocks.append(
            TripBlock(
                slug=trip.slug,
                title=trip.title,
                start=trip.start,
                end=end,
                status=trip.status,
                vacation_dates=trip.vacation_days,
                already_off=tuple(
                    day for day in trip.vacation_days if day.year == year and is_off(day)
                ),
                uncovered=tuple(
                    day
                    for day in _dates(trip.start, end)
                    if day.year == year and not is_off(day) and day not in vacation
                ),
            )
        )
    return sorted(blocks, key=lambda block: (block.start, block.slug))


def planned_vacation(blocks: Iterable[TripBlock], year: int) -> int:
    """Distinct vacation days the trips plan to request in ``year``."""
    return len({day for block in blocks for day in block.vacation_dates if day.year == year})


def month_grids(
    year: int,
    days_off: Iterable[DayOff],
    windows: Sequence[Window],
    *,
    weekend: frozenset[int],
    selected: Window | None,
    today: date,
    trips: Sequence[TripBlock] = (),
) -> list[MonthGrid]:
    """Twelve month grids for ``year``, weeks starting on Monday."""
    by_day: dict[date, list[DayOff]] = defaultdict(list)
    for day_off in days_off:
        by_day[day_off.day].append(day_off)
    trips_on: dict[date, list[TripBlock]] = defaultdict(list)
    requested_on: dict[date, list[TripBlock]] = defaultdict(list)
    for block in trips:
        for day in _dates(block.start, block.end):
            trips_on[day].append(block)
        for day in block.vacation_dates:
            requested_on[day].append(block)
    free = {
        day
        for window in windows
        if window.vacation_days == 0
        for day in _dates(window.start, window.end)
    }
    in_selected = set(_dates(selected.start, selected.end)) if selected else set()
    vacation = set(selected.vacation_dates) if selected else set()

    def cell(day: date) -> DayCell:
        return DayCell(
            day=day,
            weekend=day.weekday() in weekend,
            days_off=tuple(by_day.get(day, ())),
            free=day in free,
            selected=day in in_selected,
            vacation=day in vacation,
            today=day == today,
            trips=tuple(trips_on.get(day, ())),
            requested=tuple(requested_on.get(day, ())),
        )

    weeks_of = calendar.Calendar(firstweekday=0).monthdatescalendar
    return [
        MonthGrid(
            year=year,
            month=month,
            weeks=tuple(
                tuple(cell(day) if day.month == month else None for day in week)
                for week in weeks_of(year, month)
            ),
        )
        for month in range(1, 13)
    ]


def summarize(
    days_off: Iterable[DayOff], windows: Sequence[Window], weekend: frozenset[int]
) -> Summary:
    weekdays = {day_off.day for day_off in days_off if day_off.day.weekday() not in weekend}
    return Summary(
        weekday_days_off=len(weekdays),
        windows=len(windows),
        free_windows=sum(1 for window in windows if window.vacation_days == 0),
        longest=max(windows, key=lambda window: (window.days, -window.vacation_days), default=None),
    )


def _day(day: date, *, year: bool) -> str:
    text = f"{WEEKDAY_NAMES[day.weekday()].title()}, {MONTH_NAMES[day.month - 1]} {day.day}"
    return f"{text}, {day.year}" if year else text


def range_label(window: Window) -> str:
    """``Thu, Apr 22 – Sun, Apr 29``, with years when the window crosses New Year."""
    crosses = window.start.year != window.end.year
    return f"{_day(window.start, year=crosses)} – {_day(window.end, year=crosses)}"


def holiday_names(window: Window) -> str:
    return ", ".join(dict.fromkeys(day_off.name for day_off in window.days_off))


def planning_prompt(window: Window) -> str:
    """A request the traveler can paste into Claude to plan a trip in this window."""
    lines = [
        "Use the travel-planner-pro skill to plan a trip in this window:",
        f"- Dates: {window.start.isoformat()} to {window.end.isoformat()} ({window.days} days)",
    ]
    if window.vacation_dates:
        days = ", ".join(day.isoformat() for day in window.vacation_dates)
        lines.append(f"- Vacation days I would request: {days}")
    else:
        lines.append("- No vacation days needed")
    if window.days_off:
        lines.append(f"- Days off it includes: {holiday_names(window)}")
    lines.append("Ask me for the origin, destination ideas and budget before you start.")
    return "\n".join(lines)
