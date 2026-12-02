"""Per-host rate limiting: never send two requests to the same host closer than an interval."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class RateLimiter:
    """Enforce a minimum interval between requests to each host.

    The effective interval for a request is the larger of the limiter's default and
    any per-request minimum (for example a robots.txt ``Crawl-delay``).
    """

    def __init__(
        self,
        min_interval: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_interval < 0:
            raise ValueError("min_interval must be zero or positive")
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, *, at_least: float | None = None) -> float:
        """Block until a request to ``host`` is allowed. Return the seconds slept."""
        interval = max(self.min_interval, at_least or 0.0)
        with self._lock:
            now = self._clock()
            last = self._last.get(host)
            delay = 0.0 if last is None else max(0.0, last + interval - now)
            if delay:
                self._sleep(delay)
            self._last[host] = now + delay
            return delay
