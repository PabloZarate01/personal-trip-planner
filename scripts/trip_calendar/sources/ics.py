"""Read all-day events from an iCalendar (.ics) file as days off.

Most calendar apps (Google Calendar, Outlook, Apple Calendar) can export a calendar as
.ics. Only all-day events count; timed events such as meetings are skipped. Recurring
events (RRULE) are not expanded: a warning is logged and only the first occurrence is
used, so export the holidays for the year you are planning.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

from trip_calendar.models import CalendarError, DayOff

log = logging.getLogger(__name__)

NAME = "ics"
MAX_EVENT_DAYS = 366


def _unfold(text: str) -> list[str]:
    """Join folded lines (RFC 5545 section 3.1): a line starting with a space continues."""
    lines: list[str] = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _unescape(value: str) -> str:
    return (
        value.replace("\\n", " ")
        .replace("\\N", " ")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _all_day(value: str) -> date | None:
    """Return the date for an all-day value (``YYYYMMDD``); ``None`` for date-times."""
    if len(value) != 8 or not value.isdigit():
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:]))
    except ValueError:
        raise CalendarError(f"invalid date {value!r} in calendar file") from None


def parse_ics(text: str, *, source: str = NAME) -> list[DayOff]:
    days: list[DayOff] = []
    event: dict[str, str] | None = None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            event = {}
            continue
        if line == "END:VEVENT":
            if event is not None:
                days.extend(_event_days(event, source))
            event = None
            continue
        if event is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        prop = head.split(";", 1)[0].upper()
        if prop in ("SUMMARY", "DTSTART", "DTEND", "RRULE", "STATUS", "TRANSP"):
            event[prop] = value
    return sorted(days)


def _event_days(event: dict[str, str], source: str) -> list[DayOff]:
    if event.get("STATUS", "").upper() == "CANCELLED":
        return []
    start = _all_day(event.get("DTSTART", "").strip())
    if start is None:
        return []  # Timed or undated event.
    name = _unescape(event.get("SUMMARY", "")) or "Day off"
    if "RRULE" in event:
        log.warning("recurring event %r: only %s is used", name, start.isoformat())
    end = _all_day(event.get("DTEND", "").strip()) if "DTEND" in event else None
    count = (end - start).days if end is not None else 1  # DTEND is exclusive.
    if not 1 <= count <= MAX_EVENT_DAYS:
        raise CalendarError(f"event {name!r} has an invalid length ({count} days)")
    return [DayOff(start + timedelta(days=i), name, source) for i in range(count)]


def load_days_off(path: Path) -> list[DayOff]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise CalendarError(f"cannot read calendar file {path}: {exc.strerror}") from None
    return parse_ics(text, source=f"{NAME}:{path.name}")
