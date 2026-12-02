"""Read trip plans written by the travel-planner-pro skill. The app never writes to them.

Each trip is a folder in the trips folder (``2027-04-lisbon/``) with Markdown notes. The
summary note (``00-summary.md``) carries the trip's facts in its frontmatter; the
reservations note holds a table with status and deadline columns. Everything is optional:
a folder with any Markdown note is listed, and missing facts come from the folder name.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import yaml
from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.rules_core import StateCore
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from mdit_py_plugins.tasklists import tasklists_plugin

from trip_app.note_view import note_view_plugin

log = logging.getLogger(__name__)

SUMMARY_NOTE = "00-summary"
RESERVATIONS_NOTE = "reservations"
NOTE_LABELS = {
    "00-summary": "Summary",
    "itinerary": "Itinerary",
    "reservations": "Reservations",
    "budget": "Budget",
    "logistics": "Logistics",
}
STATUSES = ("idea", "planning", "booked", "done", "cancelled")
CLOSED_RESERVATION = re.compile(
    r"^\s*(booked|done|cancel|confirmed|confirmad[oa]|reservad[oa]|pagad[oa]|hecho|listo)",
    re.IGNORECASE,
)
MAX_NOTE_BYTES = 1_000_000

_FOLDER_RE = re.compile(r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<place>.+)$")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_WIKILINK_RE = re.compile(r"\[\[([^\[\]|#]+)(?:#([^\[\]|]*))?(?:\|([^\[\]]+))?\]\]")

Phase = Literal["ongoing", "upcoming", "undated", "past"]


@dataclass(frozen=True, slots=True)
class Note:
    name: str  # File name without ".md".
    path: Path

    @property
    def label(self) -> str:
        return NOTE_LABELS.get(self.name, self.name.replace("-", " ").capitalize())


@dataclass(frozen=True, slots=True)
class Reservation:
    item: str
    status: str
    deadline: date | None
    notes: str = ""
    line: int | None = None  # Line of the table row in the note file, from 1.

    @property
    def open(self) -> bool:
        return not CLOSED_RESERVATION.match(self.status)


@dataclass(frozen=True, slots=True)
class Trip:
    slug: str
    path: Path
    title: str
    origin: str | None = None
    destination: str | None = None
    start: date | None = None
    end: date | None = None
    status: str | None = None
    travelers: int | None = None
    budget_total: Decimal | None = None
    currency: str | None = None
    vacation_days: tuple[date, ...] = ()  # Work days the traveler takes off for the trip.
    notes: tuple[Note, ...] = ()
    reservations: tuple[Reservation, ...] = ()
    warnings: tuple[str, ...] = field(default=())

    @property
    def days(self) -> int | None:
        if self.start and self.end and self.end >= self.start:
            return (self.end - self.start).days + 1
        return None

    def phase(self, today: date) -> Phase:
        if self.start is None:
            return "undated"
        end = self.end or self.start
        if end < today:
            return "past"
        if self.start <= today:
            return "ongoing"
        return "upcoming"

    def note(self, name: str) -> Note | None:
        return next((note for note in self.notes if note.name == name), None)


@dataclass(frozen=True, slots=True)
class Deadline:
    day: date
    trip: Trip
    reservation: Reservation


# Reading notes


def split_frontmatter(text: str) -> tuple[dict[str, Any], str, str | None]:
    """Return (frontmatter, body, problem). A broken frontmatter is reported, not raised."""
    if not text.startswith("---"):
        return {}, text, None
    lines = text.splitlines(keepends=True)
    if lines[0].strip() != "---":
        return {}, text, None
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            raw = "".join(lines[1:index])
            body = "".join(lines[index + 1 :])
            try:
                data = yaml.safe_load(raw) or {}
            except yaml.YAMLError as exc:
                return {}, body, f"frontmatter is not valid YAML ({exc.__class__.__name__})"
            if not isinstance(data, dict):
                return {}, body, "frontmatter is not a set of fields"
            return data, body, None
    return {}, text, "frontmatter is not closed with ---"


@dataclass(frozen=True, slots=True)
class NoteText:
    meta: dict[str, Any]
    body: str
    offset: int = 0  # Lines before the body (the frontmatter), to map body lines to file lines.
    problem: str | None = None  # Why the note couldn't be read, if it couldn't.


def read_note_text(note: Note) -> NoteText:
    """Frontmatter and body of a note. Oversized or unreadable notes come back empty."""
    try:
        if note.path.stat().st_size > MAX_NOTE_BYTES:
            return NoteText({}, "", problem="too large to read")
        text = note.path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return NoteText({}, "", problem=f"couldn't be read ({exc.strerror})")
    data, body, _ = split_frontmatter(text)
    return NoteText(data, body, text[: len(text) - len(body)].count("\n"))


def read_note(note: Note) -> tuple[dict[str, Any], str]:
    """Frontmatter and body of a note, with a message in place of a body that can't be read."""
    text = read_note_text(note)
    if text.problem == "too large to read":
        return {}, "*This note is too large to show here. Open it in Obsidian.*"
    if text.problem:
        return {}, f"*This note {text.problem}.*"
    return text.meta, text.body


