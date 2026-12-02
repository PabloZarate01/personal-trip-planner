"""Command-line entry point: ``trip-planner``."""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import webbrowser
from collections.abc import Sequence

import uvicorn

from trip_app.app import create_app
from trip_app.paths import DATABASE_NAME, default_data_dir
from trip_app.settings import default_settings_path
from trip_calendar.config import default_config_path
from trip_offers import __version__
from trip_offers.lib.cache import default_cache_dir

HOST = "127.0.0.1"  # Never listen on other interfaces: the app has no login.
DEFAULT_PORT = 8765


def _port(value: str) -> int:
    number = int(value)
    if not 1024 <= number <= 65535:
        raise argparse.ArgumentTypeError("must be between 1024 and 65535")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trip-planner", description="Local web app for the trip planner."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v", "--verbose", action="count", default=0, help="log requests (-v) or debug (-vv)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    web = commands.add_parser("web", help=f"run the app on http://{HOST}:{DEFAULT_PORT}")
    web.add_argument("--port", type=_port, default=DEFAULT_PORT, help="port to listen on")
    web.add_argument(
        "--no-browser", action="store_true", help="do not open the app in your browser"
    )
    commands.add_parser("paths", help="print where the app reads and stores your data")
    return parser


def _cmd_paths() -> int:
    print(f"App settings     {default_settings_path()}")
    print(f"Calendar config  {default_config_path()}")
    print(f"App database     {default_data_dir() / DATABASE_NAME}")
    print(f"Page cache       {default_cache_dir()}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "paths":
        return _cmd_paths()
    level = (
        logging.WARNING
        if args.verbose == 0
        else logging.INFO
        if args.verbose == 1
        else logging.DEBUG
    )
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")
    if args.verbose < 2:
        logging.getLogger("httpx").setLevel(logging.WARNING)

    url = f"http://{HOST}:{args.port}"
    print(f"Trip planner running at {url} (press Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(
        create_app(),
        host=HOST,
        port=args.port,
        log_level="info" if args.verbose else "warning",
        access_log=args.verbose > 0,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
