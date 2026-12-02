from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from trip_app import formatting

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        (Decimal(655), "USD", "$655"),
        (Decimal("1234.5"), "EUR", "€1,234.50"),
        (Decimal(98000), "JPY", "98,000 JPY"),
        (Decimal(1500), None, "1,500"),
    ],
)
def test_money(amount: Decimal, currency: str | None, expected: str) -> None:
    assert formatting.money(amount, currency) == expected


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (timedelta(seconds=20), "just now"),
        (timedelta(minutes=5), "5 min ago"),
        (timedelta(hours=3), "3 h ago"),
        (timedelta(days=1), "1 day ago"),
        (timedelta(days=4), "4 days ago"),
    ],
)
def test_time_ago(delta: timedelta, expected: str) -> None:
    assert formatting.time_ago(NOW - delta, NOW) == expected


def test_time_ago_falls_back_to_a_date() -> None:
    assert formatting.time_ago(NOW - timedelta(days=40), NOW).endswith(", 2026")


def test_short_date() -> None:
    assert formatting.short_date(date(2027, 4, 22)) == "Apr 22"
