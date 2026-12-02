from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path

import pytest

from trip_calendar.config import (
    CalendarConfig,
    HolidaysSource,
    IcsSource,
    default_config_path,
    example_config,
    load_config,
    parse_config,
)
from trip_calendar.models import CalendarError


def _parse(text: str, base_dir: Path = Path("/base")) -> CalendarConfig:
    return parse_config(tomllib.loads(text), base_dir=base_dir)


def test_empty_config_uses_defaults() -> None:
    config = _parse("")
    assert config == CalendarConfig()
    assert config.weekend == frozenset({5, 6})


def test_example_config_is_valid_and_uses_us_holidays() -> None:
    config = _parse(example_config())
    assert config.sources == (HolidaysSource("US"),)
    assert config.days_off == ()


def test_full_config() -> None:
    config = _parse(
        """
        weekend = ["Fri", "sat"]
        vacation_days = 12

        [[sources]]
        type = "holidays"
        country = "us"
        subdivision = "ca"
        language = "en_US"
        exclude = [" Columbus "]

        [[sources]]
        type = "ics"
        path = "holidays/company.ics"

        [[days_off]]
        date = 2027-12-30
        end = 2027-12-31
        name = "Closure"
        """
    )
    assert config.weekend == frozenset({4, 5})
    assert config.vacation_days == 12
    assert config.sources == (
        HolidaysSource("US", "CA", "en_US", ("Columbus",)),
        IcsSource(Path("/base/holidays/company.ics")),
    )
    assert [day.day for day in config.days_off] == [date(2027, 12, 30), date(2027, 12, 31)]
    assert {day.source for day in config.days_off} == {"config"}


def test_holidays_needs_only_a_country() -> None:
    assert _parse('[[sources]]\ntype = "holidays"\ncountry = "MX"').sources == (
        HolidaysSource("MX"),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('weekend = ["sat", "funday"]', "unknown weekday"),
        ('weekend = "sat"', "weekend must be a list"),
        ("vacation_days = -1", "vacation_days"),
        ('[[sources]]\ntype = "gcal"', "unknown source type"),
        ('[[sources]]\ntype = "holidays"', "needs a country"),
        ('[[sources]]\ntype = "holidays"\ncountry = "MX"\nstate = "JAL"', "unknown holidays"),
        ('[[sources]]\ntype = "holidays"\ncountry = "US"\nexclude = "Columbus"', "exclude"),
        ('[[sources]]\ntype = "holidays"\ncountry = "US"\nsubdivision = 5', "subdivision"),
        ('[[sources]]\ntype = "ics"', "needs a path"),
        ('[[days_off]]\nname = "x"', "needs date"),
        ("[[days_off]]\ndate = 2027-01-05\nend = 2027-01-01", "end is before"),
        ("[[days_off]]\ndate = 2027-01-05T10:00:00", "needs date"),
        ("holidays = []", "unknown settings"),
    ],
)
def test_invalid_config(text: str, message: str) -> None:
    with pytest.raises(CalendarError, match=message):
        _parse(text)


def test_load_missing_file_suggests_init(tmp_path: Path) -> None:
    with pytest.raises(CalendarError, match="trip-calendar init"):
        load_config(tmp_path / "missing.toml")


def test_load_invalid_toml(tmp_path: Path) -> None:
    path = tmp_path / "calendar.toml"
    path.write_text("weekend = [", encoding="utf-8")
    with pytest.raises(CalendarError, match="invalid TOML"):
        load_config(path)


def test_relative_ics_path_is_read_from_config_folder(tmp_path: Path) -> None:
    path = tmp_path / "calendar.toml"
    path.write_text('[[sources]]\ntype = "ics"\npath = "company.ics"', encoding="utf-8")
    assert load_config(path).sources == (IcsSource(tmp_path / "company.ics"),)


def test_default_path_honors_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIP_CALENDAR_CONFIG", str(tmp_path / "mine.toml"))
    assert default_config_path() == tmp_path / "mine.toml"
    monkeypatch.delenv("TRIP_CALENDAR_CONFIG")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert default_config_path() == tmp_path / "xdg" / "trip-planner" / "calendar.toml"
