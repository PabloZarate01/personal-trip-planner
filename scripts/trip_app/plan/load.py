"""Read a trip's notes from disk and hand them to the pure parsers."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from trip_app.plan.itinerary import parse_itinerary
from trip_app.plan.missing import collect_missing
from trip_app.plan.models import FormatWarning, Itinerary, MissingReport, SourceRef
from trip_app.plan.sections import NoteBody
from trip_app.trips import RESERVATIONS_NOTE, Trip, read_note_text


def _read_notes(trip: Trip) -> tuple[list[NoteBody], list[FormatWarning]]:
    """The bodies of the trip's notes, and a warning for each note that couldn't be read."""
    notes: list[NoteBody] = []
    problems: list[FormatWarning] = []
    for note in trip.notes:
        text = read_note_text(note)
        if text.problem:
            problems.append(
                FormatWarning(
                    source=SourceRef(note=note.name, line=1),
                    message=f"{note.path.name} {text.problem}, so it was skipped.",
                )
            )
            continue
        notes.append(NoteBody(note.name, text.body, text.offset))
    return notes, problems


def missing_for_trip(trip: Trip, today: date) -> MissingReport:
    notes, problems = _read_notes(trip)
    has_reservations = trip.note(RESERVATIONS_NOTE) is not None
    report = collect_missing(
        notes,
        today=today,
        anchor=trip.start or today,
        reservations=(RESERVATIONS_NOTE, trip.reservations) if has_reservations else None,
    )
    if not problems:
        return report
    return MissingReport(
        items=report.items,
        done=report.done,
        total_tasks=report.total_tasks,
        warnings=(*problems, *report.warnings),
    )


def itinerary_for_trip(trip: Trip) -> Itinerary:
    notes, problems = _read_notes(trip)
    itinerary = parse_itinerary(notes, start=trip.start, end=trip.end)
    if not problems:
        return itinerary
    return Itinerary(days=itinerary.days, warnings=(*problems, *itinerary.warnings))


def notes_stamp(folder: Path) -> str:
    """A short fingerprint of the Markdown notes in a folder: changes when any note does."""
    digest = hashlib.sha256()
    try:
        paths = sorted(path for path in folder.iterdir() if path.suffix.lower() == ".md")
        for path in paths:
            stat = path.stat()
            digest.update(f"{path.name}\0{stat.st_mtime_ns}\0{stat.st_size}\n".encode())
    except OSError:
        digest.update(b"unreadable")
    return digest.hexdigest()[:16]
