from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests away from the real cache, config, app data and contact setting."""
    monkeypatch.setenv("TRIP_OFFERS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TRIP_CALENDAR_CONFIG", str(tmp_path / "config" / "calendar.toml"))
    monkeypatch.setenv("TRIP_PLANNER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TRIP_PLANNER_CONFIG", str(tmp_path / "config" / "app.toml"))
    monkeypatch.delenv("TRIP_PLANNER_TRIPS_DIR", raising=False)
    monkeypatch.setenv("TRIP_OFFERS_MANUAL_FILE", str(tmp_path / "config" / "offers.toml"))
    monkeypatch.delenv("TRIP_OFFERS_CONTACT", raising=False)


class FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def fake_sleep() -> FakeSleep:
    return FakeSleep()


def read_fixture(*parts: str) -> str:
    return FIXTURES.joinpath(*parts).read_text(encoding="utf-8")
