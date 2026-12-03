"""The FastAPI application: server-rendered pages, enhanced with HTMX."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from trip_app import calendar_view, formatting, offers_page, trips, trips_page
from trip_app.jobs import FetchRunner, Submit
from trip_app.paths import DATABASE_NAME, default_data_dir
from trip_app.security import LocalOnlyMiddleware
from trip_app.settings import SettingsError, default_settings_path, load_settings
from trip_app.store import Store
from trip_calendar.config import default_config_path, example_config, load_config
from trip_calendar.models import CalendarError
from trip_calendar.output import REMINDER, format_dates
from trip_calendar.planner import default_max_vacation, gather_days_off
from trip_calendar.windows import DEFAULT_MIN_DAYS, find_windows
from trip_offers import __version__
from trip_offers.lib.http import (
    DEFAULT_MIN_INTERVAL,
    BlockedError,
    DisallowedByRobotsError,
    FetchError,
)

HERE = Path(__file__).parent
MAX_VACATION_CHOICES = range(0, 11)
MIN_DAYS_CHOICES = range(2, 11)
YEARS_BACK, YEARS_AHEAD = 1, 3


def _today() -> date:
    return date.today()  # noqa: DTZ011 - the traveler's local date is what matters here.


def create_app(
    *,
    calendar_config: Path | None = None,
    app_config: Path | None = None,
    data_dir: Path | None = None,
    min_interval: float = DEFAULT_MIN_INTERVAL,
    today: Callable[[], date] = _today,
    submit: Submit | None = None,
) -> FastAPI:
    """Build the app. Arguments exist so tests can point it at fixtures.

    ``submit`` runs background jobs; by default a single worker thread, so fetches never
    overlap.
    """
    executor = None
    if submit is None:
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fetch")
        submit = executor.submit

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    store = Store((data_dir or default_data_dir()) / DATABASE_NAME)
    store.fail_interrupted()
    runner = FetchRunner(store, submit, min_interval=min_interval)

    app = FastAPI(
        title="Trip planner", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    try:
        tailnet_hosts = load_settings(app_config or default_settings_path()).tailnet_hosts
    except SettingsError:
        tailnet_hosts = ()  # The settings page reports the problem.
    app.add_middleware(LocalOnlyMiddleware, tailnet_hosts=frozenset(tailnet_hosts))
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["dates"] = format_dates
    templates.env.filters["range_label"] = calendar_view.range_label
    templates.env.filters["holidays"] = calendar_view.holiday_names
    templates.env.filters["window_key"] = calendar_view.window_key
    templates.env.filters["money"] = formatting.money
    templates.env.filters["ago"] = formatting.time_ago
    templates.env.filters["local_time"] = formatting.local_time
    templates.env.filters["short_date"] = formatting.short_date
    templates.env.filters["date_range"] = formatting.date_range
    templates.env.filters["convert"] = formatting.convert_fare
    templates.env.globals["version"] = __version__
    # Changes when the stylesheet does, so browsers fetch the new one after an update.
    templates.env.globals["asset_version"] = hashlib.sha256(
        (HERE / "static" / "app.css").read_bytes()
    ).hexdigest()[:10]

    def config_path() -> Path:
        return calendar_config or default_config_path()

    def settings_path() -> Path:
        return app_config or default_settings_path()

    def planned_trips() -> list[trips.Trip]:
        """Trips from the trips folder, or none when it isn't set up. Never fails the page."""
        try:
            folder = load_settings(settings_path()).trips_dir
        except SettingsError:
            return []
        if folder is None or not folder.is_dir():
            return []
        try:
            return trips.load_trips(folder)
        except OSError:
            return []

    def page(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
        return templates.TemplateResponse(request, name, context, status_code=status_code)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError) -> HTMLResponse:
        fields = ", ".join(str(error["loc"][-1]) for error in exc.errors())
        return page(
            request,
            "error.html",
            400,
            title="That request doesn't look right",
            message=f"Check these values: {fields}.",
        )

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/calendar", status_code=307)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        # Browsers ask for this path before reading the page's <link rel="icon">.
        return FileResponse(HERE / "static" / "apple-touch-icon.png", media_type="image/png")

    @app.get("/calendar", response_class=HTMLResponse)
    def calendar_page(
        request: Request,
        year: Annotated[int | None, Query(ge=1900, le=2200)] = None,
        max_vacation: Annotated[int | None, Query(ge=0, le=30)] = None,
        min_days: Annotated[int, Query(ge=1, le=60)] = DEFAULT_MIN_DAYS,
        w: Annotated[str | None, Query(max_length=32)] = None,
    ) -> HTMLResponse:
        path = config_path()
        if not path.exists():
            return page(request, "setup.html", path=path)
        current = today()
        year = year or current.year
        try:
            config = load_config(path)
            start, end = date(year, 1, 1), date(year, 12, 31)
            days, credits = gather_days_off(config, start, end, min_interval=min_interval)
        except CalendarError as exc:
            return page(
                request,
                "error.html",
                500,
                title="Your calendar config has a problem",
                message=str(exc),
                path=path,
            )
        except (BlockedError, DisallowedByRobotsError) as exc:
            return page(
                request,
                "error.html",
                502,
                title="A data source refused the request",
                message=str(exc),
            )
        except FetchError as exc:
            return page(
                request,
                "error.html",
                502,
                title="Couldn't reach a data source",
                message=str(exc),
            )
        if max_vacation is None:
            max_vacation = default_max_vacation(config)
        windows = find_windows(
            days,
            start=start,
            end=end,
            weekend=config.weekend,
            max_vacation=max_vacation,
            min_days=min_days,
        )
        selected = calendar_view.find_window(windows, w)
        blocks = calendar_view.trip_blocks(planned_trips(), year, days, config.weekend)
        years = range(
            min(year, current.year) - YEARS_BACK, max(year, current.year) + YEARS_AHEAD + 1
        )
        return page(
            request,
            "calendar.html",
            year=year,
            years=years,
            max_vacation=max_vacation,
            min_days=min_days,
            max_vacation_choices=sorted({*MAX_VACATION_CHOICES, max_vacation}),
            min_days_choices=sorted({*MIN_DAYS_CHOICES, min_days}),
            vacation_days=config.vacation_days,
            weekend=config.weekend,
            months=calendar_view.month_grids(
                year,
                days,
                windows,
                weekend=config.weekend,
                selected=selected,
                today=current,
                trips=blocks,
            ),
            trips=blocks,
            planned_vacation=calendar_view.planned_vacation(blocks, year),
            windows=windows,
            selected=selected,
            prompt=calendar_view.planning_prompt(selected) if selected else None,
            summary=calendar_view.summarize(days, windows, config.weekend),
            credits=credits,
            reminder=REMINDER,
        )

    @app.post("/calendar/init")
    def init_calendar() -> Response:
        path = config_path()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(example_config(), encoding="utf-8")
        return RedirectResponse("/calendar", status_code=303)

    offers_page.register(
        app, page=page, store=store, runner=runner, settings_path=settings_path, today=today
    )
    trips_page.register(app, page=page, store=store, settings_path=settings_path, today=today)
    return app
