"""Source-independent data model for travel offers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

TripType = Literal["roundtrip", "one-way"]


@dataclass(frozen=True, slots=True)
class Fare:
    """One advertised price, for example the basic-economy price of a deal."""

    amount: Decimal
    currency: str
    label: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"amount": str(self.amount), "currency": self.currency, "label": self.label}


@dataclass(frozen=True, slots=True, order=True)
class DateRange:
    """Inclusive range of dates, such as the days a deal's outbound flight can depart."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("end is before start")

    def overlaps(self, other: DateRange) -> bool:
        return self.start <= other.end and other.start <= self.end

    def to_dict(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}


@dataclass(frozen=True, slots=True)
class Offer:
    """A deal published by a source.

    Fields other than ``source``, ``title``, ``url`` and ``fetched_at`` are best effort:
    a source fills what it can parse and leaves the rest as ``None`` or empty, rather than
    dropping the offer.
    """

    source: str
    title: str
    url: str
    fetched_at: datetime
    carrier: str | None = None
    origin: str | None = None
    destination: str | None = None
    both_directions: bool = False
    trip_type: TripType | None = None
    fares: tuple[Fare, ...] = ()
    published_on: date | None = None
    tags: tuple[str, ...] = field(default=())
    # When the source says when you can travel. Most deal listings don't.
    depart_window: DateRange | None = None
    return_window: DateRange | None = None
    # Page to view the deal, when ``url`` is only an identifier (as for manual offers).
    link: str | None = None

    @property
    def view_url(self) -> str | None:
        """Where a person can see the deal: ``link``, else ``url`` if it is a web address."""
        url = self.link or self.url
        return url if url.startswith(("https://", "http://")) else None

    @property
    def lowest_fare(self) -> Fare | None:
        return min(self.fares, key=lambda fare: fare.amount, default=None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "title": self.title,
            "url": self.url,
            "carrier": self.carrier,
            "origin": self.origin,
            "destination": self.destination,
            "both_directions": self.both_directions,
            "trip_type": self.trip_type,
            "fares": [fare.to_dict() for fare in self.fares],
            "published_on": self.published_on.isoformat() if self.published_on else None,
            "fetched_at": self.fetched_at.isoformat(),
            "tags": list(self.tags),
            "depart_window": self.depart_window.to_dict() if self.depart_window else None,
            "return_window": self.return_window.to_dict() if self.return_window else None,
            "link": self.link,
        }