# Field parsing


def _date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() and number >= 0 else None


def _vacation_days(
    value: Any, start: date | None, end: date | None
) -> tuple[tuple[date, ...], list[str]]:
    """The ``vacation_days`` list, sorted and without repeats, plus warnings to show."""
    if value is None:
        return (), []
    if isinstance(value, (date, str)):
        value = [value]
    if not isinstance(value, list):
        return (), ["vacation_days must be a list of dates such as [2027-04-26, 2027-04-27]."]
    days: set[date] = set()
    warnings: list[str] = []
    for item in value:
        day = _date(item)
        if day is None:
            warnings.append(f"vacation_days: {item!r} is not a date (use YYYY-MM-DD).")
        else:
            days.add(day)
    if start is not None:
        outside = sorted(day for day in days if not start <= day <= (end or start))
        if outside:
            listed = ", ".join(day.isoformat() for day in outside)
            warnings.append(f"vacation_days outside the trip dates: {listed}.")
    return tuple(sorted(days)), warnings


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None


def _from_folder(slug: str) -> tuple[str, date | None]:
    """``2027-04-mexico-city`` -> ("Mexico City", April 1, 2027)."""
    match = _FOLDER_RE.match(slug)
    if not match:
        return slug.replace("-", " ").title(), None
    place = match["place"].replace("-", " ").title()
    try:
        month = date(int(match["year"]), int(match["month"]), 1)
    except ValueError:
        month = None
    return place, month


# Reservations table


def parse_reservations(body: str, line_offset: int = 0) -> tuple[Reservation, ...]:
    """Read the first Markdown table that has a status column and a deadline column.

    ``line_offset`` is the number of lines before the body, so rows know their line in the file.
    """
    tokens = _markdown().parse(body)
    rows: list[tuple[int | None, list[str]]] = []
    in_table = False
    row: list[str] = []
    row_line: int | None = None
    for token in tokens:
        if token.type == "table_open":
            in_table, rows = True, []
        elif token.type == "table_close":
            reservations = _table_reservations(rows)
            if reservations is not None:
                return reservations
            in_table = False
        elif in_table and token.type == "tr_open":
            row, row_line = [], token.map[0] + 1 + line_offset if token.map else None
        elif in_table and token.type == "tr_close":
            rows.append((row_line, row))
        elif in_table and token.type == "inline":
            row.append(token.content.strip())
    return ()


def _table_reservations(
    rows: list[tuple[int | None, list[str]]],
) -> tuple[Reservation, ...] | None:
    if not rows:
        return None
    header = [cell.casefold() for cell in rows[0][1]]
    status = next((i for i, cell in enumerate(header) if "status" in cell), None)
    deadline = next((i for i, cell in enumerate(header) if "deadline" in cell), None)
    if status is None or deadline is None:
        return None
    item = next((i for i, cell in enumerate(header) if i not in (status, deadline)), 0)
    notes = next((i for i, cell in enumerate(header) if "note" in cell or "nota" in cell), None)
    result = []
    for line, cells in rows[1:]:
        if len(cells) <= max(status, deadline, item):
            continue
        found = _ISO_DATE_RE.search(cells[deadline])
        result.append(
            Reservation(
                item=plain_text(cells[item]),
                status=plain_text(cells[status]),
                deadline=_date(found.group(1)) if found else None,
                notes=plain_text(cells[notes]) if notes is not None and notes < len(cells) else "",
                line=line,
            )
        )
    return tuple(result)


