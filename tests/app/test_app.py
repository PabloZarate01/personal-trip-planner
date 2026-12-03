from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FIXTURES
from trip_app.app import create_app
from trip_calendar.sources import public_holidays

BASE_URL = "http://127.0.0.1:8765"
TODAY = date(2027, 4, 1)
HOLIDAYS_CONFIG = """
[[sources]]
type = "holidays"
country = "US"

[[days_off]]
date = 2027-04-22
end = 2027-04-23
name = "Spring closure"

[[days_off]]
date = 2027-04-28
end = 2027-04-29
name = "Spring closure"
"""


def _client(config: Path) -> TestClient:
    app = create_app(calendar_config=config, min_interval=0.0, today=lambda: TODAY)
    return TestClient(app, base_url=BASE_URL)


@pytest.fixture
def ics_config(tmp_path: Path) -> Path:
    path = tmp_path / "calendar.toml"
    ics = FIXTURES / "calendar" / "company.ics"
    path.write_text(
        f'vacation_days = 3\n[[sources]]\ntype = "ics"\npath = "{ics}"\n', encoding="utf-8"
    )
    return path


@pytest.fixture
def holidays_config(tmp_path: Path) -> Path:
    path = tmp_path / "calendar.toml"
    path.write_text(HOLIDAYS_CONFIG, encoding="utf-8")
    return path


def test_home_redirects_to_calendar(ics_config: Path) -> None:
    response = _client(ics_config).get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/calendar"


def test_calendar_shows_days_off_and_windows(holidays_config: Path) -> None:
    response = _client(holidays_config).get("/calendar?year=2027&max_vacation=4")
    assert response.status_code == 200
    html = response.text
    assert "Thu, Apr 22 – Sun, Apr 25" in html
    assert "Spring closure" in html
    assert "Memorial Day" in html
    assert public_holidays.CREDIT in html
    assert "Confirm days off with your employer" in html
    # Every month of the year is drawn.
    assert html.count('<section class="month"') == 12


def test_selected_window_shows_vacation_and_prompt(holidays_config: Path) -> None:
    response = _client(holidays_config).get(
        "/calendar?year=2027&max_vacation=4&w=2027-04-22..2027-04-29"
    )
    html = response.text
    assert 'aria-current="true"' in html
    assert "Apr 26-27" in html
    assert "vacation day to request" in html
    assert "Dates: 2027-04-22 to 2027-04-29 (8 days)" in html


def test_unknown_window_is_ignored(ics_config: Path) -> None:
    response = _client(ics_config).get("/calendar?year=2027&w=2027-01-01..2027-01-02")
    assert response.status_code == 200
    assert 'class="card detail"' not in response.text


def test_config_vacation_days_caps_the_default(ics_config: Path) -> None:
    html = _client(ics_config).get("/calendar?year=2027").text
    assert '<option value="3" selected>3</option>' in html
    assert "Vacation days left" in html


def test_missing_config_offers_setup(tmp_path: Path) -> None:
    path = tmp_path / "config" / "calendar.toml"
    client = _client(path)
    assert "Create a starting config" in client.get("/calendar").text

    response = client.post("/calendar/init", headers={"origin": BASE_URL}, follow_redirects=False)
    assert response.status_code == 303
    assert path.exists()
    assert 'weekend = ["sat", "sun"]' in path.read_text(encoding="utf-8")


def test_init_never_overwrites(ics_config: Path) -> None:
    before = ics_config.read_text(encoding="utf-8")
    _client(ics_config).post("/calendar/init", follow_redirects=False)
    assert ics_config.read_text(encoding="utf-8") == before


def test_invalid_config_shows_error(tmp_path: Path) -> None:
    path = tmp_path / "calendar.toml"
    path.write_text('weekend = ["someday"]\n', encoding="utf-8")
    response = _client(path).get("/calendar")
    assert response.status_code == 500
    assert "Your calendar config has a problem" in response.text


def test_bad_query_renders_html(ics_config: Path) -> None:
    response = _client(ics_config).get("/calendar?year=soon")
    assert response.status_code == 400
    assert "text/html" in response.headers["content-type"]
    assert "year" in response.text


def test_static_files_are_served(ics_config: Path) -> None:
    client = _client(ics_config)
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/vendor/htmx-2.0.11.min.js").status_code == 200


def test_pages_have_a_favicon(ics_config: Path) -> None:
    client = _client(ics_config)
    page = client.get("/calendar").text
    assert '<link rel="icon" href="/static/favicon.svg"' in page
    assert '<link rel="apple-touch-icon" href="/static/apple-touch-icon.png"' in page
    assert client.get("/static/favicon.svg").headers["content-type"].startswith("image/svg+xml")
    icon = client.get("/favicon.ico")
    assert icon.status_code == 200
    assert icon.headers["content-type"] == "image/png"
