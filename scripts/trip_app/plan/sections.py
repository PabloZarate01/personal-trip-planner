"""Split a note into its ``##`` sections and the lines under each, using the Markdown syntax
tree (markdown-it tokens) rather than regular expressions over the raw text.

Only level-2 headings start a section. A heading is recognized by its first words, compared
without case or accents, so ``## Pendientes``, ``## pendiente`` and ``## To do`` all count.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

from trip_app.plan.dates import fold

type SectionKey = Literal["itinerary", "verified_times", "budget", "pending", "reminders"]

# Heading words for each section, in Spanish and English. Matching is on the first words.
SECTION_ALIASES: dict[SectionKey, tuple[str, ...]] = {
    "itinerary": ("itinerario", "itinerary"),
    "verified_times": ("horarios verificados", "horarios", "verified times", "opening hours"),
    "budget": ("presupuesto", "budget"),
    "pending": ("pendientes", "pendiente", "por hacer", "to do", "todo", "to-do", "open items"),
    "reminders": ("flujo", "recordatorios", "reminders", "timeline"),
}
_TASK = re.compile(r"^\[([ xX])\](?:\s+|$)")
_LEADING = re.compile(r"^[^\w]+|^\d+[.)]\s*", re.UNICODE)


@dataclass(frozen=True, slots=True)
class NoteBody:
    """A note's body and where it sits in its file."""

    name: str  # File name without ".md".
    body: str
    offset: int = 0  # Frontmatter lines before the body.


@dataclass(frozen=True, slots=True)
class Line:
    """One line of text under a heading: a list item or a line of a paragraph."""

    text: str  # Inline Markdown, without the task box.
    line: int  # Line in the file, from 1.
    checked: bool | None = None  # For "- [ ]" / "- [x]" items; None when there's no box.
    item: bool = False  # The first line of a list item (rather than a paragraph line).
    depth: int = 0  # List nesting: 0 for paragraphs, 1 for top-level items.


@dataclass(frozen=True, slots=True)
class Row:
    """One row of a Markdown table under a heading."""

    cells: tuple[str, ...]  # Inline Markdown of each cell.
    line: int  # Line in the file, from 1.
    header: bool = False


@dataclass(frozen=True, slots=True)
class Section:
    title: str
    key: SectionKey | None
    line: int
    lines: tuple[Line, ...] = field(default=())
    rows: tuple[Row, ...] = field(default=())

    @property
    def items(self) -> tuple[Line, ...]:
        return tuple(line for line in self.lines if line.item)


def section_key(title: str) -> SectionKey | None:
    """``"Pendientes (abril)"`` -> ``"pending"``; an unknown heading -> None."""
    words = fold(title).strip()
    while (stripped := _LEADING.sub("", words, count=1).strip()) != words:
        words = stripped  # Drop leading emoji, bullets and numbering such as "3. ".
    for key, aliases in SECTION_ALIASES.items():
        for alias in aliases:
            if words == alias or (words.startswith(alias) and not words[len(alias)].isalnum()):
                return key
    return None


def _parser() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


def _inline_lines(token: Token, offset: int) -> Iterator[tuple[int, str]]:
    start = (token.map[0] if token.map else 0) + 1 + offset
    for index, text in enumerate(token.content.split("\n")):
        yield start + index, text.strip()


def parse_sections(body: str, offset: int = 0) -> tuple[Section, ...]:
    """The note's ``##`` sections with their lines and table rows. Text before the first one
    is skipped.

    ``offset`` is the number of lines before ``body`` in the file (its frontmatter).
    """
    tokens = _parser().parse(body)
    sections: list[Section] = []
    title: str | None = None
    title_line = 0
    lines: list[Line] = []
    rows: list[Row] = []
    cells: list[str] = []
    row_line = 0
    in_head = False
    depth = 0
    item_starts = False
    in_table = False
    heading: Token | None = None

    def close() -> None:
        if title is not None:
            sections.append(
                Section(title, section_key(title), title_line, tuple(lines), tuple(rows))
            )

    for token in tokens:
        kind = token.type
        if kind == "heading_open":
            heading = token
            continue
        if heading is not None and kind == "inline":
            if heading.tag in ("h1", "h2"):
                close()
                lines, rows = [], []
                title = token.content.strip() if heading.tag == "h2" else None
                title_line = (heading.map[0] if heading.map else 0) + 1 + offset
            heading = None
            continue
        if kind in ("bullet_list_open", "ordered_list_open"):
            depth += 1
        elif kind in ("bullet_list_close", "ordered_list_close"):
            depth -= 1
        elif kind in ("list_item_open", "list_item_close"):
            item_starts = kind == "list_item_open"
        elif kind == "table_open":
            in_table = True
        elif kind == "table_close":
            in_table = False
        elif kind in ("thead_open", "thead_close"):
            in_head = kind == "thead_open"
        elif kind == "tr_open":
            cells, row_line = [], (token.map[0] if token.map else 0) + 1 + offset
        elif kind == "tr_close" and title is not None:
            rows.append(Row(tuple(cells), row_line, header=in_head))
        elif kind == "inline" and in_table:
            cells.append(token.content.strip())
        elif kind == "inline" and title is not None and not in_table:
            found = list(_inline_lines(token, offset))
            if item_starts and depth:
                # A list item is one line, even when its text wraps onto the next ones.
                first_line, _ = found[0]
                text = " ".join(part for _, part in found if part)
                checked = None
                if match := _TASK.match(text):
                    checked = match[1] != " "
                    text = text[match.end() :]
                lines.append(Line(text, first_line, checked, item=True, depth=depth))
            else:
                lines.extend(Line(text, number, depth=depth) for number, text in found if text)
            item_starts = False
    close()
    return tuple(sections)
