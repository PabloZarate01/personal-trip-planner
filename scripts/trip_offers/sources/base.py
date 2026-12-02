"""The interface every offer source implements."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Protocol

from trip_offers.lib.http import PoliteClient
from trip_offers.models import Offer


@dataclass(frozen=True, slots=True)
class FetchOptions:
    """Options shared by all sources. A source ignores the ones it cannot honor."""

    pages: int = 1
    use_cache: bool = True


class Source(Protocol):
    """A provider of offers.

    Implementations keep network access in ``fetch`` and put parsing in pure functions
    that take a string, so parsers can be tested against saved fixtures.
    """

    name: ClassVar[str]
    description: ClassVar[str]
    homepage: ClassVar[str]

    def fetch(self, client: PoliteClient, options: FetchOptions) -> list[Offer]: ...
