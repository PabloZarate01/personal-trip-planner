from __future__ import annotations

from datetime import date

from trip_app import calendar_view
from trip_calendar.models import DayOff, Window

WEEKEND = frozenset({5, 6})
SPRING_CLOSURE = (
    DayOff(date(2027, 4, 22), "Spring closure I", "config"),
    DayOff(date(2027, 4, 23), "Spring closure II", "config"),
)
LONG_WEEKEND = Window(date(2027, 4, 22), date(2027, 4, 25), (), SPRING_CLOSURE)
BRIDGED = Window(
    date(2027, 4, 22), date(2027, 4, 29), (date(2027, 4, 26), date(2027, 4, 27)), SPRING_CLOSURE
)


def _cell(months: list[calendar_view.MonthGrid], day: date) -> calendar_view.DayCell:
    for week in months[day.month - 1].weeks:
        for cell in week:
            if cell and cell.day == day:
                return cell
    raise AssertionError(day)


def test_month_grids_mark_days() -> None:
    months = calendar_view.month_grids(
        2027,
        SPRING_CLOSURE,
        [LONG_WEEKEND, BRIDGED],
        weekend=WEEKEND,
        selected=BRIDGED,
        today=date(2027, 4, 1),
    )
    assert [month.name for month in months][:2] == ["January", "February"]
    assert _cell(months, date(2027, 4, 22)).classes == "off free selected"
    assert _cell(months, date(2027, 4, 24)).classes == "weekend free selected"
    assert _cell(months, date(2027, 4, 26)).classes == "selected vacation"
    assert _cell(months, date(2027, 4, 30)).classes == ""
    assert _cell(months, date(2027, 4, 1)).classes == "today"
    assert "Spring closure I" in _cell(months, date(2027, 4, 22)).label
    assert "vacation day to request" in _cell(months, date(2027, 4, 26)).label


def test_month_grids_start_on_monday_and_pad() -> None:
    months = calendar_view.month_grids(
        2027, (), [], weekend=WEEKEND, selected=None, today=date(2027, 1, 1)
    )
    first_week = months[0].weeks[0]  # January 1, 2027 is a Friday.
    assert first_week[:4] == (None, None, None, None)
    assert first_week[4] is not None
    assert first_week[4].day == date(2027, 1, 1)
    assert all(len(week) == 7 for month in months for week in month.weeks)


def test_window_keys_round_trip() -> None:
    key = calendar_view.window_key(BRIDGED)
    assert key == "2027-04-22..2027-04-29"
    assert calendar_view.find_window([LONG_WEEKEND, BRIDGED], key) is BRIDGED
    assert calendar_view.find_window([LONG_WEEKEND], key) is None
    assert calendar_view.find_window([LONG_WEEKEND], None) is None


def test_summary() -> None:
    summary = calendar_view.summarize(SPRING_CLOSURE, [LONG_WEEKEND, BRIDGED], WEEKEND)
    assert summary.weekday_days_off == 2
    assert summary.windows == 2
    assert summary.free_windows == 1
    assert summary.longest is BRIDGED


def test_labels_and_prompt() -> None:
    assert calendar_view.range_label(BRIDGED) == "Thu, Apr 22 – Thu, Apr 29"
    new_year = Window(date(2027, 12, 31), date(2028, 1, 2), (), ())
    assert calendar_view.range_label(new_year) == "Fri, Dec 31, 2027 – Sun, Jan 2, 2028"
    prompt = calendar_view.planning_prompt(BRIDGED)
    assert "2027-04-22 to 2027-04-29 (8 days)" in prompt
    assert "Vacation days I would request: 2027-04-26, 2027-04-27" in prompt
    assert "Spring closure I, Spring closure II" in prompt
    assert "No vacation days needed" in calendar_view.planning_prompt(LONG_WEEKEND)
