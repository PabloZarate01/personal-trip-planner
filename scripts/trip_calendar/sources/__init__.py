"""Sources of days off. Each one returns ``DayOff`` items for the years asked."""

from __future__ import annotations

from collections.abc import Iterable

from trip_calendar.config import CalendarConfig, HolidaysSource, IcsSource
from trip_calendar.models import DayOff
from trip_calendar.sources import ics, public_holidays
from trip_offers.lib.http import PoliteClient


def collect_days_off(
    config: CalendarConfig,
    years: Iterable[int],
    *,
    client: PoliteClient | None,
    use_cache: bool = True,
) -> tuple[list[DayOff], list[str]]:
    """Return every configured day off for ``years``, sorted, and the credits to print.

    ``client`` is only needed when a configured source uses the network.
    """
    wanted = set(years)
    days: list[DayOff] = [day for day in config.days_off if day.day.year in wanted]
    credits: list[str] = []
    for source in config.sources:
        match source:
            case HolidaysSource():
                days.extend(
                    public_holidays.fetch_days_off(
                        source.country,
                        wanted,
                        subdivision=source.subdivision,
                        language=source.language,
                        exclude=source.exclude,
                    )
                )
                if public_holidays.CREDIT not in credits:
                    credits.append(public_holidays.CREDIT)
            case IcsSource(path=path):
                days.extend(day for day in ics.load_days_off(path) if day.day.year in wanted)
    return sorted(set(days)), credits


def needs_network(config: CalendarConfig) -> bool:
    """Whether a configured source fetches over HTTP. None of the built-in ones do today;
    the hook stays so an online source can be added without changing the callers."""
    del config
    return False
