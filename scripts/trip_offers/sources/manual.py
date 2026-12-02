"""Offers you checked yourself, read from a local TOML file.

For routes no automated source covers (see docs/sources.md), you, or Claude with the
skill, look up fares by hand on an airline's site or a search engine, then record them
here. They go through the same filters, currency conversion and history as fetched offers.

The file is personal, so it lives outside the repository: ``$TRIP_OFFERS_MANUAL_FILE``,
else ``$XDG_CONFIG_HOME/trip-planner/offers.toml``, else ``~/.config/trip-planner/offers.toml``.
``trip-offers manual init`` writes a commented starting point. No network is used.
"""

from __future__ import annotations

import os
import re
import tomllib
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from importlib.resources import files
from pathlib import Path
from typing import Any, ClassVar

from trip_offers.lib.http import FetchError, PoliteClient
from trip_offers.models import DateRange, Fare, Offer, TripType
from trip_offers.places import normalize_text
from trip_offers.sources.base import FetchOptions

NAME = "manual"
FILE_ENV = "TRIP_OFFERS_MANUAL_FILE"
EXAMPLE_NAME = "offers.example.toml"

_KEYS = frozenset(
    {
        "id",
        "title",
        "origin",
        "destination",
        "carrier",
        "trip_type",
        "price",
        "currency",
        "label",
        "fares",
        "depart",
        "return",
        "link",
        "checked",
        "notes",
    }
)
_TRIP_TYPES: dict[str, TripType] = {"roundtrip": "roundtrip", "one-way": "one-way"}
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


class ManualOffersError(FetchError):
    """The manual offers file is missing or has an invalid entry."""


def default_path() -> Path:
    override = os.environ.get(FILE_ENV)
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "trip-planner" / "offers.toml"


def example_file() -> str:
    return files("trip_offers.sources").joinpath(EXAMPLE_NAME).read_text(encoding="utf-8")


def _fail(index: int, message: str) -> ManualOffersError:
    return ManualOffersError(f"offer #{index}: {message}")


def _amount(value: Any, index: int, what: str) -> Decimal:
    if isinstance(value, bool):
        raise _fail(index, f"{what} must be a number")
    try:
        amount = Decimal(str(value).replace(",", ""))
    except InvalidOperation:
        raise _fail(index, f"{what} must be a number") from None
    if not amount.is_finite() or amount < 0:
        raise _fail(index, f"{what} must be zero or more")
    return amount


def _currency(value: Any, index: int) -> str:
    if not isinstance(value, str) or not _CURRENCY_RE.match(value.strip().upper()):
        raise _fail(index, "currency must be a three-letter code such as MXN or USD")
    return value.strip().upper()


def _window(value: Any, index: int, what: str) -> DateRange | None:
    """A date, or a two-date list for a range of possible days."""
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return DateRange(value, value)
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(day, date) and not isinstance(day, datetime) for day in value)
    ):
        try:
            return DateRange(value[0], value[1])
        except ValueError:
            raise _fail(index, f"{what} range ends before it starts") from None
    raise _fail(index, f"{what} must be a date (2027-04-22) or [first, last] dates")


def _text(entry: dict[str, Any], key: str, index: int, *, required: bool = False) -> str | None:
    value = entry.get(key)
    if value is None:
        if required:
            raise _fail(index, f"{key} is required")
        return None
    if not isinstance(value, str) or not value.strip():
        raise _fail(index, f"{key} must be text")
    return value.strip()


def _fares(entry: dict[str, Any], index: int) -> tuple[Fare, ...]:
    if "fares" in entry:
        if "price" in entry:
            raise _fail(index, "use either price or fares, not both")
        items = entry["fares"]
        if not isinstance(items, list) or not items:
            raise _fail(index, "fares must be a list of {price, currency, label}")
        fares = []
        for item in items:
            if not isinstance(item, dict) or "price" not in item:
                raise _fail(index, "each fare needs a price")
            fares.append(
                Fare(
                    _amount(item["price"], index, "price"),
                    _currency(item.get("currency", entry.get("currency")), index),
                    _text(item, "label", index),
                )
            )
        return tuple(fares)
    if "price" not in entry:
        raise _fail(index, "price is required")
    return (
        Fare(
            _amount(entry["price"], index, "price"),
            _currency(entry.get("currency"), index),
            _text(entry, "label", index),
        ),
    )


def _slug(*parts: str | None) -> str:
    return "-".join(normalize_text(part).replace(" ", "-") for part in parts if part)


def parse_manual_offers(text: str, *, fetched_at: datetime) -> list[Offer]:
    """Parse the manual offers file. Raises ``ManualOffersError`` on any invalid entry."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ManualOffersError(f"the manual offers file is not valid TOML: {exc}") from None
    entries = data.get("offers", [])
    if not isinstance(entries, list):
        raise ManualOffersError("[[offers]] must be a list of tables")
    offers: list[Offer] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise _fail(index, "must be a table")
        unknown = sorted(set(entry) - _KEYS)
        if unknown:
            raise _fail(index, f"unknown field {unknown[0]!r} (check the spelling)")
        origin = _text(entry, "origin", index, required=True)
        destination = _text(entry, "destination", index, required=True)
        carrier = _text(entry, "carrier", index)
        depart = _window(entry.get("depart"), index, "depart")
        back = _window(entry.get("return"), index, "return")
        if depart and back and back.end < depart.start:
            raise _fail(index, "return is before depart")
        trip_type_text = _text(entry, "trip_type", index)
        if trip_type_text is not None and trip_type_text not in _TRIP_TYPES:
            raise _fail(index, "trip_type must be roundtrip or one-way")
        trip_type = (
            _TRIP_TYPES[trip_type_text] if trip_type_text else ("roundtrip" if back else "one-way")
        )
        offer_id = _text(entry, "id", index) or _slug(
            origin,
            destination,
            depart.start.isoformat() if depart else None,
            back.start.isoformat() if back else None,
            carrier,
        )
        if offer_id in seen:
            raise _fail(index, f"id {offer_id!r} is used twice; give one of them its own id")
        seen.add(offer_id)
        link = _text(entry, "link", index)
        if link is not None and not link.startswith(("https://", "http://")):
            raise _fail(index, "link must start with https://")
        checked = entry.get("checked")
        if checked is not None and not (
            isinstance(checked, date) and not isinstance(checked, datetime)
        ):
            raise _fail(index, "checked must be a date such as 2026-11-16")
        title = _text(entry, "title", index) or " ".join(
            part for part in (carrier, f"{origin} – {destination}") if part
        )
        offers.append(
            Offer(
                source=NAME,
                title=title,
                url=f"manual:{offer_id}",
                fetched_at=fetched_at,
                carrier=carrier,
                origin=origin,
                destination=destination,
                trip_type=trip_type,
                fares=_fares(entry, index),
                published_on=checked,
                tags=("checked by hand",),
                depart_window=depart,
                return_window=back,
                link=link,
            )
        )
    return offers


class ManualOffers:
    name: ClassVar[str] = NAME
    description: ClassVar[str] = "Offers you checked yourself, from a local file"
    homepage: ClassVar[str] = "see `trip-offers manual path`"

    def __init__(self, path: Path | None = None) -> None:
        self.path = path

    def fetch(self, client: PoliteClient, options: FetchOptions) -> list[Offer]:
        path = self.path or default_path()
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise ManualOffersError(
                f"no manual offers file at {path}; run `trip-offers manual init` to create one"
            ) from None
        except OSError as exc:
            raise ManualOffersError(f"cannot read {path}: {exc.strerror}") from None
        return parse_manual_offers(text, fetched_at=datetime.now(UTC))
