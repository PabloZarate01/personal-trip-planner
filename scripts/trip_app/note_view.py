"""Make long notes easier to scan in the app, without changing the notes.

A markdown-it core rule that runs after parsing:

- **Recommended badge.** A table cell, list item or paragraph that starts with
  ``⭐ Recomendado:``, ``**Recomendado:**`` or ``Recommended:`` gets a "Recommended" badge in
  place of that word, and its table row, item or paragraph is highlighted.
- **Rank chips.** In a table whose first header is ``#``, the numbers in that column show as
  chips: 1, 2, 3.
- **More details.** A long table cell, or a long one-line paragraph or list item, shows its
  first part (up to the first ``:``, ``.`` or ``;``) and folds the rest under a "More details"
  button. Paragraphs of several lines are left alone: each line can be linked to.

Only the HTML changes. Obsidian shows the note as written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token

RECOMMENDED_LABEL = "Recommended"
MORE_LABEL = "More details"
_BADGE = f'<span class="badge recommended">{RECOMMENDED_LABEL}</span> '

CELL_LIMIT = 90  # Cells longer than this, in plain characters, are folded.
TEXT_LIMIT = 240  # Same for one-line paragraphs and list items.
CELL_HEAD = (8, 80)  # The visible part of a cell: between these lengths.
TEXT_HEAD = (8, 200)

_MARK = r"(?:\*\*|__)?"
_RECOMMENDED = re.compile(
    rf"^\s*(?:⭐️?\s*)?({_MARK})\s*(?:recomendad[oa]|recommended)\s*(?::\s*({_MARK})|({_MARK})\s*:)\s*",
    re.IGNORECASE,
)
# Where a long text can be cut: after these, followed by a space.
_BREAKS = re.compile(r"(?<=[:.;])\s+|\s+·\s+|\s+—\s+")
_LINK = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\[\]|]*)?(?:\|([^\[\]]+))?\]\]|\[([^\]]*)\]\([^)]*\)")


@dataclass(slots=True)
class _Block:
    """The open token of the block an inline belongs to, and what kind of block it is."""

    token: Token
    kind: str  # "cell", "header", "item" or "paragraph".
    row: Token | None = None  # The table row, for cells.
    paragraph: Token | None = None  # The paragraph token, for paragraphs and items.
    item: Token | None = None  # The list item, for items.


def _plain(text: str) -> str:
    text = _LINK.sub(lambda m: m.group(2) or m.group(1) or m.group(3) or "", text)
    return re.sub(r"[*_`]", "", text).strip()


def _balanced(text: str) -> bool:
    """Whether cutting here keeps bold, code and links whole."""
    return (
        text.count("**") % 2 == 0
        and text.count("__") % 2 == 0
        and text.count("`") % 2 == 0
        and text.count("[") == text.count("]")
        and text.count("(") == text.count(")")
    )


def split_long(text: str, limit: int, head: tuple[int, int]) -> tuple[str, str] | None:
    """``"Hotel X: a long description…"`` -> ``("Hotel X:", "a long description…")``.

    None when the text is short enough, or when there's no good place to cut.
    """
    if len(_plain(text)) <= limit:
        return None
    low, high = head
    for match in _BREAKS.finditer(text):
        first, rest = text[: match.start()].rstrip(), text[match.end() :].strip()
        size = len(_plain(first))
        if size > high:
            break
        if size >= low and rest and _balanced(first) and _balanced(rest):
            return first, rest
    return None


def _html(content: str) -> Token:
    token = Token("html_inline", "", 0)
    token.content = content
    return token


def _inline(md: MarkdownIt, text: str, env: object) -> list[Token]:
    children: list[Token] = []
    md.inline.parse(text, md, env, children)
    return children


def _add_class(token: Token, name: str) -> None:
    current = token.attrGet("class")
    token.attrSet("class", f"{current} {name}" if current else name)


def _note_view(state: StateCore) -> None:
    md, env = state.md, state.env
    block: _Block | None = None
    row: Token | None = None
    items: list[Token] = []  # Open list items, innermost last.
    ranked = False  # The current table's first header is "#".
    first_cell = False
    for token in state.tokens:
        kind = token.type
        if kind == "table_open":
            ranked = False
        elif kind == "tr_open":
            row, first_cell = token, True
        elif kind in ("th_open", "td_open"):
            block = _Block(token, "header" if kind == "th_open" else "cell", row=row)
        elif kind in ("th_close", "td_close"):
            first_cell = False
        elif kind == "list_item_open":
            items.append(token)
        elif kind == "list_item_close":
            items.pop()
        elif kind == "paragraph_open":
            item = items[-1] if items else None
            block = _Block(token, "item" if item else "paragraph", paragraph=token, item=item)
        elif kind == "inline" and block is not None:
            text = token.content
            if block.kind == "header":
                if first_cell and text.strip() == "#":
                    ranked = True
                continue
            if block.kind == "cell" and first_cell and ranked and re.fullmatch(r"\d{1,2}", text):
                token.children = [_html(f'<span class="rank rank-{text}">{text}</span>')]
                continue
            badge = False
            if match := _RECOMMENDED.match(text):
                opened = match[1] and not (match[2] or match[3])
                text = ("**" if opened else "") + text[match.end() :]
                badge = True
                target = block.row if block.kind == "cell" else block.item or block.token
                if target is not None:
                    _add_class(target, "is-recommended")
            one_line = "\n" not in text
            parts = None
            if block.kind == "cell":
                parts = split_long(text, CELL_LIMIT, CELL_HEAD)
            elif one_line:
                parts = split_long(text, TEXT_LIMIT, TEXT_HEAD)
            if not badge and parts is None:
                continue
            children: list[Token] = []
            if badge:
                children.append(_html(_BADGE))
            if parts is None:
                children.extend(_inline(md, text, env))
            else:
                first, rest = parts
                children.extend(_inline(md, first, env))
                children.append(
                    _html(
                        f'<details class="more"><summary>{MORE_LABEL}</summary>'
                        '<span class="more-body">'
                    )
                )
                children.extend(_inline(md, rest, env))
                children.append(_html("</span></details>"))
                if block.paragraph is not None and not block.paragraph.hidden:
                    # A <details> can't sit inside a <p>: use a <div> for this paragraph.
                    block.paragraph.tag = "div"
                    _add_class(block.paragraph, "para")
                    paragraph_close = _closing(state.tokens, block.paragraph)
                    if paragraph_close is not None:
                        paragraph_close.tag = "div"
            token.children = children
        if kind in ("paragraph_close", "th_close", "td_close"):
            block = None


def _closing(tokens: list[Token], opening: Token) -> Token | None:
    start = tokens.index(opening)
    for token in tokens[start + 1 :]:
        if token.type == "paragraph_close" and token.level == opening.level:
            return token
    return None


def note_view_plugin(md: MarkdownIt) -> None:
    """Add the rule. It must run before ``line_ids``, which adds anchors to the children."""
    if "line_ids" in [rule.name for rule in md.core.ruler.__rules__]:
        md.core.ruler.before("line_ids", "note_view", _note_view)
    else:
        md.core.ruler.push("note_view", _note_view)


__all__ = ["MORE_LABEL", "RECOMMENDED_LABEL", "note_view_plugin", "split_long"]
