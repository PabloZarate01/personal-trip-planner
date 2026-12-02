from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx

from tests.conftest import FIXTURES
from trip_calendar.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from trip_calendar.config import default_config_path
from trip_calendar.sources import public_holidays


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "calendar.toml"
    path.write_text(
        '[[sources]]\ntype = "holidays"\ncountry = "MX"\n\n'
        '[[days_off]]\ndate = 2027-12-24\nname = "Company closure"\n',
        encoding="utf-8",
    )
    return path


def test_windows_table(config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with respx.mock:  # Public holidays are built in: any request would fail.
        code = main(["--config", str(config), "windows", "--year", "2027", "--max-vacation", "3"])
    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "Sat 2027-09-11  Thu 2027-09-16  6" in out
    assert "Sep 13-15" in out
    assert public_holidays.CREDIT in out
    assert "Confirm days off with your employer" in out


def test_days_off_json_includes_manual_days(
    config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["--config", str(config), "days-off", "--year", "2027", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == EXIT_OK
    assert len(payload["days_off"]) == 8
    assert payload["days_off"][-2:] == [
        {"date": "2027-12-24", "name": "Company closure", "source": "config"},
        {"date": "2027-12-25", "name": "Navidad", "source": "holidays"},
    ]
    assert payload["credits"] == [public_holidays.CREDIT]


def test_vacation_days_caps_windows(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "calendar.toml"
    path.write_text(
        'vacation_days = 0\n[[sources]]\ntype = "holidays"\ncountry = "US"\n', encoding="utf-8"
    )
    assert main(["--config", str(path), "windows", "--year", "2027", "--format", "json"]) == 0
    windows = json.loads(capsys.readouterr().out)["windows"]
    assert windows
    assert {window["vacation_days"] for window in windows} == {0}


def test_unknown_country_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "calendar.toml"
    path.write_text('[[sources]]\ntype = "holidays"\ncountry = "XX"\n', encoding="utf-8")
    assert main(["--config", str(path), "days-off", "--year", "2027"]) == EXIT_ERROR
    assert "XX" in capsys.readouterr().err


def test_ics_only_config_needs_no_network(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "calendar.toml"
    ics_path = FIXTURES / "calendar" / "company.ics"
    path.write_text(f'[[sources]]\ntype = "ics"\npath = "{ics_path}"\n', encoding="utf-8")
    with respx.mock:  # Any request would fail: none is mocked.
        code = main(
            ["--config", str(path), "windows", "--from", "2027-12-20", "--to", "2028-01-09"]
        )
    out = capsys.readouterr().out
    assert code == EXIT_OK
    assert "Sat 2027-12-25  Thu 2027-12-30  6     0" in out
    assert "Sat 2027-12-25  Sun 2028-01-02  9     1         Dec 31" in out  # Crosses the year.
    assert public_holidays.CREDIT not in out


def test_missing_config_points_to_init(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["windows", "--year", "2027"]) == EXIT_ERROR
    assert "trip-calendar init" in capsys.readouterr().err


def test_init_writes_example_once(capsys: pytest.CaptureFixture[str]) -> None:
    path = default_config_path()
    assert main(["init"]) == EXIT_OK
    assert path.read_text(encoding="utf-8").startswith("# Work calendar")
    assert main(["init"]) == EXIT_USAGE
    assert "already exists" in capsys.readouterr().err
    assert main(["init", "--force"]) == EXIT_OK


def test_path_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["path"]) == EXIT_OK
    assert capsys.readouterr().out.strip() == str(default_config_path())


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--year", "2027", "--from", "2027-01-01", "--to", "2027-02-01"], "either --year"),
        (["--from", "2027-01-01"], "together"),
        (["--from", "2027-02-01", "--to", "2027-01-01"], "before"),
        (["--from", "2027-01-01", "--to", "2031-01-01"], "three years"),
    ],
)
def test_invalid_ranges(
    config: Path, args: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--config", str(config), "windows", *args]) == EXIT_ERROR
    assert message in capsys.readouterr().err
