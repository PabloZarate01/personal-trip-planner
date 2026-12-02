"""SQLite storage for fetched offers and their price history.

The database lives in the user's data folder (see ``paths.default_data_dir``), never in
the repository. Each fetch is recorded; each offer is stored once per source and URL; and
every time a fetch sees an offer, its fares are saved as a sighting, which is what the
price history is built from.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from trip_offers.filters import OfferFilter
from trip_offers.models import DateRange, Fare, Offer

FetchStatus = Literal["running", "ok", "refused", "error"]
Scope = Literal["latest", "all"]
Sort = Literal["price", "newest"]

SCHEMA_VERSION = 2
_V1 = """
CREATE TABLE IF NOT EXISTS fetches (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    pages INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'refused', 'error')),
    message TEXT,
    offer_count INTEGER
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    carrier TEXT,
    origin TEXT,
    destination TEXT,
    both_directions INTEGER NOT NULL DEFAULT 0,
    trip_type TEXT,
    published_on TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_fetch_id INTEGER REFERENCES fetches (id) ON DELETE SET NULL,
    UNIQUE (source, url)
);
CREATE TABLE IF NOT EXISTS sightings (
    offer_id INTEGER NOT NULL REFERENCES offers (id) ON DELETE CASCADE,
    fetch_id INTEGER NOT NULL REFERENCES fetches (id) ON DELETE CASCADE,
    seen_at TEXT NOT NULL,
    fares TEXT NOT NULL,
    lowest_amount TEXT,
    lowest_currency TEXT,
    PRIMARY KEY (offer_id, fetch_id)
);
CREATE INDEX IF NOT EXISTS sightings_by_offer ON sightings (offer_id, seen_at);
"""
# v2: travel dates and a page link per offer, and offers linked to trips.
_V2 = """
ALTER TABLE offers ADD COLUMN link TEXT;
ALTER TABLE offers ADD COLUMN depart_start TEXT;
ALTER TABLE offers ADD COLUMN depart_end TEXT;
ALTER TABLE offers ADD COLUMN return_start TEXT;
ALTER TABLE offers ADD COLUMN return_end TEXT;
CREATE TABLE trip_offer_links (
    trip_slug TEXT NOT NULL,
    offer_id INTEGER NOT NULL REFERENCES offers (id) ON DELETE CASCADE,
    linked_at TEXT NOT NULL,
    PRIMARY KEY (trip_slug, offer_id)
);
CREATE INDEX trip_offer_links_by_offer ON trip_offer_links (offer_id);
"""
# MIGRATIONS[n] upgrades a database from version n - 1 to n. Never edit a released step:
# add a new one and bump SCHEMA_VERSION.
MIGRATIONS: dict[int, str] = {1: _V1, 2: _V2}


class StoreError(Exception):
    """The database can't be opened or upgraded."""


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


@dataclass(frozen=True, slots=True)
class FetchRecord:
    id: int
    source: str
    pages: int
    started_at: datetime
    finished_at: datetime | None
    status: FetchStatus
    message: str | None
    offer_count: int | None

    @property
    def running(self) -> bool:
        return self.status == "running"


@dataclass(frozen=True, slots=True)
class SavedOffer:
    id: int
    offer: Offer
    first_seen: datetime
    last_seen: datetime
    previous_lowest: Fare | None  # The lowest fare at the sighting before the latest one.

    @property
    def lowest(self) -> Fare | None:
        return self.offer.lowest_fare

    @property
    def price_change(self) -> Literal["down", "up"] | None:
        lowest, previous = self.lowest, self.previous_lowest
        if lowest is None or previous is None or lowest.currency != previous.currency:
            return None
        if lowest.amount < previous.amount:
            return "down"
        if lowest.amount > previous.amount:
            return "up"
        return None


@dataclass(frozen=True, slots=True)
class OfferQuery:
    filter: OfferFilter = field(default_factory=OfferFilter)
    scope: Scope = "latest"
    sort: Sort = "price"


def _fares_to_json(fares: Iterable[Fare]) -> str:
    return json.dumps([fare.to_dict() for fare in fares])


