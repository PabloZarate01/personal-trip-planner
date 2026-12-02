from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FIXTURES
from trip_app.app import create_app
from trip_app.settings import save_trips_dir

APP_URL = "http://127.0.0.1:8765"
FORM = {"content-type": "application/x-www-form-urlencoded", "origin": APP_URL}
TODAY = date(2027, 3, 1)


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    return tmp_path / "config" / "app.toml"


def _client(settings: Path) -> TestClient:
    app = create_app(app_config=settings, today=lambda: TODAY, submit=lambda job: None)
    return TestClient(app, base_url=APP_URL)


@pytest.fixture
def client(settings: Path) -> TestClient:
    save_trips_dir(settings, FIXTURES / "trips")
    return _client(settings)


def test_asks_for_the_folder_first(settings: Path) -> None:
    html = _client(settings).get("/trips").text
    assert "Where are your trips?" in html
    assert str(settings) in html


def test_saves_the_folder(settings: Path, tmp_path: Path) -> None:
    folder = tmp_path / "vault" / "trips"
    folder.mkdir(parents=True)
    client = _client(settings)
    response = client.post(
        "/trips/settings", content=f"trips_dir={folder}", headers=FORM, follow_redirects=False
    )
    assert response.status_code == 303
    assert tomllib.loads(settings.read_text(encoding="utf-8")) == {"trips_dir": str(folder)}
    assert "No trips yet" in client.get("/trips").text


@pytest.mark.parametrize(
    ("value", "message"),
    [("", "full path"), ("relative/trips", "full path"), ("/does/not/exist", "no folder")],
)
def test_rejects_bad_folders(settings: Path, value: str, message: str) -> None:
    response = _client(settings).post("/trips/settings", content=f"trips_dir={value}", headers=FORM)
    assert response.status_code == 400
    assert message in response.text
    assert not settings.exists()


def test_env_var_overrides_settings(settings: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIP_PLANNER_TRIPS_DIR", str(FIXTURES / "trips"))
    assert "Lisbon in spring" in _client(settings).get("/trips").text


def test_missing_folder_is_explained(settings: Path, tmp_path: Path) -> None:
    save_trips_dir(settings, tmp_path / "gone")
    assert "doesn&#39;t exist" in _client(settings).get("/trips").text


def test_trips_list(client: TestClient) -> None:
    html = client.get("/trips").text
    for heading in ("Upcoming", "Ideas without dates", "Past trips", "Reservations to act on"):
        assert heading in html
    assert "Lisbon in spring" in html
    assert "Apr 22 – 29, 2027" in html
    assert "€2,400 budget" in html
    assert "In 52 days" in html
    assert "Ryokan in Arashiyama" in html
    assert "9 days late" in html
    assert "⚠ Check notes" in html
    assert ".trash" not in html


def test_trip_page_renders_summary(client: TestClient) -> None:
    html = client.get("/trips/2027-04-lisbon/00-summary").text
    assert "<h1>Lisbon in spring</h1>" in html
    assert 'aria-current="page">Summary</a>' in html
    assert "&lt;script&gt;" in html
    assert "<script>alert" not in html
    assert 'href="obsidian://open?path=' in html


def test_trip_note_tabs(client: TestClient) -> None:
    html = client.get("/trips/2027-04-lisbon/logistics").text
    assert 'aria-current="page">Logistics</a>' in html
    assert 'type="checkbox"' in html


def test_missing_trip_and_note(client: TestClient) -> None:
    assert client.get("/trips/nope").status_code == 404
    assert client.get("/trips/.trash").status_code == 404
    response = client.get("/trips/2027-04-lisbon/nope")
    assert response.status_code == 404
    assert "has no note named" in response.text


def test_settings_page_shows_current_folder(client: TestClient) -> None:
    html = client.get("/trips/settings").text
    assert "Change your trips folder" in html
    assert str(FIXTURES / "trips") in html
