"""Small display helpers used as Jinja filters."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from trip_calendar.models import MONTH_NAMES
from trip_offers.models import Fare
from trip_offers.money import ExchangeRates, convert

CURRENCY_SYMBOLS = {"USD": "$", "CAD": "C$", "EUR": "€", "GBP": "£", "MXN": "MX$"}


def money(amount: Decimal, currency: str | None = None) -> str:
    """``$1,234`` or ``€99.50``; unknown currencies keep their code: ``1,234 JPY``."""
    text = f"{amount:,.0f}" if amount == amount.to_integral_value() else f"{amount:,.2f}"
    if currency is None:
        return text
    symbol = CURRENCY_SYMBOLS.get(currency)
    return f"{symbol}{text}" if symbol else f"{text} {currency}"


def short_date(day: date) -> str:
    """``Nov 16``."""
    return f"{MONTH_NAMES[day.month - 1]} {day.day}"


def date_range(start: date, end: date | None) -> str:
    """``Apr 22 – 29, 2027``, ``Apr 30 – May 2, 2027`` or ``Dec 30, 2027 – Jan 2, 2028``."""
    if end is None or end == start:
        return f"{short_date(start)}, {start.year}"
    if start.year != end.year:
        return f"{short_date(start)}, {start.year} – {short_date(end)}, {end.year}"
    if start.month == end.month:
        return f"{short_date(start)} – {end.day}, {end.year}"
    return f"{short_date(start)} – {short_date(end)}, {end.year}"


def local_time(moment: datetime) -> str:
    """``Nov 16, 2026 14:05`` in the computer's time zone."""
    local = moment.astimezone()
    return f"{MONTH_NAMES[local.month - 1]} {local.day}, {local.year} {local:%H:%M}"


def time_ago(moment: datetime, now: datetime | None = None) -> str:
    """``just now``, ``5 min ago``, ``3 h ago``, ``2 days ago``, then the date."""
    seconds = ((now or datetime.now(UTC)) - moment).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    days = int(seconds // 86400)
    if days < 14:
        return "1 day ago" if days == 1 else f"{days} days ago"
    local = moment.astimezone()
    return f"{MONTH_NAMES[local.month - 1]} {local.day}, {local.year}"


def convert_fare(fare: Fare, exchange: ExchangeRates | None) -> Fare | None:
    """The fare in the user's currency, or None without settings or a rate."""
    return convert(fare, exchange) if exchange is not None else None
