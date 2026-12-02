"""National public holidays, from the ``holidays`` package (offline, no API key).

https://github.com/vacanza/holidays (MIT) ships the rules for each country and
subdivision, so nothing is fetched. Observed days (a holiday moved off a weekend) are
included, as the package returns them. Use ``exclude`` to drop holidays your employer
does not give off, for example Columbus Day in the US.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import holidays

from trip_calendar.models import CalendarError, DayOff

NAME = "holidays"
CREDIT = "Public holidays from the holidays package (https://github.com/vacanza/holidays)"


def fetch_days_off(
    country: str,
    years: Iterable[int],
    *,
    subdivision: str | None = None,
    language: str | None = None,
    exclude: Sequence[str] = (),
) -> list[DayOff]:
    """Return the public holidays of ``country`` in ``years``, minus the ``exclude`` names.

    ``exclude`` matches names case-insensitively and by substring, so "Columbus" also drops
    "Columbus Day (observed)".
    """
    try:
        calendar = holidays.country_holidays(
            country, subdiv=subdivision, years=sorted(set(years)), language=language
        )
    except NotImplementedError as exc:
        raise CalendarError(f"public holidays: {exc}") from None
    blocked = [name.casefold() for name in exclude]
    days = []
    for day, names in calendar.items():
        # Two holidays on one day come joined with "; ".
        for name in str(names).split("; "):
            if not any(word in name.casefold() for word in blocked):
                days.append(DayOff(day, name, NAME))
    return sorted(days)
