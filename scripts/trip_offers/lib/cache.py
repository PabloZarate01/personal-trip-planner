"""On-disk response cache backed by SQLite.

The cache lives outside the repository by default (see ``default_cache_dir``) so
scraped pages are never committed by accident.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "trip-offers"
CACHE_DIR_ENV = "TRIP_OFFERS_CACHE_DIR"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    stored_at REAL NOT NULL
)
"""


def default_cache_dir() -> Path:
    """Return the cache directory, honoring ``TRIP_OFFERS_CACHE_DIR`` and ``XDG_CACHE_HOME``."""
    override = os.environ.get(CACHE_DIR_ENV)
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / APP_NAME


@dataclass(frozen=True, slots=True)
class CacheEntry:
    value: str
    stored_at: float  # Seconds since the epoch.


class DiskCache:
    """A small key-value cache with per-read time-to-live checks."""

    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._clock = clock
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    @classmethod
    def default(cls) -> DiskCache:
        return cls(default_cache_dir() / "http.sqlite")

    def get_entry(self, key: str, *, ttl: float) -> CacheEntry | None:
        """Return the cached entry if it is younger than ``ttl`` seconds."""
        row = self._conn.execute(
            "SELECT value, stored_at FROM entries WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        value, stored_at = row
        if self._clock() - stored_at > ttl:
            return None
        return CacheEntry(value, stored_at)

    def get(self, key: str, *, ttl: float) -> str | None:
        """Return the cached value if it is younger than ``ttl`` seconds."""
        entry = self.get_entry(key, ttl=ttl)
        return entry.value if entry is not None else None

    def set(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO entries (key, value, stored_at) VALUES (?, ?, ?)",
            (key, value, self._clock()),
        )
        self._conn.commit()

    def delete(self, key: str) -> None:
        self._conn.execute("DELETE FROM entries WHERE key = ?", (key,))
        self._conn.commit()

    def clear(self) -> int:
        """Remove every entry and return how many were removed."""
        removed = self._conn.execute("DELETE FROM entries").rowcount
        self._conn.commit()
        return removed

    def prune(self, *, max_age: float) -> int:
        """Remove entries older than ``max_age`` seconds and return how many were removed."""
        cutoff = self._clock() - max_age
        removed = self._conn.execute("DELETE FROM entries WHERE stored_at < ?", (cutoff,)).rowcount
        self._conn.commit()
        return removed

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> DiskCache:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
