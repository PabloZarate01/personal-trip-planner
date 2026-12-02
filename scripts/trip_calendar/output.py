"""Render days off and trip windows as a table, JSON or Markdown."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date

from trip_calendar.models import MONTH_NAMES, WEEKDAY_NAMES, DayOff, Window

FORMATS = ("table", "json", "markdown")
REMINDER = "Confirm days off with your employer before booking."


def _day(day: date) -> str:
    return f"{WEEKDAY_NAMES[day.weekday()].title()} {day.isoformat()}"


def _short(day: date) -> str:
    return f"{MONTH_NAMES[day.month - 1]} {day.day}"


def format_dates(days: Sequence[date]) -> str:
    """Compress dates into ranges: ``Apr 26-27, Apr 30``."""
    parts: list[str] = []
    index = 0
    while index < len(days):
        first = last = days[index]
        while index + 1 < len(days) and (days[index + 1] - last).days == 1:
            index += 1
            last = days[index]
        if first == last:
            parts.append(_short(first))
        elif first.month == last.month:
            parts.append(f"{_short(first)}-{last.day}")
        else:
            parts.append(f"{_short(first)}-{_short(last)}")
        index += 1
    return ", ".join(parts)


def _names(days_off: Sequence[DayOff]) -> str:
    return ", ".join(dict.fromkeys(day_off.name for day_off in days_off))


def _table(headers: list[str], rows: list[list[str]]) -> str:
    grid = [headers, *rows]
    widths = [max(len(row[i]) for row in grid) for i in range(len(headers))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in grid
    ]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return "\n".join(lines)


def _md_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _markdown(headers: list[str], rows: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    lines.extend("| " + " | ".join(_md_cell(cell) for cell in row) + " |" for row in rows)
    return "\n".join(lines)


def _footer(credits: Sequence[str]) -> str:
    return "\n\n" + "\n".join([*credits, REMINDER])


def render_days_off(days_off: Sequence[DayOff], credits: Sequence[str], fmt: str) -> str:
    if fmt == "json":
        payload = {"days_off": [day.to_dict() for day in days_off], "credits": list(credits)}
        return json.dumps(payload, indent=2, ensure_ascii=False)
    headers = ["Date", "Name", "Source"]
    rows = [[_day(day.day), day.name, day.source] for day in days_off]
    if fmt == "table":
        body = _table(headers, rows) if rows else "No days off found."
        return body + _footer(credits)
    if fmt == "markdown":
        body = _markdown(headers, rows) if rows else "_No days off found._"
        return body + _footer(credits)
    raise ValueError(f"unknown format {fmt!r}; expected one of {', '.join(FORMATS)}")


def render_windows(windows: Sequence[Window], credits: Sequence[str], fmt: str) -> str:
    if fmt == "json":
        payload = {"windows": [window.to_dict() for window in windows], "credits": list(credits)}
        return json.dumps(payload, indent=2, ensure_ascii=False)
    headers = ["From", "To", "Days", "Vacation", "Take off", "Days off"]
    rows = [
        [
            _day(window.start),
            _day(window.end),
            str(window.days),
            str(window.vacation_days),
            format_dates(window.vacation_dates) or "-",
            _names(window.days_off),
        ]
        for window in windows
    ]
    if fmt == "table":
        body = _table(headers, rows) if rows else "No trip windows found."
        return body + _footer(credits)
    if fmt == "markdown":
        body = _markdown(headers, rows) if rows else "_No trip windows found._"
        return body + _footer(credits)
    raise ValueError(f"unknown format {fmt!r}; expected one of {', '.join(FORMATS)}")
