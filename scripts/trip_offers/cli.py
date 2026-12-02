"""Command-line entry point: ``trip-offers``."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation

from trip_offers import __version__
from trip_offers.filters import OfferFilter
from trip_offers.lib.cache import DiskCache, default_cache_dir
from trip_offers.lib.http import (
    DEFAULT_MIN_INTERVAL,
    BlockedError,
    DisallowedByRobotsError,
    FetchError,
    PoliteClient,
)
from trip_offers.models import DateRange
from trip_offers.output import FORMATS, render
from trip_offers.sources import SOURCES, FetchOptions, get_source
from trip_offers.sources.manual import default_path as manual_path
from trip_offers.sources.manual import example_file as manual_example

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3  # robots.txt disallows the URL or the site serves a bot challenge.

MAX_PAGES = 5


def _price(value: str) -> Decimal:
    try:
        price = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if price < 0:
        raise argparse.ArgumentTypeError("price must be zero or positive")
    return price


def _date_range(value: str) -> DateRange:
    start, sep, end = value.partition("..")
    try:
        if not sep:
            raise ValueError
        return DateRange(date.fromisoformat(start), date.fromisoformat(end))
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected START..END as YYYY-MM-DD..YYYY-MM-DD, got {value!r}"
        ) from None


def _days(value: str) -> int:
    days = int(value)
    if days < 1:
        raise argparse.ArgumentTypeError("must be one or more")
    return days


def _pages(value: str) -> int:
    pages = int(value)
    if not 1 <= pages <= MAX_PAGES:
        raise argparse.ArgumentTypeError(f"pages must be between 1 and {MAX_PAGES}")
    return pages


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trip-offers",
        description="Fetch travel offers from public sources, politely.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="show progress (-v) or debug output (-vv) on stderr",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("sources", help="list available sources")

    fetch = commands.add_parser("fetch", help="fetch offers from a source")
    fetch.add_argument("source", help="source name (see `trip-offers sources`)")
    fetch.add_argument(
        "--pages", type=_pages, default=1, help=f"listing pages to read, 1-{MAX_PAGES} (default: 1)"
    )
    fetch.add_argument(
        "--from", dest="origin", metavar="TEXT", help="keep offers whose origin contains TEXT"
    )
    fetch.add_argument(
        "--to",
        dest="destination",
        metavar="TEXT",
        help="keep offers whose destination contains TEXT",
    )
    fetch.add_argument(
        "--max-price",
        type=_price,
        metavar="AMOUNT",
        help="keep offers whose lowest fare is at most AMOUNT",
    )
    fetch.add_argument(
        "--depart-between",
        type=_date_range,
        metavar="START..END",
        help="keep offers you can depart on some day in this range",
    )
    fetch.add_argument(
        "--return-between",
        type=_date_range,
        metavar="START..END",
        help="keep offers you can return on some day in this range",
    )
    fetch.add_argument(
        "--min-days", type=_days, metavar="DAYS", help="shortest trip, both ends counted"
    )
    fetch.add_argument(
        "--max-days", type=_days, metavar="DAYS", help="longest trip, both ends counted"
    )
    fetch.add_argument(
        "--include-undated",
        action="store_true",
        help="with date filters, also show offers whose source publishes no travel dates",
    )
    fetch.add_argument("--format", choices=FORMATS, default="table", help="output format")
    fetch.add_argument("--refresh", action="store_true", help="ignore cached pages and fetch again")
    fetch.add_argument(
        "--no-cache", action="store_true", help="do not read or write the on-disk cache"
    )
    fetch.add_argument(
        "--min-interval",
        type=float,
        default=DEFAULT_MIN_INTERVAL,
        metavar="SECONDS",
        help=f"minimum seconds between requests to a host "
        f"(default: {DEFAULT_MIN_INTERVAL}; robots.txt Crawl-delay wins "
        "if larger)",
    )

    cache = commands.add_parser("cache", help="manage the on-disk cache")
    cache.add_argument("action", choices=("path", "clear"))

    manual = commands.add_parser("manual", help="the file of offers you checked yourself")
    manual.add_argument("action", choices=("path", "init"))
    manual.add_argument("--force", action="store_true", help="with init, overwrite the file")
    return parser


def _configure_logging(verbosity: int) -> None:
    level = logging.WARNING if verbosity == 0 else logging.INFO if verbosity == 1 else logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")
    if verbosity < 2:  # httpx logs every request at INFO.
        logging.getLogger("httpx").setLevel(logging.WARNING)


def _cmd_sources() -> int:
    if not SOURCES:
        print("No sources are registered.")
        return EXIT_OK
    width = max(len(name) for name in SOURCES)
    for name in sorted(SOURCES):
        source = SOURCES[name]
        print(f"{name.ljust(width)}  {source.description} ({source.homepage})")
    return EXIT_OK


def _cmd_fetch(args: argparse.Namespace) -> int:
    try:
        source = get_source(args.source)
    except KeyError as exc:
        print(f"error: {exc.args[0]}", file=sys.stderr)
        return EXIT_USAGE

    cache = None if args.no_cache else DiskCache.default()
    options = FetchOptions(pages=args.pages, use_cache=not (args.refresh or args.no_cache))
    try:
        with PoliteClient(cache=cache, min_interval=args.min_interval) as client:
            offers = source.fetch(client, options)
    except (BlockedError, DisallowedByRobotsError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        if cache is not None:
            cache.close()

    offer_filter = OfferFilter(
        origin=args.origin,
        destination=args.destination,
        max_price=args.max_price,
        depart_between=args.depart_between,
        return_between=args.return_between,
        min_days=args.min_days,
        max_days=args.max_days,
    )
    matched, undated = offer_filter.split(offers)
    if args.include_undated:
        matched += undated
    elif undated:
        print(
            f"note: {len(undated)} matching offers publish no travel dates; "
            "add --include-undated to show them.",
            file=sys.stderr,
        )
    print(render(matched, args.format))
    if not matched and args.pages < MAX_PAGES:
        print(
            f"note: searched {args.pages} listing page(s); "
            f"try --pages {MAX_PAGES} for older offers.",
            file=sys.stderr,
        )
    return EXIT_OK


def _cmd_cache(args: argparse.Namespace) -> int:
    if args.action == "path":
        print(default_cache_dir())
        return EXIT_OK
    with DiskCache.default() as cache:
        removed = cache.clear()
    print(f"Removed {removed} cached entries.")
    return EXIT_OK


def _cmd_manual(args: argparse.Namespace) -> int:
    path = manual_path()
    if args.action == "path":
        print(path)
        return EXIT_OK
    if path.exists() and not args.force:
        print(f"error: {path} already exists (use --force to overwrite)", file=sys.stderr)
        return EXIT_USAGE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(manual_example(), encoding="utf-8")
    print(f"Wrote {path}. Add the offers you check by hand, then run `trip-offers fetch manual`.")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _configure_logging(args.verbose)
    if args.command == "sources":
        return _cmd_sources()
    if args.command == "fetch":
        return _cmd_fetch(args)
    if args.command == "manual":
        return _cmd_manual(args)
    return _cmd_cache(args)


if __name__ == "__main__":
    sys.exit(main())
