"""Shared steps behind ``trip-calendar`` and the web app: gather days off, pick defaults."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date

from trip_calendar.config import CalendarConfig
from trip_calendar.models import DayOff
from trip_calendar.sources import collect_days_off, needs_network
from trip_calendar.windows import DEFAULT_MAX_VACATION
from trip_offers.lib.cache import DiskCache
from trip_offers.lib.http import DEFAULT_MIN_INTERVAL, PoliteClient


def default_max_vacation(config: CalendarConfig) -> int:
    """The vacation-day limit to use when none is given: the default, capped by the config."""
    if config.vacation_days is None:
        return DEFAULT_MAX_VACATION
    return min(DEFAULT_MAX_VACATION, config.vacation_days)


def gather_days_off(
    config: CalendarConfig,
    start: date,
    end: date,
    *,
    use_cache: bool = True,
    disk_cache: bool = True,
    min_interval: float = DEFAULT_MIN_INTERVAL,
) -> tuple[list[DayOff], list[str]]:
    """Return the days off between ``start`` and ``end`` (inclusive) and the credits to show.

    ``use_cache=False`` fetches again but still stores the result; ``disk_cache=False``
    neither reads nor writes the on-disk cache. A client is only opened when a configured
    source needs the network.
    """
    years = range(start.year, end.year + 1)
    with ExitStack() as stack:
        client = None
        if needs_network(config):
            cache = stack.enter_context(DiskCache.default()) if disk_cache else None
            client = stack.enter_context(PoliteClient(cache=cache, min_interval=min_interval))
        days, credits = collect_days_off(
            config, years, client=client, use_cache=use_cache and disk_cache
        )
    return [day for day in days if start <= day.day <= end], credits
