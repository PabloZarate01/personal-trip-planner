"""Run offer fetches in the background, one at a time, and record them in the store.

Fetches go through the same ``PoliteClient`` as the CLI: robots.txt, the per-host rate
limit, the on-disk page cache and the bot-challenge check all apply.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from trip_app.store import FetchRecord, Store
from trip_offers.lib.cache import DiskCache
from trip_offers.lib.http import (
    DEFAULT_MIN_INTERVAL,
    BlockedError,
    DisallowedByRobotsError,
    FetchError,
    PoliteClient,
)
from trip_offers.sources import FetchOptions, get_source

log = logging.getLogger(__name__)

type Submit = Callable[[Callable[[], None]], object]


class FetchRunner:
    def __init__(
        self, store: Store, submit: Submit, *, min_interval: float = DEFAULT_MIN_INTERVAL
    ) -> None:
        self.store = store
        self.submit = submit
        self.min_interval = min_interval
        self._lock = threading.Lock()

    def start(self, source_name: str, pages: int, *, use_cache: bool = True) -> FetchRecord:
        """Queue a fetch, or return the one already running.

        Raises ``KeyError`` for an unknown source.
        """
        source = get_source(source_name)
        with self._lock:
            running = self.store.running_fetch()
            if running is not None:
                return running
            record = self.store.start_fetch(source.name, pages)
        self.submit(lambda: self._run(record.id, source_name, pages, use_cache))
        return record

    def _run(self, fetch_id: int, source_name: str, pages: int, use_cache: bool) -> None:
        source = get_source(source_name)
        try:
            with (
                DiskCache.default() as cache,
                PoliteClient(cache=cache, min_interval=self.min_interval) as client,
            ):
                offers = source.fetch(client, FetchOptions(pages=pages, use_cache=use_cache))
            count = self.store.save_offers(fetch_id, offers)
        except (BlockedError, DisallowedByRobotsError) as exc:
            self.store.finish_fetch(fetch_id, "refused", message=str(exc))
        except FetchError as exc:
            self.store.finish_fetch(fetch_id, "error", message=str(exc))
        except Exception as exc:  # A parser bug must not leave the fetch "running" forever.
            log.exception("fetch %s from %s failed", fetch_id, source_name)
            self.store.finish_fetch(fetch_id, "error", message=f"Unexpected error: {exc}")
        else:
            self.store.finish_fetch(fetch_id, "ok", offer_count=count)
