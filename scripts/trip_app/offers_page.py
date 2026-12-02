"""The offers page: fetch deals in the background, then browse, convert and link them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from trip_app import trips
from trip_app.jobs import FetchRunner
from trip_app.settings import (
    Settings,
    SettingsError,
    currency_code,
    load_settings,
    rate_value,
    save_exchange,
)
from trip_app.store import OfferQuery, SavedOffer, Scope, Sort, Store
from trip_offers.cli import MAX_PAGES
from trip_offers.filters import OfferFilter
from trip_offers.models import DateRange
from trip_offers.money import ExchangeRates
from trip_offers.search_links import search_links
from trip_offers.sources import SOURCES

MAX_FORM_BYTES = 4096
RECENT_FETCHES = 8
DEFAULT_RATES = {"MXN": {"USD": Decimal("18.6")}}  # Suggested when someone picks MXN.

type Page = Callable[..., HTMLResponse]


# Parsing form values (pure)


def parse_price(text: str | None) -> Decimal | None:
    """Parse the max-price box leniently: blank or invalid means no limit."""
    if not text or not text.strip():
        return None
    try:
        price = Decimal(text.strip())
    except InvalidOperation:
        return None
    return price if price.is_finite() and price >= 0 else None


def parse_day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text.strip()) if text and text.strip() else None
    except ValueError:
        return None


def parse_days(text: str | None) -> int | None:
    try:
        days = int(text.strip()) if text and text.strip() else None
    except ValueError:
        return None
    return days if days is not None and days >= 1 else None


def date_range(first: date | None, last: date | None) -> DateRange | None:
    """A range from two optional ends; one end alone means that single day."""
    first = first or last
    last = last or first
    if first is None or last is None:
        return None
    return DateRange(min(first, last), max(first, last))


def parse_rates(text: str) -> dict[str, Decimal]:
    """``USD=18.6, EUR=20.1`` -> {"USD": 18.6, "EUR": 20.1}. Raises ``SettingsError``."""
    rates: dict[str, Decimal] = {}
    for part in text.replace(";", ",").split(","):
        if not part.strip():
            continue
        code, sep, value = part.partition("=")
        if not sep:
            raise SettingsError(f"write rates as CODE=number, like USD=18.6 (got {part.strip()!r})")
        rates[currency_code(code)] = rate_value(value)
    return rates


@dataclass(frozen=True, slots=True)
class LinkTarget:
    slug: str
    title: str


def _is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


async def _form(request: Request) -> dict[str, str]:
    """Read a small urlencoded form without pulling in a multipart parser."""
    body = await request.body()
    if len(body) > MAX_FORM_BYTES:
        return {}
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {key: values[-1] for key, values in fields.items()}


def register(
    app: FastAPI,
    *,
    page: Page,
    store: Store,
    runner: FetchRunner,
    settings_path: Callable[[], Path],
    today: Callable[[], date],
) -> None:
    def settings() -> Settings:
        try:
            return load_settings(settings_path())
        except SettingsError:
            return Settings()

    def link_targets(current: Settings) -> list[LinkTarget]:
        """Trips an offer can be linked to: everything not in the past."""
        folder = current.trips_dir
        if folder is None or not folder.is_dir():
            return []
        return [
            LinkTarget(trip.slug, trip.title)
            for trip in trips.load_trips(folder)
            if trip.phase(today()) != "past" and trip.status != "cancelled"
        ]

    def deal_context(offers: list[SavedOffer], current: Settings) -> dict[str, Any]:
        targets = link_targets(current)
        titles = {target.slug: target.title for target in targets}
        linked = store.trips_by_offer(offer.id for offer in offers)
        return {
            "exchange": current.exchange,
            "link_targets": targets,
            "trip_titles": titles,
            "linked": linked,
        }

    def status(request: Request, **context: Any) -> HTMLResponse:
        response = page(request, "_fetch_status.html", **context)
        fetch = context.get("fetch")
        if fetch is not None and not fetch.running:
            response.headers["HX-Trigger"] = "offers-updated"
        return response

    @app.get("/offers", response_class=HTMLResponse)
    def offers_page(
        request: Request,
        origin: Annotated[str, Query(max_length=80)] = "",
        destination: Annotated[str, Query(max_length=80)] = "",
        max_price: Annotated[str, Query(max_length=20)] = "",
        depart_from: Annotated[str, Query(max_length=10)] = "",
        depart_to: Annotated[str, Query(max_length=10)] = "",
        return_from: Annotated[str, Query(max_length=10)] = "",
        return_to: Annotated[str, Query(max_length=10)] = "",
        min_days: Annotated[str, Query(max_length=4)] = "",
        max_days: Annotated[str, Query(max_length=4)] = "",
        scope: Scope = "latest",
        sort: Sort = "price",
    ) -> HTMLResponse:
        origin, destination = origin.strip(), destination.strip()
        depart = date_range(parse_day(depart_from), parse_day(depart_to))
        back = date_range(parse_day(return_from), parse_day(return_to))
        offer_filter = OfferFilter(
            origin=origin or None,
            destination=destination or None,
            max_price=parse_price(max_price),
            depart_between=depart,
            return_between=back,
            min_days=parse_days(min_days),
            max_days=parse_days(max_days),
        )
        matched, unconfirmed = store.query_offers_split(
            OfferQuery(filter=offer_filter, scope=scope, sort=sort)
        )
        current = settings()
        recent = store.recent_fetches(RECENT_FETCHES)
        saved_offers, fetch_count = store.counts()
        values = {
            "origin": origin,
            "destination": destination,
            "max_price": max_price.strip(),
            "depart_from": depart.start.isoformat() if depart else "",
            "depart_to": depart.end.isoformat() if depart else "",
            "return_from": back.start.isoformat() if back else "",
            "return_to": back.end.isoformat() if back else "",
            "min_days": str(offer_filter.min_days or ""),
            "max_days": str(offer_filter.max_days or ""),
            "scope": scope,
            "sort": sort,
        }
        return page(
            request,
            "offers.html",
            sources=SOURCES,
            max_pages=MAX_PAGES,
            fetch=store.running_fetch() or (recent[0] if recent else None),
            recent=recent,
            offers=matched,
            unconfirmed=unconfirmed,
            has_date_filters=offer_filter.has_date_filters,
            saved_offers=saved_offers,
            fetch_count=fetch_count,
            searches=search_links(
                origin, destination, depart.start if depart else None, back.start if back else None
            ),
            query=urlencode(values),
            **values,
            **deal_context(matched + unconfirmed, current),
        )

    @app.post("/offers/fetch")
    async def start_fetch(request: Request) -> Response:
        form = await _form(request)
        try:
            pages = int(form.get("pages", "1"))
        except ValueError:
            pages = 1
        pages = min(max(pages, 1), MAX_PAGES)
        try:
            fetch = runner.start(
                form.get("source", ""), pages, use_cache=form.get("refresh") != "1"
            )
        except KeyError as exc:
            if not _is_htmx(request):
                return RedirectResponse("/offers", status_code=303)
            return status(request, fetch=None, error=exc.args[0])
        if not _is_htmx(request):
            return RedirectResponse("/offers", status_code=303)
        return status(request, fetch=store.get_fetch(fetch.id))

    @app.get("/offers/fetches/{fetch_id}", response_class=HTMLResponse)
    def fetch_status(request: Request, fetch_id: int) -> HTMLResponse:
        fetch = store.get_fetch(fetch_id)
        if fetch is None:
            return page(request, "_fetch_status.html", 404, fetch=None, error="Fetch not found.")
        return status(request, fetch=fetch)

    async def _change_link(request: Request, offer_id: int, *, link: bool) -> Response:
        form = await _form(request)
        slug = form.get("trip", "")
        current = settings()
        folder = current.trips_dir
        known = folder is not None and folder.is_dir() and trips.find_trip(folder, slug) is not None
        if link and not known:
            return page(
                request, "error.html", 400, title="Unknown trip", message=slug, back="/offers"
            )
        if link:
            if not store.link_offer(slug, offer_id):
                return page(
                    request, "error.html", 404, title="Offer not found", message="", back="/offers"
                )
        else:
            store.unlink_offer(slug, offer_id)
        back_to = form.get("back") or "/offers"
        if not back_to.startswith("/"):
            back_to = "/offers"
        if not _is_htmx(request):
            return RedirectResponse(back_to, status_code=303)
        saved = store.get_offer(offer_id)
        if saved is None:
            return Response(status_code=204)
        return page(request, "_deal.html", saved=saved, **deal_context([saved], current))

    @app.post("/offers/{offer_id}/link")
    async def link_offer(request: Request, offer_id: int) -> Response:
        return await _change_link(request, offer_id, link=True)

    @app.post("/offers/{offer_id}/unlink")
    async def unlink_offer(request: Request, offer_id: int) -> Response:
        return await _change_link(request, offer_id, link=False)

    @app.post("/settings/currency")
    async def save_currency(request: Request) -> Response:
        form = await _form(request)
        show_in = form.get("show_in", "").strip()
        if not show_in:
            save_exchange(settings_path(), None)
            return RedirectResponse("/offers", status_code=303)
        try:
            target = currency_code(show_in)
            rates_text = form.get("rates", "").strip()
            rates = parse_rates(rates_text) if rates_text else dict(DEFAULT_RATES.get(target, {}))
        except SettingsError as exc:
            return page(
                request,
                "error.html",
                400,
                title="Check the currency settings",
                message=str(exc),
                back="/offers",
            )
        as_of = parse_day(form.get("as_of")) or today()
        save_exchange(settings_path(), ExchangeRates(target, rates, as_of))
        return RedirectResponse("/offers", status_code=303)

    @app.post("/offers/clear")
    def clear_offers() -> RedirectResponse:
        store.clear()
        return RedirectResponse("/offers", status_code=303)
