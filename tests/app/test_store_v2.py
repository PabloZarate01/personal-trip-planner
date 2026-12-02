"""Schema v2: migration with backup, travel dates, links and trip links."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trip_app.store import _V1, OfferQuery, Store, StoreError
from trip_offers.filters import OfferFilter
from trip_offers.models import DateRange, Fare, Offer

T0 = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
APRIL = DateRange(date(2027, 4, 22), date(2027, 4, 28))


def _offer(slug: str, *, dated: bool) -> Offer:
    return Offer(
        source="manual",
        title=slug,
        url=f"manual:{slug}",
        fetched_at=T0,
        origin="GDL",
        destination="NRT",
        fares=(Fare(Decimal(24500), "MXN"),),
        depart_window=APRIL if dated else None,
        return_window=APRIL if dated else None,
        link="https://www.example.com/fare" if dated else None,
    )


def _v1_database(path: Path) -> None:
    """A database as version 1 of the app left it, with one offer."""
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(_V1)
        conn.execute(
            "INSERT INTO fetches (id, source, pages, started_at, status, offer_count)"
            " VALUES (1, 'theflightdeal', 1, '2026-11-16T12:00:00+00:00', 'ok', 1)"
        )
        conn.execute(
            "INSERT INTO offers (id, source, url, title, first_seen, last_seen, last_fetch_id)"
            " VALUES (1, 'theflightdeal', 'https://x.example/a', 'Old deal',"
            " '2026-11-16T12:00:00+00:00', '2026-11-16T12:00:00+00:00', 1)"
        )
        conn.execute(
            "INSERT INTO sightings VALUES (1, 1, '2026-11-16T12:00:00+00:00',"
            ' \'[{"amount": "330", "currency": "USD", "label": null}]\', \'330\', \'USD\')'
        )
        conn.execute("PRAGMA user_version = 1")
        conn.commit()


def test_new_database_starts_at_v2_without_backup(tmp_path: Path) -> None:
    store = Store(tmp_path / "app.db")
    assert store.counts() == (0, 0)
    with closing(sqlite3.connect(tmp_path / "app.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    assert list(tmp_path.glob("*.bak")) == []


def test_v1_database_is_backed_up_then_migrated(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    _v1_database(path)
    store = Store(path)

    [saved] = store.query_offers()
    assert saved.offer.title == "Old deal"
    assert saved.offer.depart_window is None
    assert saved.offer.link is None

    [backup] = tmp_path.glob("app.db.v1-*.bak")
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("SELECT title FROM offers").fetchone()[0] == "Old deal"
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2

    Store(path).counts()  # Opening again doesn't migrate or back up twice.
    assert len(list(tmp_path.glob("*.bak"))) == 1


def test_newer_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(StoreError, match="newer version"):
        Store(path).counts()


def test_travel_dates_and_links_round_trip(tmp_path: Path) -> None:
    store = Store(tmp_path / "app.db")
    fetch = store.start_fetch("manual", 1, now=T0)
    store.save_offers(fetch.id, [_offer("dated", dated=True), _offer("undated", dated=False)])
    store.finish_fetch(fetch.id, "ok", offer_count=2)

    query = OfferQuery(filter=OfferFilter(destination="Tokio", depart_between=APRIL))
    matched, unconfirmed = store.query_offers_split(query)
    assert [item.offer.title for item in matched] == ["dated"]
    assert [item.offer.title for item in unconfirmed] == ["undated"]
    assert matched[0].offer.depart_window == APRIL
    assert matched[0].offer.view_url == "https://www.example.com/fare"
    assert store.query_offers(query) == matched


def test_link_offers_to_trips(tmp_path: Path) -> None:
    store = Store(tmp_path / "app.db")
    fetch = store.start_fetch("manual", 1, now=T0)
    store.save_offers(fetch.id, [_offer("a", dated=True), _offer("b", dated=True)])
    store.finish_fetch(fetch.id, "ok", offer_count=2)
    first, second = sorted(item.id for item in store.query_offers())

    assert store.link_offer("2027-04-tokyo", first)
    assert store.link_offer("2027-04-tokyo", first)  # Linking twice is harmless.
    assert store.link_offer("2027-10-kyoto", first)
    assert store.link_offer("2027-04-tokyo", second)
    assert not store.link_offer("2027-04-tokyo", 999)

    assert store.trips_by_offer([first, second]) == {
        first: ["2027-04-tokyo", "2027-10-kyoto"],
        second: ["2027-04-tokyo"],
    }
    assert {item.id for item in store.offers_for_trip("2027-04-tokyo")} == {first, second}

    store.unlink_offer("2027-04-tokyo", first)
    assert [item.id for item in store.offers_for_trip("2027-04-tokyo")] == [second]
    saved = store.get_offer(second)
    assert saved is not None
    assert saved.id == second
    assert store.get_offer(999) is None

    store.clear()
    assert store.trips_by_offer([first, second]) == {}


def test_backup_names_include_the_time(tmp_path: Path) -> None:
    store = Store(tmp_path / "app.db")
    store.counts()
    target = store.backup(now=T0)
    assert target.name == "app.db.backup-20261116-120000.bak"
    assert target.exists()
