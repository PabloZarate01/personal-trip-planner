"""Trips on the calendar: blocks for each trip and the vacation days it plans to take."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FIXTURES
from trip_app import calendar_view, trips
from trip_app.app import create_app
from trip_app.settings import save_trips_dir
from trip_calendar.models import DayOff

WEEKEND = frozenset({5, 6})
SPRING_CLOSURE = (
    DayOff(date(2027, 4, 22), "Spring closure", "config"),
    DayOff(date(2027, 4, 23), "Spring closure", "config"),
    DayOff(date(2027, 4, 28), "Spring closure", "config"),
    DayOff(date(2027, 4, 29), "Spring closure", "config"),
)
APR = lambda day: date(2027, 4, day)  # noqa: E731


def _trip(slug: str, start: date | None, end: date | None, **extra: object) -> trips.Trip:
    return trips.Trip(slug=slug, path=Path(slug), title=slug.title(), start=start, end=end, **extra)  # type: ignore[arg-type]


def _write_summary(folder: Path, frontmatter: str) -> trips.Trip:
    folder.mkdir(parents=True)
    (folder / "00-summary.md").write_text(f"---\n{frontmatter}---\n", encoding="utf-8")
    trip = trips.load_trip(folder)
    assert trip is not None
    return trip


# Reading vacation_days


def test_reads_vacation_days_from_the_summary() -> None:
    lisbon = trips.find_trip(FIXTURES / "trips", "2027-04-lisbon")
    assert lisbon is not None
    assert lisbon.vacation_days == (APR(26), APR(27))
    assert lisbon.warnings == ()


def test_vacation_days_are_sorted_and_checked(tmp_path: Path) -> None:
    trip = _write_summary(
        tmp_path / "2027-04-tokyo",
        "start: 2027-04-17\nend: 2027-04-30\n"
        'vacation_days: [2027-04-30, "2027-04-19", 2027-04-19, soon, 2027-05-03]\n',
    )
    assert trip.vacation_days == (APR(19), APR(30), date(2027, 5, 3))
    assert trip.warnings == (
        "vacation_days: 'soon' is not a date (use YYYY-MM-DD).",
        "vacation_days outside the trip dates: 2027-05-03.",
    )


@pytest.mark.parametrize(
    ("value", "days", "warned"),
    [
        ("2027-04-26", (APR(26),), False),  # A single date is fine.
        ("{a: 1}", (), True),
        ("[]", (), False),
    ],
)
def test_vacation_days_shapes(
    tmp_path: Path, value: str, days: tuple[date, ...], warned: bool
) -> None:
    trip = _write_summary(
        tmp_path / "trip", f"start: 2027-04-22\nend: 2027-04-29\nvacation_days: {value}\n"
    )
    assert trip.vacation_days == days
    assert bool(trip.warnings) is warned


# Calendar view


def test_trip_blocks_keep_dated_trips_of_the_year() -> None:
    blocks = calendar_view.trip_blocks(
        [
            _trip("later", APR(17), APR(30), vacation_days=(APR(19), APR(24))),
            _trip("cancelled", APR(1), APR(3), status="cancelled"),
            _trip("idea", None, None),
            _trip("last-year", date(2026, 3, 14), date(2026, 3, 18)),
            _trip("new-year", date(2026, 12, 30), date(2027, 1, 2)),
            _trip("one-day", APR(10), None),
        ],
        2027,
        SPRING_CLOSURE,
        WEEKEND,
    )
    assert [block.slug for block in blocks] == ["new-year", "one-day", "later"]
    later = blocks[-1]
    assert later.days == 14
    assert later.vacation_days == 2
    assert later.already_off == (APR(24),)  # A Saturday.
    # Work days with no holiday that the note doesn't list.
    assert later.uncovered == (APR(20), APR(21), APR(26), APR(27), APR(30))
    assert blocks[0].uncovered == (date(2027, 1, 1),)  # Only days inside the year shown.
    assert blocks[1].end == APR(10)


def test_month_grids_mark_trips_and_requested_days() -> None:
    blocks = calendar_view.trip_blocks(
        [_trip("tokyo", APR(17), APR(30), vacation_days=(APR(26), APR(27)))],
        2027,
        SPRING_CLOSURE,
        WEEKEND,
    )
    months = calendar_view.month_grids(
        2027, SPRING_CLOSURE, [], weekend=WEEKEND, selected=None, today=APR(1), trips=blocks
    )
    cells = {cell.day: cell for week in months[3].weeks for cell in week if cell}
    assert cells[APR(16)].classes == ""
    assert cells[APR(17)].classes == "weekend trip"
    assert cells[APR(22)].classes == "off trip"
    assert cells[APR(26)].classes == "trip requested"
    assert "trip: Tokyo" in cells[APR(26)].label
    assert "vacation day planned for Tokyo" in cells[APR(26)].label
    assert calendar_view.planned_vacation(blocks, 2027) == 2
    assert calendar_view.planned_vacation(blocks, 2028) == 0


# The page


TODAY = date(2027, 3, 1)


def _client(tmp_path: Path, trips_dir: Path | None) -> TestClient:
    calendar = tmp_path / "calendar.toml"
    calendar.write_text(
        'vacation_days = 10\n[[sources]]\ntype = "holidays"\ncountry = "US"\n', encoding="utf-8"
    )
    settings = tmp_path / "app.toml"
    if trips_dir is not None:
        save_trips_dir(settings, trips_dir)
    app = create_app(
        calendar_config=calendar,
        app_config=settings,
        data_dir=tmp_path / "data",
        min_interval=0.0,
        today=lambda: TODAY,
    )
    return TestClient(app, base_url="http://127.0.0.1:8765")


def test_calendar_shows_trips(tmp_path: Path) -> None:
    html = _client(tmp_path, FIXTURES / "trips").get("/calendar?year=2027").text
    assert "Your trips in 2027" in html
    assert 'href="/trips/2027-04-lisbon"' in html
    assert 'href="/trips/2027-10-kyoto"' in html
    assert "2026-03-oaxaca" not in html
    assert 'class="day trip requested"' in html  # April 26 and 27.
    assert "Vacation: Apr 26-27" in html
    assert "Vacation planned in trips" in html
    assert "2 <small>of 10</small>" in html
    # Kyoto lists no vacation days, so its work days are pointed out (Oct 11 is Columbus Day).
    assert "Work days not marked as vacation: Oct 12-15" in html
    assert "Planned trip" in html  # Legend.


def test_calendar_without_trips_folder(tmp_path: Path) -> None:
    html = _client(tmp_path, None).get("/calendar?year=2027").text
    assert "Your trips in" not in html
    assert " trip" not in html.split('class="months"')[1].split("</div>")[0]


def test_calendar_survives_broken_settings(tmp_path: Path) -> None:
    client = _client(tmp_path, None)
    (tmp_path / "app.toml").write_text("trips_dir = [", encoding="utf-8")
    response = client.get("/calendar?year=2027")
    assert response.status_code == 200
    assert "Your trips in" not in response.text


def test_trip_page_shows_vacation_days(tmp_path: Path) -> None:
    html = _client(tmp_path, FIXTURES / "trips").get("/trips/2027-04-lisbon").text
    assert '<a href="/calendar?year=2027">2 vacation days</a>: Apr 26-27' in html
