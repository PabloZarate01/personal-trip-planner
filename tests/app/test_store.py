from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from trip_app.store import OfferQuery, Store
from trip_offers.filters import OfferFilter
from trip_offers.models import Fare, Offer

T0 = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def _offer(slug: str, amount: int | None, *, to: str = "Tokyo", published: int = 10) -> Offer:
    fares = (Fare(Decimal(amount), "USD", "Basic Economy"),) if amount is not None else ()
    return Offer(
        source="theflightdeal",
        title=f"Deal {slug}",
        url=f"https://www.theflightdeal.com/{slug}/",
        fetched_at=T0,
        carrier="Example Air",
        origin="New York",
        destination=to,
        trip_type="roundtrip",
        fares=fares,
        published_on=date(2026, 11, published),
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data" / "app.db")


def _fetch(store: Store, offers: list[Offer], at: datetime, status: str = "ok") -> int:
    record = store.start_fetch("theflightdeal", 1, now=at)
    if status == "ok":
        count = store.save_offers(record.id, offers, now=at)
        store.finish_fetch(record.id, "ok", offer_count=count, now=at)
    else:
        store.finish_fetch(record.id, status, message="boom", now=at)  # type: ignore[arg-type]
    return record.id


def test_saves_offers_and_sorts_by_price(store: Store) -> None:
    _fetch(store, [_offer("a", 500), _offer("b", 300), _offer("c", None)], T0)
    saved = store.query_offers()
    assert [item.offer.title for item in saved] == ["Deal b", "Deal a", "Deal c"]
    assert saved[0].lowest == Fare(Decimal(300), "USD", "Basic Economy")
    assert saved[0].first_seen == T0
    assert saved[0].previous_lowest is None
    assert saved[0].price_change is None
    assert store.counts() == (3, 1)


def test_tracks_price_changes_between_fetches(store: Store) -> None:
    _fetch(store, [_offer("a", 500), _offer("b", 300)], T0)
    later = T0 + timedelta(hours=5)
    _fetch(store, [_offer("a", 450)], later)

    latest = store.query_offers()
    assert [item.offer.title for item in latest] == ["Deal a"]
    assert latest[0].previous_lowest == Fare(Decimal(500), "USD")
    assert latest[0].price_change == "down"
    assert latest[0].first_seen == T0
    assert latest[0].last_seen == later

    everything = store.query_offers(OfferQuery(scope="all"))
    assert [item.offer.title for item in everything] == ["Deal b", "Deal a"]


def test_failed_fetch_keeps_previous_results_as_latest(store: Store) -> None:
    _fetch(store, [_offer("a", 500)], T0)
    _fetch(store, [], T0 + timedelta(hours=1), status="error")
    assert [item.offer.title for item in store.query_offers()] == ["Deal a"]


def test_filters_and_newest_sort(store: Store) -> None:
    _fetch(
        store,
        [
            _offer("a", 500, to="Tokyo", published=1),
            _offer("b", 300, to="Lisbon", published=12),
            _offer("c", 900, to="Osaka, Japan", published=5),
        ],
        T0,
    )
    japan = store.query_offers(OfferQuery(filter=OfferFilter(destination="japan")))
    assert [item.offer.title for item in japan] == ["Deal a", "Deal c"]  # Tokyo is in Japan.
    lisbon = store.query_offers(OfferQuery(filter=OfferFilter(destination="Lisboa")))
    assert [item.offer.title for item in lisbon] == ["Deal b"]
    cheap = store.query_offers(OfferQuery(filter=OfferFilter(max_price=Decimal(600))))
    assert [item.offer.title for item in cheap] == ["Deal b", "Deal a"]
    newest = store.query_offers(OfferQuery(sort="newest"))
    assert [item.offer.title for item in newest] == ["Deal b", "Deal c", "Deal a"]


def test_running_and_interrupted_fetches(store: Store) -> None:
    record = store.start_fetch("theflightdeal", 2, now=T0)
    assert record.running
    assert store.running_fetch() == record
    assert store.fail_interrupted(now=T0) == 1
    failed = store.get_fetch(record.id)
    assert failed is not None
    assert failed.status == "error"
    assert failed.message is not None
    assert "Interrupted" in failed.message
    assert store.running_fetch() is None


def test_clear_removes_everything_but_running(store: Store) -> None:
    _fetch(store, [_offer("a", 500)], T0)
    running = store.start_fetch("theflightdeal", 1, now=T0)
    store.clear()
    assert store.query_offers(OfferQuery(scope="all")) == []
    assert store.recent_fetches() == [running]


def test_database_lives_where_asked(tmp_path: Path) -> None:
    store = Store(tmp_path / "nested" / "dir" / "app.db")
    assert store.recent_fetches() == []
    assert (tmp_path / "nested" / "dir" / "app.db").exists()
