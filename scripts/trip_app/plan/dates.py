"""Find a date written in a note line: ``2027-01-15``, ``15 ene``, ``1 de marzo de 2027``,
``Apr 21`` or ``April 21, 2027``. Pure functions."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

_MONTHS = {
    "ene": 1, "enero": 1, "jan": 1, "january": 1,
    "feb": 2, "febrero": 2, "february": 2,
    "mar": 3, "marzo": 3, "march": 3,
    "abr": 4, "abril": 4, "apr": 4, "april": 4,
    "may": 5, "mayo": 5,
    "jun": 6, "junio": 6, "june": 6,
    "jul": 7, "julio": 7, "july": 7,
    "ago": 8, "agosto": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "septiembre": 9, "setiembre": 9, "september": 9,
    "oct": 10, "octubre": 10, "october": 10,
    "nov": 11, "noviembre": 11, "november": 11,
    "dic": 12, "diciembre": 12, "dec": 12, "december": 12,
}  # fmt: skip
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})\s+(?:de\s+)?({_MONTH})\.?(?:\s+(?:de\s+)?(\d{{4}}))?\b")
_MONTH_DAY = re.compile(rf"\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b")


def fold(text: str) -> str:
    """Lowercase without accents, for matching words: "Día" -> "dia"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _nearest(month: int, day: int, anchor: date) -> date | None:
    """A date without a year: the one closest to ``anchor`` (the trip's start, say)."""
    candidates = [
        found
        for year in (anchor.year - 1, anchor.year, anchor.year + 1)
        if (found := _make(year, month, day)) is not None
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda found: abs(found - anchor))


def find_date(text: str, anchor: date) -> date | None:
    """The first date in ``text``. A date without a year takes the year closest to ``anchor``."""
    folded = fold(text)
    found: list[tuple[int, date]] = []
    match = _ISO.search(folded)
    if match and (day := _make(int(match[1]), int(match[2]), int(match[3]))) is not None:
        found.append((match.start(), day))
    for pattern, day_group, month_group, year_group in (
        (_DAY_MONTH, 1, 2, 3),
        (_MONTH_DAY, 2, 1, 3),
    ):
        if match := pattern.search(folded):
            month, day_number = _MONTHS[match[month_group]], int(match[day_group])
            if match[year_group]:
                day = _make(int(match[year_group]), month, day_number)
            else:
                day = _nearest(month, day_number, anchor)
            if day is not None:
                found.append((match.start(), day))
    return min(found, key=lambda pair: pair[0])[1] if found else None


def starts_with_date(text: str) -> bool:
    """Whether ``text`` opens with a date: ``22 de abril``, ``Apr 22``, ``2027-04-22``."""
    folded = fold(text).strip()
    return any(pattern.match(folded) for pattern in (_ISO, _DAY_MONTH, _MONTH_DAY))


def is_upcoming(day: date, today: date, within_days: int) -> bool:
    return today <= day <= today + timedelta(days=within_days)
