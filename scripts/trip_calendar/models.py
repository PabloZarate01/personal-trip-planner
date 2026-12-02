"""Data types shared by the calendar sources, the window finder and the output."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class CalendarError(Exception):
    """Invalid configuration or unreadable calendar data."""


@dataclass(frozen=True, slots=True, order=True)
class DayOff:
    """A non-weekend day without work, such as a holiday or a company closure."""

    day: date
    name: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {"date": self.day.isoformat(), "name": self.name, "source": self.source}


@dataclass(frozen=True, slots=True)
class Window:
    """A run of consecutive days off, bridged by the vacation days listed."""

    start: date
    end: date
    vacation_dates: tuple[date, ...]
    days_off: tuple[DayOff, ...]

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def vacation_days(self) -> int:
        return len(self.vacation_dates)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "days": self.days,
            "vacation_days": self.vacation_days,
            "vacation_dates": [day.isoformat() for day in self.vacation_dates],
            "days_off": [day_off.to_dict() for day_off in self.days_off],
        }
