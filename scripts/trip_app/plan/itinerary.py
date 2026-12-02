"""The day-by-day plan of a trip, read from its notes for the Timeline view.

Three ways of writing days are read:

- A ``##`` heading per day, such as ``## Sábado 17 · Lisboa → Oporto`` or
  ``## Day 1 · Thu Apr 22``, followed by a ``Hora | Qué | Detalle`` table, a list or text.
  ``**Anchor:**`` and ``**Alternative:**`` (or ``Alt.:``, ``Plan B:``) mark the plan and its
  fallback. Parts of the heading between `` · `` become tags (``Festivo``).
- An overview table with a day column and a "where you sleep" column, which fills in
  each day's night.
- When no note has day headings: a ``## Itinerario`` section with ``**Día N:**`` lines and
  ``Alt.:`` lines under them.

Pure functions: the caller reads the notes and passes their text in.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from pydantic import ValidationError

from trip_app.plan.dates import find_date, fold, starts_with_date
from trip_app.plan.models import (
    EntryKind,
    FormatWarning,
    Itinerary,
    ItineraryDay,
    ItineraryEntry,
    SourceRef,
)
from trip_app.plan.sections import Line, NoteBody, Row, Section, parse_sections
from trip_app.plan.words import UNSETTLED, VERIFY, asks
from trip_app.trips import plain_text

_WEEKDAYS = {
    "lunes": 0, "lun": 0, "monday": 0, "mon": 0,
    "martes": 1, "mar": 1, "tuesday": 1, "tues": 1, "tue": 1,
    "miercoles": 2, "mier": 2, "mie": 2, "wednesday": 2, "wed": 2,
    "jueves": 3, "jue": 3, "thursday": 3, "thurs": 3, "thur": 3, "thu": 3,
    "viernes": 4, "vie": 4, "friday": 4, "fri": 4,
    "sabado": 5, "sab": 5, "saturday": 5, "sat": 5,
    "domingo": 6, "dom": 6, "sunday": 6, "sun": 6,
}  # fmt: skip
_WEEKDAY = "|".join(sorted(_WEEKDAYS, key=len, reverse=True))
_WEEKDAY_AT = re.compile(rf"\b({_WEEKDAY})\b\.?")
_STARTS_WEEKDAY = re.compile(rf"^({_WEEKDAY})\b")
_DAY_NUMBER = re.compile(r"^(?:dia|day)\s+(\d{1,3})\b")
_NUMBER = re.compile(r"\b(\d{1,2})\b")
_SEPARATOR = re.compile(r"\s+[·•|]\s+")

_MARK = r"(?:\*\*|__)?"
_LABEL = re.compile(
    rf"^{_MARK}(anchor|ancla|plan a|alternative|alternativa|alt\.?|plan b)"
    rf"(?:\s*:\s*{_MARK}|{_MARK}\s*:)\s*",
    re.IGNORECASE,
)
_ALTERNATIVE_IN = re.compile(
    r"(?:^|(?<=[.;]\s))(?:alternativa|alternative|alt\.|plan b)\s*:\s*(.+)$", re.IGNORECASE
)
_TIME_FIRST = re.compile(r"^(~?\d{1,2}[:.]\d{2})\s*(?:[-–—:]\s*)?(.*)$")
_LIST_DAY = re.compile(
    rf"^{_MARK}(?:d[ií]a|day)\s+(\d{{1,3}})\s*(?::\s*{_MARK}|{_MARK}\s*:)\s*(.*)$", re.IGNORECASE
)
_LEADING_ICONS = re.compile("^[←-⯿\U0001f000-\U0001faff️‍\\s]+")

_TIME_HEADERS = ("hora", "time", "cuando", "when", "horario")
_WHAT_HEADERS = ("que", "what", "actividad", "activity", "plan")
_DETAIL_HEADERS = ("detalle", "detalles", "detail", "details", "notas", "notes", "nota")
_DAY_HEADERS = ("dia", "day", "fecha", "date")
_SLEEP_HEADER = re.compile(r"duerm|sleep|night|noche|alojamiento|lodging")

# Emoji first, then words; the first kind that matches wins.
_KIND_ICONS: tuple[tuple[EntryKind, str], ...] = (
    ("border", "🛂🛃"),
    ("flight", "✈🛫🛬"),
    ("transit", "🚄🚅🚆🚇🚈🚃🚋🚌🚍🚕🚗⛴🚢🚝🚞"),
    ("stay", "🏨🛏"),
)
_KIND_WORDS: tuple[tuple[EntryKind, re.Pattern[str]], ...] = (
    ("border", re.compile(r"\b(cruce|cruzar|crossing|border|frontera|migracion|immigration)\b")),
    ("flight", re.compile(r"\b(vuelo|flight|aterrizaje|landing|despegue|aeropuerto|airport)\b")),
    (
        "transit",
        re.compile(
            r"\b(shinkansen|tren|train|skyliner|metro|subway|bus|ferry|traslado|transfer|taxi)\b"
        ),
    ),
    (
        "stay",
        re.compile(r"\b(check-in|check-out|checkin|checkout|hotel|hospedaje|ryokan|hostel)\b"),
    ),
)


@dataclass(frozen=True, slots=True)
class DayHeading:
    day: date | None
    end: date | None
    title: str
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Window:
    start: date | None
    end: date | None

    @property
    def anchor(self) -> date:
        return self.start or self.end or date(2000, 1, 1)

    def holds(self, day: date) -> bool:
        if self.start and day < self.start:
            return False
        return not (self.end and day > self.end)

    def place(self, number: int, weekday: int | None) -> date | None:
        """The trip day with this day of the month, preferring one on ``weekday``."""
        if not (self.start and self.end) or self.end < self.start:
            return None
        days = [
            self.start + timedelta(days=offset)
            for offset in range((self.end - self.start).days + 1)
        ]
        matches = [day for day in days if day.day == number]
        on_weekday = [day for day in matches if weekday is not None and day.weekday() == weekday]
        return (on_weekday or matches or [None])[0]


def _is_date_part(part: str) -> bool:
    folded = fold(part).strip()
    return bool(
        _STARTS_WEEKDAY.match(folded) or _DAY_NUMBER.match(folded) or starts_with_date(part)
    )


def _dates_in(part: str, window: _Window) -> list[date | None]:
    """The dates a heading part names, in order: ``Lunes 19 y martes 20`` names two."""
    folded = fold(part)
    if match := _DAY_NUMBER.match(folded.strip()):
        if window.start is None:
            return [None]
        return [window.start + timedelta(days=int(match[1]) - 1)]
    found = find_date(part, window.anchor)
    if found is not None and (window.holds(found) or not (window.start and window.end)):
        return [found]
    weekdays = [_WEEKDAYS[match[1]] for match in _WEEKDAY_AT.finditer(folded)]
    numbers = [int(match[1]) for match in _NUMBER.finditer(folded)]
    return [
        window.place(number, weekdays[index] if index < len(weekdays) else None)
        for index, number in enumerate(numbers)
    ] or [None]


def parse_day_heading(
    title: str, *, start: date | None = None, end: date | None = None
) -> DayHeading | None:
    """``"Jueves 22 · Festivo · Llegada a Tokio"`` -> Apr 22, tag "Festivo", that title.

    None when the heading doesn't start with a day (``## Vuelos``). The date is placed inside
    the trip's ``start``-``end``; without them only full dates are read.
    """
    parts = [part.strip() for part in _SEPARATOR.split(plain_text(title)) if part.strip()]
    if not parts or not _is_date_part(parts[0]):
        return None
    window = _Window(start, end)
    count = 0
    dates: list[date | None] = []
    while count < len(parts) and _is_date_part(parts[count]):
        found = _dates_in(parts[count], window)
        # A calendar date ("Thu Apr 22") wins over a day number ("Day 1") before it.
        dates = found if found[0] is not None or not dates else dates
        count += 1
    rest = parts[count:]
    known = [day for day in dates if day is not None]
    return DayHeading(
        day=known[0] if known else None,
        end=known[-1] if len(known) > 1 and known[-1] > known[0] else None,
        title=rest[-1] if rest else "",
        tags=tuple(rest[:-1]),
    )


def _kind(text: str) -> EntryKind:
    for kind, icons in _KIND_ICONS:
        if any(icon in text for icon in icons):
            return kind
    folded = fold(text)
    for kind, pattern in _KIND_WORDS:
        if pattern.search(folded):
            return kind
    return "activity"


def _entry(
    text: str,
    note: str,
    line: int,
    *,
    time: str | None = None,
    detail: str | None = None,
    kind: EntryKind | None = None,
) -> ItineraryEntry | None:
    text, detail, time = plain_text(text), plain_text(detail or "") or None, plain_text(time or "")
    if kind is None:
        kind = _kind(text)
        if kind == "activity" and detail:
            kind = _kind(detail)
    words = " ".join(part for part in (time, text, detail) if part)
    try:
        return ItineraryEntry(
            text=_LEADING_ICONS.sub("", text),
            source=SourceRef(note=note, line=line),
            kind=kind,
            time=time or None,
            detail=detail,
            needs_check=asks(VERIFY, words) or asks(UNSETTLED, words),
        )
    except ValidationError:
        return None  # An empty row or item: nothing to show.


def _columns(header: Row | None) -> tuple[int, int, int | None]:
    """Which cells hold the time, what and detail. Without a known header: in that order."""
    if header is None:
        return 0, 1, 2
    names = [fold(plain_text(cell)) for cell in header.cells]

    def find(options: tuple[str, ...]) -> int | None:
        return next((index for index, name in enumerate(names) if name in options), None)

    time, what, detail = find(_TIME_HEADERS), find(_WHAT_HEADERS), find(_DETAIL_HEADERS)
    if time is None and what is None:
        return 0, 1, 2
    return (time if time is not None else -1), (what if what is not None else 1), detail


def _cell(row: Row, index: int | None) -> str:
    return row.cells[index] if index is not None and 0 <= index < len(row.cells) else ""


def _row_entries(section: Section, note: str) -> list[ItineraryEntry]:
    header = next((row for row in section.rows if row.header), None)
    time_at, what_at, detail_at = _columns(header)
    entries: list[ItineraryEntry] = []
    for row in section.rows:
        if row.header:
            continue
        time, what, detail = _cell(row, time_at), _cell(row, what_at), _cell(row, detail_at)
        alternative = None
        if match := _ALTERNATIVE_IN.search(detail):
            alternative, detail = match[1], detail[: match.start()].strip()
        if entry := _entry(what, note, row.line, time=time, detail=detail):
            entries.append(entry)
        if alternative and (
            entry := _entry(alternative, note, row.line, time=time, kind="alternative")
        ):
            entries.append(entry)
    return entries


def _line_entry(line: Line, note: str) -> ItineraryEntry | None:
    text = line.text
    kind: EntryKind | None = None
    if match := _LABEL.match(text):
        label = fold(match[1]).rstrip(".")
        kind = "activity" if label in ("anchor", "ancla", "plan a") else "alternative"
        text = text[match.end() :]
    time = None
    if match := _TIME_FIRST.match(plain_text(text)):
        time, text = match[1], match[2]
    if kind is None and not line.item and time is None:
        kind = "note"  # A plain sentence under the day: "Días libres."
    return _entry(text, note, line.line, time=time, kind=kind)


def day_entries(section: Section, note: str) -> list[ItineraryEntry]:
    """The plan under a day heading: its table rows, then its list items and text."""
    entries = _row_entries(section, note)
    entries.extend(entry for line in section.lines if (entry := _line_entry(line, note)))
    return entries


def _sleep_places(section: Section, window: _Window) -> dict[date, str]:
    """From an overview table with a day column and a "where you sleep" column."""
    header = next((row for row in section.rows if row.header), None)
    if header is None:
        return {}
    names = [fold(plain_text(cell)) for cell in header.cells]
    day_at = next((i for i, name in enumerate(names) if name in _DAY_HEADERS), None)
    sleep_at = next((i for i, name in enumerate(names) if _SLEEP_HEADER.search(name)), None)
    if day_at is None or sleep_at is None:
        return {}
    places: dict[date, str] = {}
    for row in section.rows:
        if row.header:
            continue
        first = _SEPARATOR.split(plain_text(_cell(row, day_at)))[0]
        found = _dates_in(first, window)[0] if _is_date_part(first) else None
        if found is not None and (place := plain_text(_cell(row, sleep_at))):
            places.setdefault(found, place)
    return places


def _list_days(note: str, section: Section, window: _Window) -> list[ItineraryDay]:
    """``**Día 2:** 09:00 Senso-ji`` lines, with ``Alt.:`` lines under the day before them."""
    days: list[tuple[int, int, list[ItineraryEntry]]] = []
    for line in section.lines:
        if match := _LIST_DAY.match(line.text):
            days.append((int(match[1]), line.line, []))
            line = Line(match[2], line.line, line.checked, line.item, line.depth)
        if days and (entry := _line_entry(line, note)):
            days[-1][2].append(entry)
    result = []
    for number, line_number, entries in days:
        day = window.start + timedelta(days=number - 1) if window.start else None
        result.append(
            ItineraryDay(
                title="" if day else f"Day {number}",
                source=SourceRef(note=note, line=line_number),
                day=day,
                entries=tuple(entries),
            )
        )
    return result


def parse_itinerary(
    notes: Sequence[NoteBody], *, start: date | None, end: date | None
) -> Itinerary:
    """The trip's days in date order; days without a known date go last."""
    window = _Window(start, end)
    days: list[ItineraryDay] = []
    sleep: dict[date, str] = {}
    lists: list[tuple[str, Section]] = []
    warnings: list[FormatWarning] = []
    for note in notes:
        for section in parse_sections(note.body, note.offset):
            heading = parse_day_heading(section.title, start=start, end=end)
            if heading is None:
                for day, place in _sleep_places(section, window).items():
                    sleep.setdefault(day, place)
                if section.key == "itinerary":
                    lists.append((note.name, section))
                continue
            source = SourceRef(note=note.name, line=section.line)
            if heading.day is None and start and end:
                warnings.append(
                    FormatWarning(
                        source=source,
                        message="Couldn't place this day within the trip's dates.",
                        section=section.title,
                    )
                )
            days.append(
                ItineraryDay(
                    title=heading.title,
                    source=source,
                    day=heading.day,
                    end=heading.end,
                    tags=heading.tags,
                    entries=tuple(day_entries(section, note.name)),
                )
            )
    if not days:
        for name, section in lists:
            found = _list_days(name, section, window)
            if not found and section.lines:
                warnings.append(
                    FormatWarning(
                        source=SourceRef(note=name, line=section.line),
                        message="Format not recognized: no “**Día N:**” lines, so this "
                        "itinerary wasn't read. Start each day with “**Día 1:**”.",
                        section=section.title,
                    )
                )
            days.extend(found)
    days = [
        ItineraryDay(
            title=day.title,
            source=day.source,
            day=day.day,
            end=day.end,
            tags=day.tags,
            sleep=sleep.get(day.day) if day.day else None,
            entries=day.entries,
        )
        for day in days
    ]
    days.sort(key=lambda day: (day.day is None, day.day or date.max))
    return Itinerary(days=tuple(days), warnings=tuple(warnings))