def plain_text(cell: str) -> str:
    """Drop the Markdown emphasis and wikilink brackets that are common in table cells."""
    cell = _WIKILINK_RE.sub(lambda m: m.group(3) or m.group(1), cell)
    return re.sub(r"[*_`]", "", cell).strip()


# Loading trips


def _notes(folder: Path) -> tuple[Note, ...]:
    notes = []
    for path in folder.iterdir():
        if path.suffix.lower() != ".md" or path.name.startswith(".") or not path.is_file():
            continue
        if not path.resolve().is_relative_to(folder.resolve()):
            continue  # A symlink that points out of the trip folder.
        notes.append(Note(path.stem, path))
    order = list(NOTE_LABELS)
    return tuple(
        sorted(
            notes,
            key=lambda note: (
                order.index(note.name) if note.name in order else len(order),
                note.name,
            ),
        )
    )


def load_trip(folder: Path) -> Trip | None:
    notes = _notes(folder)
    if not notes:
        return None
    slug = folder.name
    place, month = _from_folder(slug)
    warnings: list[str] = []
    meta: dict[str, Any] = {}
    summary = next((note for note in notes if note.name == SUMMARY_NOTE), None)
    if summary is not None:
        try:
            text = summary.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            text = ""
            warnings.append(f"Couldn't read {summary.path.name}: {exc.strerror}.")
        meta, _, problem = split_frontmatter(text)
        if problem:
            warnings.append(f"{summary.path.name}: {problem}.")
    else:
        warnings.append(f"No {SUMMARY_NOTE}.md, so the trip's facts come from the folder name.")

    start, end = _date(meta.get("start")), _date(meta.get("end"))
    if start and end and end < start:
        warnings.append("The end date is before the start date.")
    travelers = meta.get("travelers")
    status = _text(meta.get("status"))
    vacation_days, vacation_warnings = _vacation_days(meta.get("vacation_days"), start, end)
    warnings.extend(vacation_warnings)

    reservations: tuple[Reservation, ...] = ()
    reservations_note = next((note for note in notes if note.name == RESERVATIONS_NOTE), None)
    if reservations_note is not None:
        text = read_note_text(reservations_note)
        reservations = parse_reservations(text.body, text.offset)

    return Trip(
        slug=slug,
        path=folder,
        title=_text(meta.get("title")) or place,
        origin=_text(meta.get("origin")),
        destination=_text(meta.get("destination")) or (place if month else None),
        start=start,
        end=end,
        status=status.casefold() if status else None,
        travelers=travelers if isinstance(travelers, int) and travelers > 0 else None,
        budget_total=_decimal(meta.get("budget_total")),
        currency=_text(meta.get("currency")),
        vacation_days=vacation_days,
        notes=notes,
        reservations=reservations,
        warnings=tuple(warnings),
    )


def load_trips(trips_dir: Path) -> list[Trip]:
    """Every trip folder, newest start first. Hidden folders are skipped."""
    trips = []
    root = trips_dir.resolve()
    for folder in trips_dir.iterdir():
        if folder.name.startswith(".") or not folder.is_dir():
            continue
        if not folder.resolve().is_relative_to(root):
            continue
        try:
            trip = load_trip(folder)
        except OSError as exc:
            log.warning("skipping %s: %s", folder, exc)
            continue
        if trip is not None:
            trips.append(trip)
    return sorted(trips, key=lambda trip: (trip.start or date.max, trip.slug))


