"""A polite HTTP client: robots.txt, per-host rate limit, on-disk cache and bounded retries.

Every source fetches through ``PoliteClient`` so these rules apply everywhere.
The client never tries to get past bot protection: if a site serves a challenge
page, it raises ``BlockedError`` and the caller stops.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import TracebackType
from urllib.parse import urlsplit

import httpx

from trip_offers import __version__
from trip_offers.lib.cache import DiskCache
from trip_offers.lib.ratelimit import RateLimiter
from trip_offers.lib.robots import RobotsPolicy, RobotsResponse

log = logging.getLogger(__name__)

PRODUCT_NAME = "personal-trip-planner"
CONTACT_ENV = "TRIP_OFFERS_CONTACT"

DEFAULT_TIMEOUT = 20.0
DEFAULT_MIN_INTERVAL = 2.0
DEFAULT_MAX_RETRIES = 3
ROBOTS_TTL = 24 * 3600
MAX_RETRY_AFTER = 120.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    """The request failed after all retries, or returned a non-retryable error status."""


class DisallowedByRobotsError(FetchError):
    """robots.txt does not allow this URL for our user agent."""


class BlockedError(FetchError):
    """The site answered with a bot challenge. We do not try to bypass it."""


def build_user_agent(contact: str | None = None) -> str:
    """Return an honest User-Agent. ``contact`` (a URL or email) is appended when given."""
    contact = contact if contact is not None else os.environ.get(CONTACT_ENV, "").strip()
    agent = f"{PRODUCT_NAME}/{__version__}"
    return f"{agent} (+{contact})" if contact else agent


def is_bot_challenge(response: httpx.Response) -> bool:
    """Detect common bot-challenge pages (Cloudflare and similar)."""
    if response.headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if response.status_code not in (403, 429, 503):
        return False
    body = response.text[:20_000]
    markers = ("challenges.cloudflare.com", "cf_chl_opt", "<title>Just a moment...</title>")
    return any(marker in body for marker in markers)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        seconds = when.timestamp() - time.time()
    return min(max(seconds, 0.0), MAX_RETRY_AFTER)


@dataclass(frozen=True, slots=True)
class Page:
    url: str
    text: str
    fetched_at: datetime
    from_cache: bool


class PoliteClient:
    """Fetch text over HTTP while respecting robots.txt, rate limits and the cache."""

    def __init__(
        self,
        *,
        cache: DiskCache | None = None,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        max_retries: int = DEFAULT_MAX_RETRIES,
        timeout: float = DEFAULT_TIMEOUT,
        user_agent: str | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.user_agent = user_agent or build_user_agent()
        self.cache = cache
        self.max_retries = max_retries
        self._sleep = sleep
        self._http = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept-Language": "en"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self.rate_limiter = RateLimiter(min_interval, sleep=sleep)
        self.robots = RobotsPolicy(PRODUCT_NAME, self._fetch_robots)

    # -- public API -----------------------------------------------------------------

    def get_page(self, url: str, *, ttl: float, use_cache: bool = True) -> Page:
        """Return ``url``, served from cache when younger than ``ttl`` seconds.

        ``use_cache=False`` skips the cache read but still stores the fresh response.
        ``Page.fetched_at`` is when the body was downloaded, even if it came from cache.
        """
        if use_cache and self.cache is not None:
            entry = self.cache.get_entry(url, ttl=ttl)
            if entry is not None:
                log.debug("cache hit %s", url)
                fetched_at = datetime.fromtimestamp(entry.stored_at, UTC)
                return Page(url, entry.value, fetched_at, from_cache=True)

        if not self.robots.can_fetch(url):
            raise DisallowedByRobotsError(f"robots.txt disallows {url}")

        response = self._request(url, crawl_delay=self.robots.crawl_delay(url))
        page = Page(url, response.text, datetime.now(UTC), from_cache=False)
        if self.cache is not None:
            self.cache.set(url, page.text)
        return page

    def get_text(self, url: str, *, ttl: float, use_cache: bool = True) -> str:
        """Like ``get_page`` but return only the body."""
        return self.get_page(url, ttl=ttl, use_cache=use_cache).text

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # -- internals ------------------------------------------------------------------

    def _request(self, url: str, *, crawl_delay: float | None) -> httpx.Response:
        host = urlsplit(url).netloc
        last_error: str = "no attempt made"
        for attempt in range(self.max_retries + 1):
            self.rate_limiter.wait(host, at_least=crawl_delay)
            try:
                response = self._http.get(url)
            except httpx.TransportError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                backoff: float | None = None
            else:
                if is_bot_challenge(response):
                    raise BlockedError(
                        f"{host} answered with a bot challenge (HTTP {response.status_code}); "
                        "not retrying and not bypassing it"
                    )
                if response.is_success:
                    log.debug("fetched %s (%s)", url, response.status_code)
                    return response
                if response.status_code not in RETRY_STATUSES:
                    raise FetchError(f"GET {url} returned HTTP {response.status_code}")
                last_error = f"HTTP {response.status_code}"
                backoff = _retry_after_seconds(response)

            if attempt < self.max_retries:
                delay = backoff if backoff is not None else 2.0 ** (attempt + 1)
                log.info("retrying %s in %.1fs after %s", url, delay, last_error)
                self._sleep(delay)
        raise FetchError(f"GET {url} failed after {self.max_retries + 1} attempts: {last_error}")

    def _fetch_robots(self, robots_url: str) -> RobotsResponse:
        if self.cache is not None:
            cached = self.cache.get(robots_url, ttl=ROBOTS_TTL)
            if cached is not None:
                return RobotsResponse(200, cached)

        host = urlsplit(robots_url).netloc
        self.rate_limiter.wait(host)
        try:
            response = self._http.get(robots_url)
        except httpx.TransportError as exc:
            log.warning("could not fetch %s: %s", robots_url, exc)
            return RobotsResponse(None)

        if is_bot_challenge(response):
            raise BlockedError(f"{host} answered robots.txt with a bot challenge")
        if response.is_success and self.cache is not None:
            self.cache.set(robots_url, response.text)
        return RobotsResponse(response.status_code, response.text)
