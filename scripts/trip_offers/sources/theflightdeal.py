"""The Flight Deal (https://www.theflightdeal.com): airfare deals, mostly from US cities.

Access notes, checked on 2026-11-16:
- robots.txt allows everything except /wp-admin/ and sets no Crawl-delay.
- The site publishes no terms of use. Its disclaimer does not mention automated access.
- Listing pages are server-rendered HTML, so no browser is needed.

The source reads only listing pages (18 deals each), never individual posts, and
caches them for an hour. The site's own RSS feed updates hourly too.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser, LexborNode

from trip_offers.lib.http import PoliteClient
from trip_offers.models import Fare, Offer, TripType
from trip_offers.sources.base import FetchOptions

log = logging.getLogger(__name__)

NAME = "theflightdeal"
BASE_URL = "https://www.theflightdeal.com/"
LISTING_TTL = 3600

# "Carrier: Origin – Destination. $655 (Basic Economy) / $735 (Regular Economy). Roundtrip, ..."
# The route can itself contain periods ("Washington D.C."), so it ends at ". " followed by a price.
_TITLE_RE = re.compile(
    r"^(?P<head>.+?):\s+(?P<route>.+?)\.\s+(?P<prices>(?:US|CA?)?\$.+?|[€£].+?)\.\s+(?P<trip>.+)$"
)
_PRICE_RE = re.compile(
    r"(?P<symbol>US\$|CA?\$|\$|€|£)\s?(?P<amount>\d{1,3}(?:,\d{3})+|\d+)(?P<cents>\.\d{1,2})?"
    r"(?:\s*\((?P<label>[^)]+)\))?"
)
_ROUTE_SEPARATOR_RE = re.compile(r"\s+[–—-]\s+")
_BOTH_DIRECTIONS_RE = re.compile(r"\s*\(and vice versa\)\s*", re.IGNORECASE)
_CURRENCIES = {"$": "USD", "US$": "USD", "C$": "CAD", "CA$": "CAD", "€": "EUR", "£": "GBP"}
_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ),
        start=1,
    )
}
_DATE_RE = re.compile(r"^(?P<month>[A-Za-z]+)\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})$")


@dataclass(frozen=True, slots=True)
class ParsedTitle:
    carrier: str | None = None
    origin: str | None = None
    destination: str | None = None
    both_directions: bool = False
    trip_type: TripType | None = None
    fares: tuple[Fare, ...] = ()
    series: str | None = None


@dataclass(frozen=True, slots=True)
class ListingPage:
    offers: list[Offer]
    next_url: str | None


def parse_title(title: str) -> ParsedTitle:
    """Split a deal headline into its parts. Unrecognized headlines give an empty result."""
    match = _TITLE_RE.match(" ".join(title.split()))
    if match is None:
        return ParsedTitle()

    # "The Shorthaul – Delta" is a series name followed by the carrier.
    head_parts = _ROUTE_SEPARATOR_RE.split(match["head"])
    carrier = head_parts[-1].strip() or None
    series = " – ".join(head_parts[:-1]).strip() or None

    route = match["route"]
    both_directions = bool(_BOTH_DIRECTIONS_RE.search(route))
    route = _BOTH_DIRECTIONS_RE.sub(" ", route).strip()
    ends = _ROUTE_SEPARATOR_RE.split(route, maxsplit=1)
    origin, destination = (ends[0].strip(), ends[1].strip()) if len(ends) == 2 else (None, None)

    return ParsedTitle(
        carrier=carrier,
        origin=origin or None,
        destination=destination or None,
        both_directions=both_directions,
        trip_type=_trip_type(match["trip"]),
        fares=parse_fares(match["prices"]),
        series=series,
    )


def parse_fares(text: str) -> tuple[Fare, ...]:
    fares = []
    for match in _PRICE_RE.finditer(text):
        amount = Decimal(match["amount"].replace(",", "") + (match["cents"] or ""))
        label = match["label"].strip() if match["label"] else None
        fares.append(Fare(amount=amount, currency=_CURRENCIES[match["symbol"]], label=label))
    return tuple(fares)


def _trip_type(text: str) -> TripType | None:
    lowered = text.casefold()
    if re.search(r"round[\s-]?trip", lowered):
        return "roundtrip"
    if re.search(r"one[\s-]?way", lowered):
        return "one-way"
    return None


def parse_date(text: str) -> date | None:
    """Parse "November 15, 2026" without depending on the process locale."""
    match = _DATE_RE.match(" ".join(text.split()))
    if match is None:
        return None
    month = _MONTHS.get(match["month"].casefold())
    if month is None:
        return None
    try:
        return date(int(match["year"]), month, int(match["day"]))
    except ValueError:
        return None


def _is_same_site_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and parts.netloc == urlsplit(BASE_URL).netloc


def _text(node: LexborNode | None) -> str:
    return " ".join(node.text().split()) if node is not None else ""


def _parse_article(article: LexborNode, *, page_url: str, fetched_at: datetime) -> Offer | None:
    link = article.css_first("h2.entry-title a")
    href = link.attributes.get("href") if link is not None else None
    title = _text(link)
    if not href or not title:
        log.debug("skipping article without a title link on %s", page_url)
        return None
    url = urljoin(page_url, href)
    if not _is_same_site_url(url):
        log.debug("skipping off-site link %s", url)
        return None

    parsed = parse_title(title)
    if not parsed.fares:
        log.debug("headline did not match the deal pattern: %r", title)
    tags = tuple(
        name for node in article.css(".entry-category a[rel~=category]") if (name := _text(node))
    )
    if parsed.series:
        tags = (*tags, parsed.series)

    return Offer(
        source=NAME,
        title=title,
        url=url,
        fetched_at=fetched_at,
        carrier=parsed.carrier,
        origin=parsed.origin,
        destination=parsed.destination,
        both_directions=parsed.both_directions,
        trip_type=parsed.trip_type,
        fares=parsed.fares,
        published_on=parse_date(_text(article.css_first(".entry-date .date"))),
        tags=tags,
    )


def parse_listing(html: str, *, page_url: str, fetched_at: datetime) -> ListingPage:
    """Parse one listing page (the home page or /page/N/)."""
    tree = LexborHTMLParser(html)
    offers = []
    # Only the main list: the home page also has a "featured" carousel of site news.
    for article in tree.css(".posts-container article.post"):
        offer = _parse_article(article, page_url=page_url, fetched_at=fetched_at)
        if offer is not None:
            offers.append(offer)

    next_url = None
    next_link = tree.css_first(".entry-pagination .next-post a")
    if next_link is not None and (href := next_link.attributes.get("href")):
        candidate = urljoin(page_url, href)
        next_url = candidate if _is_same_site_url(candidate) else None
    return ListingPage(offers=offers, next_url=next_url)


class TheFlightDeal:
    name: ClassVar[str] = NAME
    description: ClassVar[str] = "Airfare deals, mostly departing from US cities"
    homepage: ClassVar[str] = BASE_URL

    def fetch(self, client: PoliteClient, options: FetchOptions) -> list[Offer]:
        offers: list[Offer] = []
        seen: set[str] = set()
        url: str | None = BASE_URL
        for _ in range(options.pages):
            if url is None:
                break
            fetched = client.get_page(url, ttl=LISTING_TTL, use_cache=options.use_cache)
            page = parse_listing(fetched.text, page_url=url, fetched_at=fetched.fetched_at)
            if not page.offers:
                log.warning("no offers found on %s; the page layout may have changed", url)
            for offer in page.offers:
                if offer.url not in seen:
                    seen.add(offer.url)
                    offers.append(offer)
            url = page.next_url
        return offers
