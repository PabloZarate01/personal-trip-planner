"""Find trip windows: runs of days off joined by a few vacation days.

A day is "off" when it falls on a weekend day or on a configured day off. Consecutive off
days form a run. A window joins one or more neighbouring runs; the work days between them
are the vacation days it costs. Only windows that include a day off on a weekday are
returned (otherwise every ordinary weekend would qualify).

For each such day off, we keep only the best trade-offs: a window is dropped when another
one around the same day off is at least as long and costs no more vacation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from trip_calendar.models import DayOff, Window

DEFAULT_MAX_VACATION = 5
DEFAULT_MIN_DAYS = 3


@dataclass(frozen=True, slots=True)
class _Run:
    start: date
    end: date


def _dates(start: date, end: date) -> Iterable[date]:
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def find_windows(
    days_off: Iterable[DayOff],
    *,
    start: date,
    end: date,
    weekend: frozenset[int],
    max_vacation: int = DEFAULT_MAX_VACATION,
    min_days: int = DEFAULT_MIN_DAYS,
) -> list[Window]:
    """Return windows within ``start``..``end``, sorted by start date and vacation cost.

    Windows that would continue past ``start`` or ``end`` are cut at those dates.
    """
    if end < start:
        raise ValueError("end is before start")
    if max_vacation < 0 or min_days < 1:
        raise ValueError("max_vacation must be >= 0 and min_days >= 1")

    by_day: dict[date, list[DayOff]] = defaultdict(list)
    for day_off in days_off:
        if start <= day_off.day <= end:
            by_day[day_off.day].append(day_off)

    def is_off(day: date) -> bool:
        return day.weekday() in weekend or day in by_day

    runs = _runs(start, end, is_off)
    # gaps[k] is the number of work days between runs[k] and runs[k + 1].
    gaps = [(runs[k + 1].start - runs[k].end).days - 1 for k in range(len(runs) - 1)]
    anchors = [
        index
        for index, run in enumerate(runs)
        if any(day in by_day and day.weekday() not in weekend for day in _dates(run.start, run.end))
    ]

    chosen: set[tuple[int, int]] = set()
    for anchor in anchors:
        chosen.update(_best_around(anchor, runs, gaps, max_vacation, min_days))

    windows = []
    for first, last in chosen:
        window_start, window_end = runs[first].start, runs[last].end
        windows.append(
            Window(
                start=window_start,
                end=window_end,
                vacation_dates=tuple(
                    day for day in _dates(window_start, window_end) if not is_off(day)
                ),
                days_off=tuple(
                    day_off
                    for day in _dates(window_start, window_end)
                    for day_off in sorted(by_day.get(day, ()))
                ),
            )
        )
    return sorted(windows, key=lambda window: (window.start, window.vacation_days, window.end))


def _runs(start: date, end: date, is_off: Callable[[date], bool]) -> list[_Run]:
    runs: list[_Run] = []
    run_start: date | None = None
    for day in _dates(start, end):
        if is_off(day):
            run_start = run_start or day
        elif run_start is not None:
            runs.append(_Run(run_start, day - timedelta(days=1)))
            run_start = None
    if run_start is not None:
        runs.append(_Run(run_start, end))
    return runs


def _best_around(
    anchor: int, runs: list[_Run], gaps: list[int], max_vacation: int, min_days: int
) -> list[tuple[int, int]]:
    """Return the (first, last) run pairs around ``anchor`` that are not dominated."""
    options: list[tuple[int, int, int, int]] = []  # (cost, days, first, last)
    left_cost = 0
    for first in range(anchor, -1, -1):
        if first < anchor:
            left_cost += gaps[first]
        if left_cost > max_vacation:
            break
        cost = left_cost
        for last in range(anchor, len(runs)):
            if last > anchor:
                cost += gaps[last - 1]
            if cost > max_vacation:
                break
            days = (runs[last].end - runs[first].start).days + 1
            if days >= min_days:
                options.append((cost, days, first, last))

    best: list[tuple[int, int]] = []
    longest = 0
    # Cheapest first; among equal cost, longest first. Keep an option only if it is
    # longer than every cheaper one.
    for cost, days, first, last in sorted(options, key=lambda o: (o[0], -o[1])):
        if days > longest:
            best.append((first, last))
            longest = days
        elif days == longest and best and _cost_of(best[-1], gaps) == cost:
            best.append((first, last))  # A tie: same length, same cost, other dates.
    return best


def _cost_of(pair: tuple[int, int], gaps: list[int]) -> int:
    first, last = pair
    return sum(gaps[first:last])