def find_trip(trips_dir: Path, slug: str) -> Trip | None:
    """The trip in folder ``slug``, refusing anything that isn't a direct child folder."""
    if not slug or slug.startswith(".") or "/" in slug or "\\" in slug:
        return None
    folder = trips_dir / slug
    try:
        if not folder.is_dir() or folder.resolve().parent != trips_dir.resolve():
            return None
        return load_trip(folder)
    except OSError:
        return None


def open_deadlines(trips: Iterable[Trip]) -> list[Deadline]:
    """Reservations still to act on, earliest deadline first."""
    found = [
        Deadline(reservation.deadline, trip, reservation)
        for trip in trips
        if trip.status != "cancelled"
        for reservation in trip.reservations
        if reservation.open and reservation.deadline is not None
    ]
    return sorted(found, key=lambda deadline: (deadline.day, deadline.trip.slug))


# Markdown rendering


def _wikilink_rule(
    note_names: frozenset[str], base_url: str
) -> Callable[[StateInline, bool], bool]:
    def rule(state: StateInline, silent: bool) -> bool:
        if not state.src.startswith("[[", state.pos):
            return False
        match = _WIKILINK_RE.match(state.src, state.pos)
        if not match:
            return False
        if not silent:
            target, label = match.group(1).strip(), (match.group(3) or match.group(1)).strip()
            if target in note_names:
                token = state.push("link_open", "a", 1)
                token.attrs = {"href": f"{base_url}/{quote(target)}"}
                state.push("text", "", 0).content = label
                state.push("link_close", "a", -1)
            else:
                state.push("text", "", 0).content = label
        state.pos = match.end()
        return True

    return rule


def _markdown(note_names: frozenset[str] = frozenset(), base_url: str = "") -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    md.use(tasklists_plugin)
    md.inline.ruler.before("link", "wikilink", _wikilink_rule(note_names, base_url))

    def external_links(
        renderer: RendererHTML, tokens: list[Token], idx: int, options: Any, env: Any
    ) -> str:
        href = tokens[idx].attrGet("href") or ""
        if isinstance(href, str) and href.startswith(("http://", "https://")):
            tokens[idx].attrSet("target", "_blank")
            tokens[idx].attrSet("rel", "noopener noreferrer")
        return renderer.renderToken(tokens, idx, options, env)

    md.add_render_rule("link_open", external_links)
    md.core.ruler.push("line_ids", _line_ids)
    return md


_ANCHORED = frozenset(
    {"heading_open", "paragraph_open", "list_item_open", "blockquote_open", "table_open", "tr_open"}
)


def _line_ids(state: StateCore) -> None:
    """Give blocks an ``id="L<line>"`` with their line in the file, so items can link to it.

    Lines inside a paragraph (one per itinerary day, say) get an empty anchor at the start of
    each line. ``env["line_offset"]`` is the number of frontmatter lines before the body.
    """
    offset = state.env.get("line_offset", 0) if isinstance(state.env, dict) else 0
    seen: set[int] = set()

    def anchor(line: int) -> Token:
        token = Token("html_inline", "", 0)
        token.content = f'<span class="line-anchor" id="L{line}"></span>'
        return token

    for token in state.tokens:
        if token.nesting == 1 and token.map and token.type in _ANCHORED:
            line = token.map[0] + 1 + offset
            if line not in seen:
                seen.add(line)
                token.attrSet("id", f"L{line}")
        elif token.type == "inline" and token.map and token.children:
            line = token.map[0] + 1 + offset
            children: list[Token] = []
            for child in token.children:
                children.append(child)
                if child.type in ("softbreak", "hardbreak"):
                    line += 1
                    if line not in seen:
                        seen.add(line)
                        children.append(anchor(line))
            token.children = children


def render_note(trip: Trip, body: str, line_offset: int = 0) -> str:
    """HTML for a note. Raw HTML in notes is escaped; wikilinks point to the trip's notes."""
    names = frozenset(note.name for note in trip.notes)
    md = _markdown(names, f"/trips/{quote(trip.slug)}")
    md.use(note_view_plugin)
    return md.render(body, {"line_offset": line_offset})
