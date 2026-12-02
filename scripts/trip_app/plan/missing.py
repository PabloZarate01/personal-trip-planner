"""Everything a trip still needs, gathered from all of its notes in one list.

Sources, by section heading (see ``sections.SECTION_ALIASES``):

- ``## Pendientes``: unchecked boxes and plain items. Items that ask to decide or confirm
  something are decisions.
- ``## Horarios verificados`` and ``## Itinerario``: lines that say to verify a time, or that
  sources differ.
- Day headings of the itinerary (``## Sábado 24 · Asakusa``): rows and lines that say to
  verify, or whose time is still open ("Por definir").
- ``## Flujo`` / ``## Recordatorios``: unchecked boxes, and dated lines due soon.
- The reservations table: rows that aren't booked, and booked rows whose notes ask to confirm.

Pure functions: the caller reads the notes and passes their text in.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date

from pydantic import ValidationError

from trip_app.plan.dates import find_date, is_upcoming
from trip_app.plan.itinerary import day_entries, parse_day_heading
from trip_app.plan.models import (
    PENDING_KINDS,
    FormatWarning,
    MissingReport,
    PendingItem,
    PendingKind,
    SourceRef,
)
from trip_app.plan.sections import NoteBody, Section, parse_sections
from trip_app.plan.words import DECIDE, VERIFY, asks
from trip_app.trips import Reservation, plain_text

__all__ = ["DECIDE", "UPCOMING_DAYS", "VERIFY", "NoteBody", "collect_missing"]

UPCOMING_DAYS = 60  # Dated reminders show up this many days ahead.


class _Collector:
    def __init__(self, anchor: date) -> None:
        self.anchor = anchor
        self.items: list[PendingItem] = []
        self.warnings: list[FormatWarning] = []
        self.done = 0
        self.total_tasks = 0

    def add(
        self,
        kind: PendingKind,
        text: str,
        note: str,
        line: int,
        *,
        due: date | None = None,
        detail: str | None = None,
        section: str | None = None,
    ) -> None:
        try:
            self.items.append(
                PendingItem(
                    kind=kind,
                    text=plain_text(text),
                    source=SourceRef(note=note, line=line),
                    due=due,
                    detail=detail or None,
                    section=section,
                )
            )
        except ValidationError:
            self.warn(note, line, "An item with no text was skipped.", section)

    def warn(self, note: str, line: int, message: str, section: str | None = None) -> None:
        self.warnings.append(
            FormatWarning(source=SourceRef(note=note, line=line), message=message, section=section)
        )

    def date_in(self, text: str) -> date | None:
        return find_date(text, self.anchor)


def _pending(collector: _Collector, note: str, section: Section) -> None:
    if not section.items:
        if section.lines:
            collector.warn(
                note,
                section.line,
                "Format not recognized: no list items, so nothing was read here. "
                "Write each item as “- [ ] task”.",
                section.title,
            )
        return
    for line in section.items:
        if line.depth != 1:
            continue  # Sub-items are details of their parent.
        collector.total_tasks += 1
        if line.checked:
            collector.done += 1
            continue
        kind: PendingKind = (
            "decision" if asks(DECIDE, line.text) or asks(VERIFY, line.text) else "task"
        )
        collector.add(
            kind,
            line.text,
            note,
            line.line,
            due=collector.date_in(line.text),
            section=section.title,
        )


def _to_verify(collector: _Collector, note: str, section: Section) -> None:
    for line in section.lines:
        if line.checked or not asks(VERIFY, line.text):
            continue
        collector.add("verify", line.text, note, line.line, section=section.title)


def _day_checks(collector: _Collector, note: str, section: Section) -> None:
    """Times still open or to verify in a day of the itinerary (``## Sábado 24 · ...``)."""
    for entry in day_entries(section, note):
        if entry.needs_check:
            when = " · ".join(part for part in (entry.time, entry.detail) if part)
            collector.add(
                "verify", entry.text, note, entry.source.line, detail=when, section=section.title
            )


def _reminders(collector: _Collector, note: str, section: Section, today: date) -> None:
    for line in section.lines:
        if line.checked:
            continue
        due = collector.date_in(line.text)
        if line.checked is False or (due is not None and is_upcoming(due, today, UPCOMING_DAYS)):
            collector.add("reminder", line.text, note, line.line, due=due, section=section.title)


def _reservations(collector: _Collector, note: str, reservations: Iterable[Reservation]) -> None:
    for row in reservations:
        line = row.line or 1
        if row.open:
            kind: PendingKind = "decision" if asks(DECIDE, row.status) else "reservation"
            detail = " · ".join(part for part in (row.status, row.notes) if part)
            collector.add(kind, row.item, note, line, due=row.deadline, detail=detail)
        elif row.notes and asks(VERIFY, row.notes):
            collector.add("verify", row.item, note, line, detail=row.notes)


def _sort_key(item: PendingItem) -> tuple[bool, date, int, str, int]:
    return (
        item.due is None,
        item.due or date.max,
        PENDING_KINDS.index(item.kind),
        item.source.note,
        item.source.line,
    )


def collect_missing(
    notes: Sequence[NoteBody],
    *,
    today: date,
    anchor: date,
    reservations: tuple[str, Iterable[Reservation]] | None = None,
) -> MissingReport:
    """What's left to do for a trip, earliest deadline first; undated items go last.

    ``anchor`` picks the year of dates written without one (use the trip's start).
    ``reservations`` is the reservations note's name and its parsed rows.
    """
    collector = _Collector(anchor)
    for note in notes:
        for section in parse_sections(note.body, note.offset):
            match section.key:
                case "pending":
                    _pending(collector, note.name, section)
                case "verified_times" | "itinerary":
                    _to_verify(collector, note.name, section)
                case "reminders":
                    _reminders(collector, note.name, section, today)
                case None if parse_day_heading(section.title) is not None:
                    _day_checks(collector, note.name, section)
                case _:
                    pass
    if reservations is not None:
        _reservations(collector, *reservations)
    return MissingReport(
        items=tuple(sorted(collector.items, key=_sort_key)),
        done=collector.done,
        total_tasks=collector.total_tasks,
        warnings=tuple(collector.warnings),
    )
