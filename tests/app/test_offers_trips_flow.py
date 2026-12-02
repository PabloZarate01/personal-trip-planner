"""Offers page with date filters, currency, search links and links to trips."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
import respx
from fastapi.testclient import TestClient

from tests.conftest import read_fixture
from trip_app.app import create_app
from trip_app.paths import DATABASE_NAME
from trip_app.settings import load_settings, save_trips_dir
from trip_app.store import Store
from trip_offers.sources.manual import default_path
from trip_offers.sources.theflightdeal import BASE_URL

APP_URL = "http://127.0.0.1:8765"
FORM = {"content-type": "application/x-www-form-urlencoded", "origin": APP_URL}
HTMX = {**FORM, "hx-request": "true", "sec-fetch-site": "same-origin"}
TODAY = date(2027, 3, 1)
TOKYO_DATES = (
    "depart_from=2027-04-22&depart_to=2027-04-22&return_from=2027-04-28&return_to=2027-04-28"
)


def _run_now(job: Callable[[], None]) -> None:
    job()


@pytest.fixture
def setup(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    """An app with a trips folder holding one trip, and the manual offers fixture."""
    trips_dir = tmp_path / "vault" / "trips"
    (trips_dir / "2027-04-tokyo").mkdir(parents=True)
    (trips_dir / "2027-04-tokyo" / "00-summary.md").write_text(
        "---\ntitle: Tokyo 2027\nstatus: planning\norigin: Guadalajara (GDL)\n"
        "destination: Tokyo, Japan\nstart: 2027-04-22\nend: 2027-04-28\n---\nPlan.\n",
        encoding="utf-8",
    )
    settings = tmp_path / "config" / "app.toml"
    save_trips_dir(settings, trips_dir)
    default_path().parent.mkdir(parents=True, exist_ok=True)
    default_path().write_text(read_fixture("manual", "offers.toml"), encoding="utf-8")
    data_dir = tmp_path / "data"
    app = create_app(
        app_config=settings,
        data_dir=data_dir,
        min_interval=0.0,
        today=lambda: TODAY,
        submit=_run_now,
    )
    client = TestClient(app, base_url=APP_URL)
    client.post("/offers/fetch", content="source=manual", headers=HTMX)
    return client, settings, data_dir


def _deals(html: str) -> int:
    return len(re.findall(r'<li class="deal" id="deal-\d+">', html))


def test_date_and_duration_filters(setup: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = setup
    html = client.get(f"/offers?origin=GDL&destination=Tokio&{TOKYO_DATES}").text
    assert _deals(html) == 2  # The exact-dates offer and the flexible one.
    assert 'value="2027-04-22"' in html
    assert "Depart Apr 22, 2027" in html
    assert "Return Apr 27 – 30, 2027" in html
    main_list = lambda query: client.get(f"/offers?{query}").text.partition(  # noqa: E731
        "Dates not confirmed"
    )[0]
    assert _deals(main_list("max_days=5")) == 1  # The flexible offer can last 5 to 11 days.
    assert _deals(main_list("max_days=4")) == 0
    # MEX -> HND has no return date, so a duration filter can't confirm it.
    one_way = client.get("/offers?origin=MEX&min_days=3").text
    assert "Dates not confirmed" in one_way


def test_undated_offers_are_set_apart(setup: tuple[TestClient, Path, Path], tmp_path: Path) -> None:
    client, _, _ = setup
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as router:
        router.get("/robots.txt").respond(200, text="User-agent: *\nDisallow: /wp-admin/\n")
        router.get("/").respond(200, html=read_fixture("theflightdeal", "listing_page1.html"))
        client.post("/offers/fetch", content="source=theflightdeal", headers=HTMX)
    html = client.get(f"/offers?scope=all&{TOKYO_DATES}").text
    main, _, rest = html.partition("Dates not confirmed")
    assert _deals(main) == 2
    assert _deals(rest) == 6  # 5 from The Flight Deal (no dates) and MEX -> HND (no return).


def test_search_links_follow_the_filters(setup: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = setup
    html = client.get(f"/offers?origin=GDL&destination=Tokio&{TOKYO_DATES}").text
    assert "https://www.kayak.com.mx/flights/GDL-TYO/2027-04-22/2027-04-28" in html
    assert "Search these dates by hand" in html
    assert "Search these dates by hand" not in client.get("/offers?destination=Japan").text


def test_currency_conversion(setup: tuple[TestClient, Path, Path]) -> None:
    client, settings, _ = setup
    assert "≈" not in client.get("/offers").text
    response = client.post(
        "/settings/currency",
        content="show_in=mxn&rates=&as_of=2026-11-16",
        headers=FORM,
        follow_redirects=False,
    )
    assert response.status_code == 303
    exchange = load_settings(settings).exchange
    assert exchange is not None
    assert str(exchange.rates["USD"]) == "18.6"  # The default for MXN.
    assert load_settings(settings).trips_dir is not None  # Other settings kept.
    html = client.get("/offers?destination=Tokio").text
    assert "≈ MX$22,506 MXN" in html  # 1,210 USD at 18.6.
    assert "rate checked Nov 16, 2026" in html

    bad = client.post("/settings/currency", content="show_in=MXN&rates=USD%3Dx", headers=FORM)
    assert bad.status_code == 400
    client.post("/settings/currency", content="show_in=", headers=FORM)
    assert load_settings(settings).exchange is None


def test_link_offer_to_trip_and_see_it_there(setup: tuple[TestClient, Path, Path]) -> None:
    client, _, data_dir = setup
    html = client.get("/offers?destination=Narita").text
    assert '<option value="2027-04-tokyo">Tokyo 2027</option>' in html
    offer_id = int(re.findall(r'id="deal-(\d+)"', html)[0])

    response = client.post(f"/offers/{offer_id}/link", content="trip=2027-04-tokyo", headers=HTMX)
    assert response.status_code == 200
    assert response.text.lstrip().startswith(f'<li class="deal" id="deal-{offer_id}">')
    assert 'href="/trips/2027-04-tokyo">Tokyo 2027</a>' in response.text

    trip = client.get("/trips/2027-04-tokyo").text
    assert "Guadalajara (GDL) → Tokyo, Japan" in trip
    assert f'id="deal-{offer_id}"' in trip
    assert "https://www.skyscanner.com.mx/transporte/vuelos/gdl/tyoa/270422/270428/" in trip

    unlinked = client.post(
        f"/offers/{offer_id}/unlink",
        content="trip=2027-04-tokyo&back=/trips/2027-04-tokyo",
        headers=FORM,
        follow_redirects=False,
    )
    assert unlinked.headers["location"] == "/trips/2027-04-tokyo"
    assert Store(data_dir / DATABASE_NAME).offers_for_trip("2027-04-tokyo") == []
    assert "No offers linked yet" in client.get("/trips/2027-04-tokyo").text


def test_linking_rejects_unknown_trips_and_offers(setup: tuple[TestClient, Path, Path]) -> None:
    client, _, _ = setup
    assert client.post("/offers/1/link", content="trip=../etc", headers=FORM).status_code == 400
    assert (
        client.post("/offers/999/link", content="trip=2027-04-tokyo", headers=FORM).status_code
        == 404
    )
    redirect = client.post(
        "/offers/1/link",
        content="trip=2027-04-tokyo&back=https://evil.example",
        headers=FORM,
        follow_redirects=False,
    )
    assert redirect.headers["location"] == "/offers"  # Only same-site paths.
