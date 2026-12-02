"""Typed results of reading a trip's notes. Validated on construction, like a schema.

These are pydantic dataclasses, so a value that doesn't fit (an empty item, a line number
below 1) raises ``ValidationError``. The parsers catch it and report a ``FormatWarning``
instead of failing the page.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints
from pydantic.dataclasses import dataclass

type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
type LineNumber = Annotated[int, Field(ge=1)]

# What a missing item asks for, in the order the page lists items that share a date.
type PendingKind = Literal["reservation", "decision", "verify", "task", "reminder"]
PENDING_KINDS: tuple[PendingKind, ...] = ("reservation", "decision", "verify", "task", "reminder")
PENDING_LABELS: dict[PendingKind, str] = {
    "reservation": "Book",
    "decision": "Decide or confirm",
    "verify": "Verify",
    "task": "To do",
    "reminder": "Reminder",
}


@dataclass(frozen=True)
class SourceRef:
    """Where a fact comes from: a note of the trip and a line in that file."""

    note: Text  # File name without ".md".
    line: LineNumber


@dataclass(frozen=True)
class PendingItem:
    kind: PendingKind
    text: Text
    source: SourceRef
    due: date | None = None
    detail: str | None = None  # Extra context, such as the reservation's notes.
    section: str | None = None  # The heading the item sits under, as written.

    @property
    def label(self) -> str:
        return PENDING_LABELS[self.kind]


@dataclass(frozen=True)
class FormatWarning:
    """A part of a note the parser recognized but couldn't read."""

    source: SourceRef
    message: Text
    section: str | None = None


@dataclass(frozen=True)
class MissingReport:
    items: tuple[PendingItem, ...] = ()
    done: int = 0  # Checked boxes under the pending sections.
    total_tasks: int = 0  # All boxes and items under the pending sections.
    warnings: tuple[FormatWarning, ...] = ()


# What a line of the day's plan is, guessed from its emoji or words. Drives its icon.
type EntryKind = Literal["flight", "transit", "border", "stay", "activity", "alternative", "note"]


@dataclass(frozen=True)
class ItineraryEntry:
    """One line of a day's plan: a table row, a list item or a line of text."""

    text: Text
    source: SourceRef
    kind: EntryKind = "activity"
    time: str | None = None  # As written: "13:44", "~07:30", "Tarde", "Por definir".
    detail: str | None = None
    needs_check: bool = False  # Says to verify something, or that a time is still open.

    @property
    def time_kind(self) -> Literal["exact", "approx", "label"] | None:
        """``"13:44"`` is exact, ``"~07:30"`` approximate, ``"Tarde"`` a label."""
        if not self.time:
            return None
        if re.fullmatch(r"\d{1,2}[:.h]\d{2}(?:\s*[-–]\s*\d{1,2}[:.h]\d{2})?", self.time.strip()):
            return "exact"
        return (
            "approx" if re.match(r"\s*(?:~|≈|ca\.?\s|aprox)", self.time, re.IGNORECASE) else "label"
        )


@dataclass(frozen=True)
class ItineraryDay:
    """A day of the plan, from a day heading such as ``## Sábado 17 · Lisboa → Oporto``."""

    title: str  # The heading without its date and tags; can be empty.
    source: SourceRef
    day: date | None = None  # None when the heading's date couldn't be placed in the trip.
    end: date | None = None  # Set when one heading covers several days.
    tags: tuple[str, ...] = ()  # Short labels from the heading, such as "Festivo".
    sleep: str | None = None  # Where the night is spent, from an overview table.
    entries: tuple[ItineraryEntry, ...] = ()

    @property
    def plan(self) -> tuple[ItineraryEntry, ...]:
        return tuple(entry for entry in self.entries if entry.kind != "alternative")

    @property
    def alternatives(self) -> tuple[ItineraryEntry, ...]:
        return tuple(entry for entry in self.entries if entry.kind == "alternative")

    @property
    def to_check(self) -> int:
        return sum(entry.needs_check for entry in self.entries)


@dataclass(frozen=True)
class Itinerary:
    days: tuple[ItineraryDay, ...] = ()
    warnings: tuple[FormatWarning, ...] = ()
