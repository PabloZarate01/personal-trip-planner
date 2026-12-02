"""robots.txt handling that follows RFC 9309 for unreachable or missing files."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RobotsResponse:
    """The outcome of fetching a robots.txt file. ``status`` is ``None`` on network errors."""

    status: int | None
    text: str = ""


# Receives the robots.txt URL; returns what the server answered.
RobotsFetcher = Callable[[str], RobotsResponse]


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise ValueError(f"not an absolute URL: {url!r}")
    return f"{parts.scheme}://{parts.netloc}"


class RobotsPolicy:
    """Answer "may I fetch this URL?" per origin, fetching each robots.txt once.

    Following RFC 9309:
    - 2xx: obey the rules in the file.
    - 4xx (including 404): no rules apply, everything is allowed.
    - 5xx or network error: treat the site as fully disallowed.
    """

    def __init__(self, user_agent: str, fetch: RobotsFetcher) -> None:
        self.user_agent = user_agent
        self._fetch = fetch
        self._parsers: dict[str, RobotFileParser] = {}

    def _parser_for(self, url: str) -> RobotFileParser:
        origin = origin_of(url)
        parser = self._parsers.get(origin)
        if parser is not None:
            return parser

        robots_url = f"{origin}/robots.txt"
        response = self._fetch(robots_url)
        parser = RobotFileParser(robots_url)
        if response.status is not None and 200 <= response.status < 300:
            parser.parse(response.text.splitlines())
        elif response.status is not None and 400 <= response.status < 500:
            parser.allow_all = True
        else:
            log.warning(
                "robots.txt unavailable at %s (status %s); disallowing", robots_url, response.status
            )
            parser.disallow_all = True
        self._parsers[origin] = parser
        return parser

    def can_fetch(self, url: str) -> bool:
        return self._parser_for(url).can_fetch(self.user_agent, url)

    def crawl_delay(self, url: str) -> float | None:
        delay = self._parser_for(url).crawl_delay(self.user_agent)
        return float(delay) if delay is not None else None
