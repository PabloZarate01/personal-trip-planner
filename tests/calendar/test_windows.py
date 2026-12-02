from __future__ import annotations

from datetime import date

import pytest

from trip_calendar.models import DayOff, Window
from trip_calendar.output import format_dates
from trip_calendar.sources import public_holidays
from trip_calendar.windows import find_windows

WEEKEND = frozenset({5, 6})
YEAR_2027 = {"start": date(2027, 1, 1), "end": date(2027, 12, 31)}


def _spans(windows: list[Window]) -> list[tuple[str, str, int, int]]:
    return [(w.start.isoformat(), w.end.isoformat(), w.days, w.vacation_days) for w in windows]


# A hand-written spring closure: two days off, a weekend, two work days, two days off.
SPRING_CLOSURE = [
    DayOff(date(2027, 4, 22), "Spring closure I", "test"),
    DayOff(date(2027, 4, 23), "Spring closure II", "test"),
    DayOff(date(2027, 4, 28), "Spring closure III", "test"),
    DayOff(date(2027, 4, 29), "Spring closure IV", "test"),
]


@pytest.fixture(scope="module")
def mexico_2027() -> list[DayOff]:
    return public_holidays.fetch_days_off("MX", [2027])


def test_free_windows_only(mexico_2027: list[DayOff]) -> None:
    windows = find_windows(mexico_2027, weekend=WEEKEND, max_vacation=0, **YEAR_2027)
    assert _spans(windows) == [
        ("2027-01-01", "2027-01-03", 3, 0),  # New Year on a Friday.
        ("2027-01-30", "2027-02-01", 3, 0),  # Constitution Day, first Monday of February.
        ("2027-03-13", "2027-03-15", 3, 0),  # Benito Juárez, third Monday of March.
        ("2027-11-13", "2027-11-15", 3, 0),  # Revolution Day, third Monday of November.
    ]


def test_closure_trade_offs() -> None:
    windows = find_windows(SPRING_CLOSURE, weekend=WEEKEND, max_vacation=3, **YEAR_2027)
    assert _spans(windows) == [
        ("2027-04-22", "2027-04-25", 4, 0),
        ("2027-04-22", "2027-04-29", 8, 2),
        ("2027-04-22", "2027-05-02", 11, 3),
        ("2027-04-28", "2027-05-02", 5, 1),
    ]
    longest = next(w for w in windows if w.days == 11)
    assert longest.vacation_dates == (date(2027, 4, 26), date(2027, 4, 27), date(2027, 4, 30))
    assert [d.name for d in longest.days_off] == [day.name for day in SPRING_CLOSURE]


def test_holidays_on_weekends_do_not_anchor_windows(mexico_2027: list[DayOff]) -> None:
    windows = find_windows(mexico_2027, weekend=WEEKEND, max_vacation=4, **YEAR_2027)
    # Labor Day (May 1) and Christmas fall on Saturdays in 2027, so neither month has a window.
    months = {span[0][:7] for span in _spans(windows)}
    assert months == {"2027-01", "2027-03", "2027-09", "2027-11"}
    september = [span for span in _spans(windows) if span[0].startswith("2027-09")]
    assert september == [  # Independence Day on a Thursday.
        ("2027-09-11", "2027-09-16", 6, 3),
        ("2027-09-11", "2027-09-19", 9, 4),
        ("2027-09-16", "2027-09-19", 4, 1),
    ]


def test_dominated_windows_are_dropped() -> None:
    # A Wednesday holiday: Thu-Fri off gives 5 days for 2; Mon-Tue gives the same.
    holiday = [DayOff(date(2027, 3, 3), "Midweek", "test")]
    windows = find_windows(
        holiday,
        start=date(2027, 2, 20),
        end=date(2027, 3, 20),
        weekend=WEEKEND,
        max_vacation=2,
    )
    assert _spans(windows) == [
        ("2027-02-27", "2027-03-03", 5, 2),
        ("2027-03-03", "2027-03-07", 5, 2),
    ]


def test_min_days_filters_short_windows() -> None:
    holiday = [DayOff(date(2027, 3, 3), "Midweek", "test")]
    windows = find_windows(
        holiday,
        start=date(2027, 3, 1),
        end=date(2027, 3, 5),
        weekend=WEEKEND,
        max_vacation=0,
        min_days=1,
    )
    assert _spans(windows) == [("2027-03-03", "2027-03-03", 1, 0)]
    assert (
        find_windows(holiday, start=date(2027, 3, 1), end=date(2027, 3, 5), weekend=WEEKEND) == []
    )


def test_custom_weekend() -> None:
    # Friday-Saturday weekend: a Sunday holiday makes a three-day weekend.
    holiday = [DayOff(date(2027, 3, 7), "Sunday holiday", "test")]
    windows = find_windows(
        holiday,
        start=date(2027, 3, 1),
        end=date(2027, 3, 14),
        weekend=frozenset({4, 5}),
        max_vacation=0,
    )
    assert _spans(windows) == [("2027-03-05", "2027-03-07", 3, 0)]


def test_windows_are_cut_at_range_edges() -> None:
    holiday = [DayOff(date(2027, 1, 1), "New Year", "test")]  # A Friday.
    windows = find_windows(
        holiday, start=date(2027, 1, 1), end=date(2027, 1, 31), weekend=WEEKEND, max_vacation=0
    )
    assert _spans(windows) == [("2027-01-01", "2027-01-03", 3, 0)]


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError, match="before"):
        find_windows([], start=date(2027, 2, 1), end=date(2027, 1, 1), weekend=WEEKEND)
    with pytest.raises(ValueError, match="max_vacation"):
        find_windows([], weekend=WEEKEND, max_vacation=-1, **YEAR_2027)


def test_format_dates() -> None:
    days = [date(2027, 4, 26), date(2027, 4, 27), date(2027, 4, 30), date(2027, 5, 1)]
    assert format_dates(days) == "Apr 26-27, Apr 30-May 1"
    assert format_dates([date(2027, 6, 14)]) == "Jun 14"
    assert format_dates([]) == ""