def _fares_from_json(text: str) -> tuple[Fare, ...]:
    return tuple(
        Fare(Decimal(item["amount"]), item["currency"], item.get("label"))
        for item in json.loads(text)
    )


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._ready = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if not self._ready:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            if not self._ready:
                conn.execute("PRAGMA journal_mode = WAL")
                self._migrate(conn)
                self._ready = True
            with conn:  # One transaction per use.
                yield conn

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Bring the database to SCHEMA_VERSION, backing it up first if it holds data."""
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise StoreError(
                f"{self.path} was written by a newer version of the app "
                f"(schema {version}, this one knows {SCHEMA_VERSION}); update the app"
            )
        if version == SCHEMA_VERSION:
            return
        if version > 0:
            self.backup(suffix=f"v{version}")
        for step in range(version + 1, SCHEMA_VERSION + 1):
            # One transaction per step: a failed step leaves the previous version intact.
            conn.executescript(
                f"BEGIN;\n{MIGRATIONS[step]}\nPRAGMA user_version = {step};\nCOMMIT;"
            )

    def backup(self, *, suffix: str = "backup", now: datetime | None = None) -> Path:
        """Copy the database next to itself, consistently even while it is in use."""
        stamp = (now or _now()).strftime("%Y%m%d-%H%M%S")
        target = self.path.with_name(f"{self.path.name}.{suffix}-{stamp}.bak")
        with (
            closing(sqlite3.connect(self.path)) as source,
            closing(sqlite3.connect(target)) as copy,
        ):
            source.backup(copy)
        return target

    # Fetches

    def start_fetch(self, source: str, pages: int, *, now: datetime | None = None) -> FetchRecord:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO fetches (source, pages, started_at, status)"
                " VALUES (?, ?, ?, 'running') RETURNING *",
                (source, pages, _iso(now or _now())),
            ).fetchone()
        return _fetch_record(row)

    def finish_fetch(
        self,
        fetch_id: int,
        status: FetchStatus,
        *,
        message: str | None = None,
        offer_count: int | None = None,
        now: datetime | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE fetches SET status = ?, message = ?, offer_count = ?, finished_at = ?"
                " WHERE id = ?",
                (status, message, offer_count, _iso(now or _now()), fetch_id),
            )

    def fail_interrupted(self, *, now: datetime | None = None) -> int:
        """Mark fetches left running by a previous run of the app as failed."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE fetches SET status = 'error', message = ?, finished_at = ?"
                " WHERE status = 'running'",
                ("Interrupted: the app stopped before the fetch finished.", _iso(now or _now())),
            )
            return cursor.rowcount

    def get_fetch(self, fetch_id: int) -> FetchRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM fetches WHERE id = ?", (fetch_id,)).fetchone()
        return _fetch_record(row) if row else None

    def running_fetch(self) -> FetchRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM fetches WHERE status = 'running' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return _fetch_record(row) if row else None

    def recent_fetches(self, limit: int = 10) -> list[FetchRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM fetches ORDER BY id DESC LIMIT ?", (limit,))
            return [_fetch_record(row) for row in rows]

    # Offers

    def save_offers(
        self, fetch_id: int, offers: Iterable[Offer], *, now: datetime | None = None
    ) -> int:
        """Store the offers a fetch found and record a sighting of each. Returns the count."""
        seen_at = _iso(now or _now())
        count = 0
        with self._connect() as conn:
            for offer in offers:
                row = conn.execute(
                    """
                    INSERT INTO offers (
                        source, url, title, carrier, origin, destination, both_directions,
                        trip_type, published_on, tags, first_seen, last_seen, last_fetch_id,
                        link, depart_start, depart_end, return_start, return_end
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (source, url) DO UPDATE SET
                        title = excluded.title,
                        carrier = excluded.carrier,
                        origin = excluded.origin,
                        destination = excluded.destination,
                        both_directions = excluded.both_directions,
                        trip_type = excluded.trip_type,
                        published_on = excluded.published_on,
                        tags = excluded.tags,
                        last_seen = excluded.last_seen,
                        last_fetch_id = excluded.last_fetch_id,
                        link = excluded.link,
                        depart_start = excluded.depart_start,
                        depart_end = excluded.depart_end,
                        return_start = excluded.return_start,
                        return_end = excluded.return_end
                    RETURNING id
                    """,
                    (
                        offer.source,
                        offer.url,
                        offer.title,
                        offer.carrier,
                        offer.origin,
                        offer.destination,
                        int(offer.both_directions),
                        offer.trip_type,
                        offer.published_on.isoformat() if offer.published_on else None,
                        json.dumps(list(offer.tags)),
                        seen_at,
                        seen_at,
                        fetch_id,
                        offer.link,
                        *_window_columns(offer.depart_window),
                        *_window_columns(offer.return_window),
                    ),
                ).fetchone()
                lowest = offer.lowest_fare
                conn.execute(
                    "INSERT OR REPLACE INTO sightings"
                    " (offer_id, fetch_id, seen_at, fares, lowest_amount, lowest_currency)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        row["id"],
                        fetch_id,
                        seen_at,
                        _fares_to_json(offer.fares),
                        str(lowest.amount) if lowest else None,
                        lowest.currency if lowest else None,
                    ),
                )
                count += 1
        return count

    def query_offers(self, query: OfferQuery | None = None) -> list[SavedOffer]:
        """Offers that match the query (offers lacking travel dates are left out)."""
        return self.query_offers_split(query)[0]

    def query_offers_split(
        self, query: OfferQuery | None = None
    ) -> tuple[list[SavedOffer], list[SavedOffer]]:
        """Offers that match, and offers that would match if they had travel dates."""
        query = query or OfferQuery()
        with self._connect() as conn:
            if query.scope == "latest":
                rows = conn.execute(
                    """
                    SELECT * FROM offers WHERE last_fetch_id IN (
                        SELECT MAX(id) FROM fetches WHERE status = 'ok' GROUP BY source
                    )
                    """
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM offers").fetchall()
            saved = _saved_offers(conn, rows)
        matched: list[SavedOffer] = []
        unconfirmed: list[SavedOffer] = []
        for item in saved:
            verdict = query.filter.judge(item.offer)
            if verdict == "match":
                matched.append(item)
            elif verdict == "unconfirmed":
                unconfirmed.append(item)
        return _sorted(matched, query.sort), _sorted(unconfirmed, query.sort)

    def get_offer(self, offer_id: int) -> SavedOffer | None:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchall()
            saved = _saved_offers(conn, rows)
        return saved[0] if saved else None

    # Offers linked to trips

    def link_offer(self, trip_slug: str, offer_id: int, *, now: datetime | None = None) -> bool:
        """Link an offer to a trip. Returns False if the offer doesn't exist."""
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM offers WHERE id = ?", (offer_id,)).fetchone() is None:
                return False
            conn.execute(
                "INSERT OR IGNORE INTO trip_offer_links (trip_slug, offer_id, linked_at)"
                " VALUES (?, ?, ?)",
                (trip_slug, offer_id, _iso(now or _now())),
            )
        return True

    def unlink_offer(self, trip_slug: str, offer_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM trip_offer_links WHERE trip_slug = ? AND offer_id = ?",
                (trip_slug, offer_id),
            )

    def trips_by_offer(self, offer_ids: Iterable[int]) -> dict[int, list[str]]:
        """The trips each offer is linked to."""
        ids = list(offer_ids)
        if not ids:
            return {}
        placeholders = ",".join("?" * len(ids))
        with self._connect() as conn:
            query = (
                "SELECT offer_id, trip_slug FROM trip_offer_links"  # noqa: S608 - "?" only.
                f" WHERE offer_id IN ({placeholders}) ORDER BY trip_slug"
            )
            rows = conn.execute(query, ids).fetchall()
        linked: dict[int, list[str]] = {}
        for row in rows:
            linked.setdefault(row["offer_id"], []).append(row["trip_slug"])
        return linked

    def offers_for_trip(self, trip_slug: str) -> list[SavedOffer]:
        """Every saved offer linked to a trip, cheapest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT offers.* FROM offers JOIN trip_offer_links ON offers.id = offer_id"
                " WHERE trip_slug = ?",
                (trip_slug,),
            ).fetchall()
            saved = _saved_offers(conn, rows)
        return _sorted(saved, "price")

    def counts(self) -> tuple[int, int]:
        """Saved offers and recorded fetches."""
        with self._connect() as conn:
            offers = conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0]
            fetches = conn.execute("SELECT COUNT(*) FROM fetches").fetchone()[0]
        return offers, fetches

    def clear(self) -> None:
        """Delete every saved offer, sighting and finished fetch."""
        with self._connect() as conn:
            conn.execute("DELETE FROM trip_offer_links")
            conn.execute("DELETE FROM sightings")
            conn.execute("DELETE FROM offers")
            conn.execute("DELETE FROM fetches WHERE status != 'running'")


def _recent_sightings(
    conn: sqlite3.Connection, offer_ids: list[int]
) -> dict[int, list[sqlite3.Row]]:
    """The two latest sightings of each offer, newest first."""
    if not offer_ids:
        return {}
    placeholders = ",".join("?" * len(offer_ids))
    rows = conn.execute(
        f"""
        SELECT * FROM (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY offer_id ORDER BY seen_at DESC, fetch_id DESC
            ) AS position
            FROM sightings WHERE offer_id IN ({placeholders})
        ) WHERE position <= 2 ORDER BY offer_id, position
        """,  # noqa: S608 - only "?" placeholders are interpolated.
        offer_ids,
    )
    history: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        history.setdefault(row["offer_id"], []).append(row)
    return history


def _saved_offers(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[SavedOffer]:
    history = _recent_sightings(conn, [row["id"] for row in rows])
    saved = []
    for row in rows:
        sightings = history.get(row["id"], [])
        if not sightings:
            continue
        previous = None
        if len(sightings) > 1 and sightings[1]["lowest_amount"] is not None:
            previous = Fare(Decimal(sightings[1]["lowest_amount"]), sightings[1]["lowest_currency"])
        saved.append(
            SavedOffer(
                id=row["id"],
                offer=_offer(row, fares=_fares_from_json(sightings[0]["fares"])),
                first_seen=_moment(row["first_seen"]),
                last_seen=_moment(row["last_seen"]),
                previous_lowest=previous,
            )
        )
    return saved


def _window_columns(window: DateRange | None) -> tuple[str | None, str | None]:
    if window is None:
        return None, None
    return window.start.isoformat(), window.end.isoformat()


def _window(start: str | None, end: str | None) -> DateRange | None:
    if not start or not end:
        return None
    return DateRange(date.fromisoformat(start), date.fromisoformat(end))


def _offer(row: sqlite3.Row, *, fares: tuple[Fare, ...]) -> Offer:
    return Offer(
        source=row["source"],
        title=row["title"],
        url=row["url"],
        fetched_at=_moment(row["last_seen"]),
        carrier=row["carrier"],
        origin=row["origin"],
        destination=row["destination"],
        both_directions=bool(row["both_directions"]),
        trip_type=row["trip_type"],
        fares=fares,
        published_on=date.fromisoformat(row["published_on"]) if row["published_on"] else None,
        tags=tuple(json.loads(row["tags"])),
        depart_window=_window(row["depart_start"], row["depart_end"]),
        return_window=_window(row["return_start"], row["return_end"]),
        link=row["link"],
    )


def _fetch_record(row: sqlite3.Row) -> FetchRecord:
    return FetchRecord(
        id=row["id"],
        source=row["source"],
        pages=row["pages"],
        started_at=_moment(row["started_at"]),
        finished_at=_moment(row["finished_at"]) if row["finished_at"] else None,
        status=row["status"],
        message=row["message"],
        offer_count=row["offer_count"],
    )


def _sorted(offers: list[SavedOffer], sort: Sort) -> list[SavedOffer]:
    if sort == "newest":
        return sorted(
            offers,
            key=lambda saved: (saved.offer.published_on or date.min, saved.first_seen),
            reverse=True,
        )

    def by_price(saved: SavedOffer) -> tuple[bool, Decimal, str]:
        lowest = saved.lowest
        return (lowest is None, lowest.amount if lowest else Decimal(0), saved.offer.title)

    return sorted(offers, key=by_price)
