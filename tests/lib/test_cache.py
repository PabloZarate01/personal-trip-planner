from __future__ import annotations

from pathlib import Path

import pytest

from trip_offers.lib.cache import DiskCache, default_cache_dir


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def cache(tmp_path: Path, clock: Clock) -> DiskCache:
    with DiskCache(tmp_path / "c.sqlite", clock=clock) as cache:
        yield cache


def test_returns_value_within_ttl(cache: DiskCache, clock: Clock) -> None:
    cache.set("k", "v")
    clock.now += 59
    assert cache.get("k", ttl=60) == "v"


def test_expires_after_ttl(cache: DiskCache, clock: Clock) -> None:
    cache.set("k", "v")
    clock.now += 61
    assert cache.get("k", ttl=60) is None


def test_missing_key(cache: DiskCache) -> None:
    assert cache.get("nope", ttl=60) is None


def test_overwrite_refreshes_timestamp(cache: DiskCache, clock: Clock) -> None:
    cache.set("k", "old")
    clock.now += 50
    cache.set("k", "new")
    clock.now += 50
    assert cache.get("k", ttl=60) == "new"


def test_persists_across_instances(tmp_path: Path, clock: Clock) -> None:
    path = tmp_path / "c.sqlite"
    with DiskCache(path, clock=clock) as first:
        first.set("k", "v")
    with DiskCache(path, clock=clock) as second:
        assert second.get("k", ttl=60) == "v"


def test_clear_and_prune(cache: DiskCache, clock: Clock) -> None:
    cache.set("old", "1")
    clock.now += 100
    cache.set("new", "2")
    assert cache.prune(max_age=50) == 1
    assert cache.get("new", ttl=1_000) == "2"
    assert cache.clear() == 1


def test_default_cache_dir_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIP_OFFERS_CACHE_DIR", str(tmp_path / "x"))
    assert default_cache_dir() == tmp_path / "x"


def test_default_cache_dir_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRIP_OFFERS_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert default_cache_dir() == tmp_path / "trip-offers"
