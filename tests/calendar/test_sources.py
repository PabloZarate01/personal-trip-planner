from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from tests.conftest import FIXTURES, read_fixture
from trip_calendar.config import CalendarConfig, HolidaysSource, IcsSource
from trip_calendar.models import CalendarError, DayOff
from trip_calendar.sources import collect_days_off, ics, needs_network, public_holidays

# Mexico's official days of rest in 2027 (Ley Federal del Trabajo, art. 74).
MEXICO_2027 = {
    date(2027, 1, 1): "Año Nuevo",
    date(2027, 2, 1): "Día de la Constitución",
    date(2027, 3, 15): "Natalicio de Benito Juárez",
    date(2027, 5, 1): "Día del Trabajo",
    date(2027, 9, 16): "Día de la Independencia",
    date(2027, 11, 15): "Día de la Revolución",
    date(2027, 12, 25): "Navidad",
}


def test_holidays_for_mexico() -> None:
    days = public_holidays.fetch_days_off("MX", [2027])
    assert {day.day: day.name for day in days} == MEXICO_2027
    assert {day.source for day in days} == {"holidays"}


def test_holidays_in_another_language() -> None:
    days = public_holidays.fetch_days_off("MX", [2027], language="en_US")
    assert days[1] == DayOff(date(2027, 2, 1), "Constitution Day", "holidays")


def test_holidays_include_observed_days_and_drop_excluded() -> None:
    days = public_holidays.fetch_days_off(
        "US", [2027], exclude=["columbus", "Veterans", "Juneteenth"]
    )
    names = {day.day: day.name for day in days}
    assert names[date(2027, 7, 5)] == "Independence Day (observed)"  # July 4 is a Sunday.
    assert names[date(2027, 11, 25)] == "Thanksgiving Day"
    assert not any("Columbus" in name or "Juneteenth" in name for name in names.values())
    assert date(2027, 11, 11) not in names


def test_holidays_for_a_state() -> None:
    days = public_holidays.fetch_days_off("US", [2027], subdivision="CA")
    assert DayOff(date(2027, 3, 31), "Cesar Chavez Day", "holidays") in days


@pytest.mark.parametrize(("country", "subdivision"), [("XX", None), ("US", "ZZ")])
def test_holidays_reject_unknown_places(country: str, subdivision: str | None) -> None:
    with pytest.raises(CalendarError, match="public holidays"):
        public_holidays.fetch_days_off(country, [2027], subdivision=subdivision)


def test_ics_reads_all_day_events() -> None:
    days = ics.parse_ics(read_fixture("calendar", "company.ics"))
    assert [(day.day, day.name) for day in days] == [
        (date(2027, 1, 1), "New Year's Day"),
        (date(2027, 5, 1), "Labour Day"),
        (date(2027, 9, 16), "Independence Day"),
        (date(2027, 12, 27), "Year-end closure, all offices"),
        (date(2027, 12, 28), "Year-end closure, all offices"),
        (date(2027, 12, 29), "Year-end closure, all offices"),
        (date(2027, 12, 30), "Year-end closure, all offices"),
    ]


def test_ics_warns_about_recurring_events(caplog: pytest.LogCaptureFixture) -> None:
    ics.parse_ics(read_fixture("calendar", "company.ics"))
    assert "recurring event 'Labour Day'" in caplog.text


def test_ics_rejects_invalid_dates() -> None:
    text = "BEGIN:VEVENT\nDTSTART;VALUE=DATE:20271340\nSUMMARY:x\nEND:VEVENT\n"
    with pytest.raises(CalendarError, match="invalid date"):
        ics.parse_ics(text)


def test_ics_rejects_end_before_start() -> None:
    text = "BEGIN:VEVENT\nDTSTART:20270105\nDTEND:20270101\nEND:VEVENT\n"
    with pytest.raises(CalendarError, match="invalid length"):
        ics.parse_ics(text)


def test_ics_missing_file(tmp_path: Path) -> None:
    with pytest.raises(CalendarError, match="cannot read"):
        ics.load_days_off(tmp_path / "missing.ics")


def test_collect_merges_sources_and_filters_years() -> None:
    manual = (
        DayOff(date(2027, 12, 24), "Closure", "config"),
        DayOff(date(2028, 1, 3), "Next year", "config"),
    )
    config = CalendarConfig(
        sources=(IcsSource(FIXTURES / "calendar" / "company.ics"),), days_off=manual
    )
    assert not needs_network(config)
    days, credits = collect_days_off(config, [2027], client=None)
    assert credits == []
    assert days[0] == DayOff(date(2027, 1, 1), "New Year's Day", "ics:company.ics")
    assert DayOff(date(2027, 12, 24), "Closure", "config") in days
    assert all(day.day.year == 2027 for day in days)
    assert days == sorted(days)


def test_collect_adds_public_holidays_and_credit() -> None:
    config = CalendarConfig(sources=(HolidaysSource("MX"), HolidaysSource("US")))
    assert not needs_network(config)
    days, credits = collect_days_off(config, [2027], client=None)
    assert credits == [public_holidays.CREDIT]
    # Both countries list New Year's Day; each keeps its own name.
    assert [day.name for day in days if day.day == date(2027, 1, 1)] == [
        "Año Nuevo",
        "New Year's Day",
    ]
