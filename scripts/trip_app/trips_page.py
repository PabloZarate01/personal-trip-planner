"""The trips pages: browse the plans the skill wrote to your notes. Read-only."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from trip_app import trips
from trip_app.plan.load import itinerary_for_trip, missing_for_trip, notes_stamp
from trip_app.plan.stages import Stage, group_stages
from trip_app.settings import SettingsError, load_settings, save_trips_dir
from trip_app.store import Store
from trip_offers.search_links import search_links

MAX_FORM_BYTES = 4096
MAX_DEADLINES = 10
PHASES = (
    ("ongoing", "Happening now"),
    ("upcoming", "Upcoming"),
    ("undated", "Ideas without dates"),
    ("past", "Past trips"),
)

type Page = Callable[..., HTMLResponse]


def obsidian_url(path: Path) -> str:
    """A link that opens a note in the Obsidian app."""
    return "obsidian://open?path=" + quote(str(path), safe="")


def register(
    app: FastAPI,
    *,
    page: Page,
    store: Store,
    settings_path: Callable[[], Path],
    today: Callable[[], date],
) -> None:
    def trips_dir() -> tuple[Path | None, str | None]:
        try:
            folder = load_settings(settings_path()).trips_dir
        except SettingsError as exc:
            return None, str(exc)
        if folder is None:
            return None, None
        if not folder.is_dir():
            return None, f"The trips folder doesn't exist: {folder}"
        return folder, None

    def setup(request: Request, status_code: int = 200, **context: Any) -> HTMLResponse:
        try:
            current = load_settings(settings_path()).trips_dir
        except SettingsError:
            current = None
        context.setdefault("value", str(current) if current else "")
        return page(
            request, "trips_setup.html", status_code, settings_path=settings_path(), **context
        )

    @app.get("/trips", response_class=HTMLResponse)
    def trips_page(request: Request) -> HTMLResponse:
        folder, problem = trips_dir()
        if folder is None:
            return setup(request, error=problem)
        current = today()
        all_trips = trips.load_trips(folder)
        groups = [
            (label, [trip for trip in all_trips if trip.phase(current) == phase])
            for phase, label in PHASES
        ]
        for label, group in groups:
            if label == "Past trips":
                group.reverse()  # Most recent first.
        return page(
            request,
            "trips.html",
            folder=folder,
            trips=all_trips,
            groups=[(label, group) for label, group in groups if group],
            deadlines=trips.open_deadlines(
                trip for trip in all_trips if trip.phase(current) != "past"
            )[:MAX_DEADLINES],
            today=current,
        )

    @app.get("/trips/settings", response_class=HTMLResponse)
    def trips_settings(request: Request) -> HTMLResponse:
        return setup(request, changing=True)

    @app.post("/trips/settings")
    async def save_settings(request: Request) -> Response:
        body = await request.body()
        fields = (
            parse_qs(body.decode("utf-8", errors="replace")) if len(body) <= MAX_FORM_BYTES else {}
        )
        value = (fields.get("trips_dir") or [""])[-1].strip()
        folder = Path(value).expanduser() if value else None
        if folder is None or not folder.is_absolute():
            return setup(request, 400, value=value, error="Enter the full path to the folder.")
        if not folder.is_dir():
            return setup(request, 400, value=value, error=f"There is no folder at {folder}.")
        save_trips_dir(settings_path(), folder)
        return RedirectResponse("/trips", status_code=303)

    @app.get("/trips/{slug}", response_class=HTMLResponse)
    def trip_page(request: Request, slug: str) -> Response:
        return _trip(request, slug, None)

    @app.get("/trips/{slug}/-/timeline", response_class=HTMLResponse)
    def trip_timeline(request: Request, slug: str) -> Response:
        return _trip(request, slug, None, view="timeline")

    @app.get("/trips/{slug}/-/stamp")
    def trip_stamp(slug: str, seen: str = "") -> Response:
        """204 while the trip's notes are unchanged; a full reload once any of them changes."""
        folder, _ = trips_dir()
        trip = trips.find_trip(folder, slug) if folder is not None else None
        if trip is None or notes_stamp(trip.path) == seen:
            return Response(status_code=204)
        return Response(status_code=200, headers={"HX-Refresh": "true"})

    @app.get("/trips/{slug}/{note_name}", response_class=HTMLResponse)
    def trip_note(request: Request, slug: str, note_name: str) -> Response:
        return _trip(request, slug, note_name)

    def _trip(
        request: Request, slug: str, note_name: str | None, view: str = "missing"
    ) -> Response:
        folder, problem = trips_dir()
        if folder is None:
            return setup(request, error=problem)
        trip = trips.find_trip(folder, slug)
        if trip is None:
            return page(
                request,
                "error.html",
                404,
                title="Trip not found",
                message=f"There is no trip folder named “{slug}” in {folder}.",
                back="/trips",
            )
        note = trip.note(note_name) if note_name else None
        if note_name and note is None:
            return page(
                request,
                "error.html",
                404,
                title="Note not found",
                message=f"“{trip.title}” has no note named “{note_name}”.",
                back=f"/trips/{quote(trip.slug)}",
            )
        base = f"/trips/{quote(trip.slug)}"
        missing = itinerary = None
        stages: tuple[Stage, ...] = ()
        html = ""
        opens = note or trip.notes[0]
        if note is not None:
            view, here = "note", f"{base}/{quote(note.name)}"
            text = trips.read_note_text(note)
            body = trips.read_note(note)[1] if text.problem else text.body
            html = trips.render_note(trip, body, text.offset)
        elif view == "timeline":
            here = f"{base}/-/timeline"
            itinerary = itinerary_for_trip(trip)
            stages = group_stages(itinerary.days, trip.reservations)
            if itinerary.days:
                opens = trip.note(itinerary.days[0].source.note) or opens
        else:
            here = base
        if view != "note":
            # The tab's count is shown on every view, so read it on each.
            missing = missing_for_trip(trip, today())
        try:
            exchange = load_settings(settings_path()).exchange
        except SettingsError:
            exchange = None
        offers = store.offers_for_trip(trip.slug)
        return page(
            request,
            "trip.html",
            trip=trip,
            note=note,
            html=html,
            missing=missing,
            itinerary=itinerary,
            stages=stages,
            view=view,
            here=here,
            stamp=notes_stamp(trip.path),
            obsidian=obsidian_url(opens.path),
            today=today(),
            offers=offers,
            searches=search_links(trip.origin, trip.destination, trip.start, trip.end),
            exchange=exchange,
            link_targets=[],
            trip_titles={trip.slug: trip.title},
            linked={offer.id: [trip.slug] for offer in offers},
            back=base,
        )
