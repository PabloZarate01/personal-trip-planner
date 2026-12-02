"""Command-line entry point: ``trip-calendar``."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from trip_calendar.config import (
    CalendarConfig,
    default_config_path,
    example_config,
    load_config,
)
from trip_calendar.models import CalendarError, DayOff
from trip_calendar.output import FORMATS, render_days_off, render_windows
from trip_calendar.planner import default_max_vacation, gather_days_off
from trip_calendar.windows import DEFAULT_MAX_VACATION, DEFAULT_MIN_DAYS, find_windows
from trip_offers import __version__
from trip_offers.lib.http import (
    DEFAULT_MIN_INTERVAL,
    BlockedError,
    DisallowedByRobotsError,
    FetchError,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3  # robots.txt disallows the URL or the site serves a bot challenge.

MAX_RANGE_DAYS = 3 * 366
MIN_INTERVAL = DEFAULT_MIN_INTERVAL  # Seconds between requests to one host.


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {value!r}") from None


def _non_negative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or more")
    return number


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be one or more")
    return number


def _add_range_and_fetch_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--year", type=int, help="calendar year (default: the current year)")
    command.add_argument(
        "--from", dest="start", type=_iso_date, metavar="DATE", help="start date, YYYY-MM-DD"
    )
    command.add_argument(
        "--to", dest="end", type=_iso_date, metavar="DATE", help="end date, YYYY-MM-DD"
    )
    command.add_argument("--format", choices=FORMATS, default="table", help="output format")
    command.add_argument("--refresh", action="store_true", help="ignore cached data, fetch again")
    command.add_argument(
        "--no-cache", action="store_true", help="do not read or write the on-disk cache"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trip-calendar",
        description="Find trip windows around the days off in your work calendar.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v", "--verbose", action="count", default=0, help="show progress (-v) or debug (-vv)"
    )
    parser.add_argument(
        "--config",
        type=Path,
        metavar="PATH",
        help=f"config file (default: {default_config_path()})",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="write a starting config file")
    init.add_argument("--force", action="store_true", help="overwrite an existing file")

    commands.add_parser("path", help="print the config file path")

    days_off = commands.add_parser("days-off", help="list the configured days off")
    _add_range_and_fetch_options(days_off)

    windows = commands.add_parser("windows", help="find trip windows around days off")
    _add_range_and_fetch_options(windows)
    windows.add_argument(
        "--max-vacation",
        type=_non_negative,
        metavar="DAYS",
        help=f"most vacation days a window may use (default: {DEFAULT_MAX_VACATION}, "
        "or vacation_days from the config if lower)",
    )
    windows.add_argument(
        "--min-days",
        type=_positive,
        default=DEFAULT_MIN_DAYS,
        metavar="DAYS",
        help=f"shortest window to show (default: {DEFAULT_MIN_DAYS})",
    )
    return parser


def _configure_logging(verbosity: int) -> None:
    level = logging.WARNING if verbosity == 0 else logging.INFO if verbosity == 1 else logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")
    if verbosity < 2:  # httpx logs every request at INFO.
        logging.getLogger("httpx").setLevel(logging.WARNING)


def _date_range(args: argparse.Namespace) -> tuple[date, date]:
    if args.year is not None and (args.start or args.end):
        raise CalendarError("use either --year or --from/--to, not both")
    if args.start or args.end:
        if not (args.start and args.end):
            raise CalendarError("--from and --to must be given together")
        if args.end < args.start:
            raise CalendarError("--to is before --from")
        if (args.end - args.start).days > MAX_RANGE_DAYS:
            raise CalendarError("the date range is limited to three years")
        return args.start, args.end
    year = args.year if args.year is not None else datetime.now(UTC).astimezone().year
    if not 1900 <= year <= 2200:
        raise CalendarError("--year must be between 1900 and 2200")
    return date(year, 1, 1), date(year, 12, 31)


def _gather(
    config: CalendarConfig, start: date, end: date, args: argparse.Namespace
) -> tuple[list[DayOff], list[str]]:
    return gather_days_off(
        config,
        start,
        end,
        use_cache=not args.refresh,
        disk_cache=not args.no_cache,
        min_interval=MIN_INTERVAL,
    )


def _cmd_init(path: Path, force: bool) -> int:
    if path.exists() and not force:
        print(f"error: {path} already exists (use --force to overwrite)", file=sys.stderr)
        return EXIT_USAGE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(example_config(), encoding="utf-8")
    print(f"Wrote {path}. Edit it to describe your work calendar.")
    return EXIT_OK


def _run(args: argparse.Namespace, config_path: Path) -> int:
    config = load_config(config_path)
    start, end = _date_range(args)
    days, credits = _gather(config, start, end, args)
    if args.command == "days-off":
        print(render_days_off(days, credits, args.format))
        return EXIT_OK
    max_vacation = args.max_vacation
    if max_vacation is None:
        max_vacation = default_max_vacation(config)
    windows = find_windows(
        days,
        start=start,
        end=end,
        weekend=config.weekend,
        max_vacation=max_vacation,
        min_days=args.min_days,
    )
    print(render_windows(windows, credits, args.format))
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _configure_logging(args.verbose)
    config_path = args.config.expanduser() if args.config else default_config_path()
    if args.command == "path":
        print(config_path)
        return EXIT_OK
    if args.command == "init":
        return _cmd_init(config_path, args.force)
    try:
        return _run(args, config_path)
    except CalendarError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except (BlockedError, DisallowedByRobotsError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
