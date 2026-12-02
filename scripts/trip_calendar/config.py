"""Load the user's work-calendar configuration.

The file is personal (it describes where you work), so it lives outside the
repository: ``$TRIP_CALENDAR_CONFIG``, else ``$XDG_CONFIG_HOME/trip-planner/calendar.toml``,
else ``~/.config/trip-planner/calendar.toml``. ``trip-calendar init`` writes a commented
starting point from ``calendar.example.toml``.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from importlib.resources import files
from pathlib import Path
from typing import Any

from trip_calendar.models import WEEKDAY_NAMES, CalendarError, DayOff

CONFIG_ENV = "TRIP_CALENDAR_CONFIG"
EXAMPLE_NAME = "calendar.example.toml"
MANUAL_SOURCE = "config"
MAX_MANUAL_RANGE_DAYS = 366


@dataclass(frozen=True, slots=True)
class HolidaysSource:
    """A country's public holidays, such as "US" or "MX", optionally for one state."""

    country: str
    subdivision: str | None = None
    language: str | None = None
    exclude: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IcsSource:
    """All-day events from an iCalendar file, such as an export of a company calendar."""

    path: Path


type SourceConfig = HolidaysSource | IcsSource


@dataclass(frozen=True, slots=True)
class CalendarConfig:
    weekend: frozenset[int] = frozenset({5, 6})  # Monday is 0.
    vacation_days: int | None = None
    sources: tuple[SourceConfig, ...] = ()
    days_off: tuple[DayOff, ...] = field(default=())


def default_config_path() -> Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "trip-planner" / "calendar.toml"


def example_config() -> str:
    return files("trip_calendar").joinpath(EXAMPLE_NAME).read_text(encoding="utf-8")


def load_config(path: Path) -> CalendarConfig:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CalendarError(
            f"no calendar config at {path}; run `trip-calendar init` to create one"
        ) from None
    except tomllib.TOMLDecodeError as exc:
        raise CalendarError(f"{path}: invalid TOML: {exc}") from None
    return parse_config(data, base_dir=path.parent)


def parse_config(data: dict[str, Any], *, base_dir: Path) -> CalendarConfig:
    unknown = set(data) - {"weekend", "vacation_days", "sources", "days_off"}
    if unknown:
        raise CalendarError(f"unknown settings: {', '.join(sorted(unknown))}")
    return CalendarConfig(
        weekend=_weekend(data.get("weekend", ["sat", "sun"])),
        vacation_days=_vacation_days(data.get("vacation_days")),
        sources=tuple(_source(entry, base_dir) for entry in _tables(data, "sources")),
        days_off=tuple(day for entry in _tables(data, "days_off") for day in _manual(entry)),
    )


def _weekend(value: object) -> frozenset[int]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CalendarError("weekend must be a list such as ['sat', 'sun']")
    days = set()
    for name in value:
        key = name.strip().lower()[:3]
        if key not in WEEKDAY_NAMES:
            raise CalendarError(f"unknown weekday {name!r} in weekend")
        days.add(WEEKDAY_NAMES.index(key))
    return frozenset(days)


def _vacation_days(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise CalendarError("vacation_days must be a whole number, zero or more")
    return value


def _tables(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise CalendarError(f"{key} must be written as [[{key}]] tables")
    return value


def _source(entry: dict[str, Any], base_dir: Path) -> SourceConfig:
    kind = entry.get("type")
    if kind == "holidays":
        return _holidays_source(entry)
    if kind == "ics":
        raw = entry.get("path")
        if not isinstance(raw, str) or not raw:
            raise CalendarError("an ics source needs a path")
        path = Path(raw).expanduser()
        return IcsSource(path if path.is_absolute() else base_dir / path)
    raise CalendarError(f"unknown source type {kind!r}; expected 'holidays' or 'ics'")


def _holidays_source(entry: dict[str, Any]) -> HolidaysSource:
    unknown = set(entry) - {"type", "country", "subdivision", "language", "exclude"}
    if unknown:
        raise CalendarError(f"unknown holidays settings: {', '.join(sorted(unknown))}")
    country = entry.get("country")
    if not isinstance(country, str) or not country.strip():
        raise CalendarError('a holidays source needs a country code, such as "US" or "MX"')
    optional = {key: entry.get(key) for key in ("subdivision", "language")}
    for key, value in optional.items():
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise CalendarError(f"holidays {key} must be text")
    exclude = entry.get("exclude", [])
    if not isinstance(exclude, list) or not all(
        isinstance(name, str) and name.strip() for name in exclude
    ):
        raise CalendarError('holidays exclude must be a list of names, such as ["Columbus"]')
    return HolidaysSource(
        country=country.strip().upper(),
        subdivision=(optional["subdivision"] or "").strip().upper() or None,
        language=(optional["language"] or "").strip() or None,
        exclude=tuple(name.strip() for name in exclude),
    )


def _manual(entry: dict[str, Any]) -> list[DayOff]:
    start = entry.get("date")
    end = entry.get("end", start)
    name = entry.get("name", "Day off")
    if not _is_date(start) or not _is_date(end):
        raise CalendarError("each [[days_off]] needs date = YYYY-MM-DD (and optionally end)")
    if end < start:
        raise CalendarError(f"days_off {name!r}: end is before date")
    if (end - start).days >= MAX_MANUAL_RANGE_DAYS:
        raise CalendarError(f"days_off {name!r}: range is longer than a year")
    if not isinstance(name, str):
        raise CalendarError("days_off name must be text")
    count = (end - start).days + 1
    return [DayOff(start + timedelta(days=i), name, MANUAL_SOURCE) for i in range(count)]


def _is_date(value: object) -> bool:
    # TOML local dates load as ``date``; datetimes are a subclass and are rejected.
    return isinstance(value, date) and type(value) is date
