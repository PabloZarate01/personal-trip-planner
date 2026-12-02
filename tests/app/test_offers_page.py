from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import respx
from fastapi.testclient import TestClient

from tests.conftest import read_fixture
from trip_app.app import create_app
from trip_app.paths import DATABASE_NAME
from trip_app.store import Store
from trip_offers.sources.theflightdeal import BASE_URL, TheFlightDeal

APP_URL = "http://127.0.0.1:8765"
HTMX = {"hx-request": "true", "origin": APP_URL, "sec-fetch-site": "same-origin"}
FORM = {"content-type": "application/x-www-form-urlencoded"}


def _run_now(job: Callable[[], None]) -> None:
    job()


def _never_run(job: Callable[[], None]) -> None:
    pass


def _client(
    data_dir: Path, submit: Callable[[Callable[[], None]], object] = _run_now
) -> TestClient:
    app = create_app(data_dir=data_dir, min_interval=0.0, submit=submit)
    return TestClient(app, base_url=APP_URL)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def site() -> respx.MockRouter:
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as router:
        router.get("/robots.txt").respond(200, text="User-agent: *\nDisallow: /wp-admin/\n")
        router.get("/").respond(200, html=read_fixture("theflightdeal", "listing_page1.html"))
        router.get("/page/2/").respond(
            200, html=read_fixture("theflightdeal", "listing_page2.html")
        )
        yield router


def _fetch(client: TestClient, body: str = "source=theflightdeal&pages=2") -> str:
    response = client.post("/offers/fetch", content=body, headers={**HTMX, **FORM})
    assert response.status_code == 200
    return response.text


def test_empty_page(data_dir: Path) -> None:
    html = _client(data_dir).get("/offers").text
    assert "No offers yet" in html
    assert "Nothing fetched yet." in html
    assert 'value="theflightdeal"' in html


def test_fetch_saves_offers_and_lists_them(data_dir: Path, site: respx.MockRouter) -> None:
    client = _client(data_dir)
    response = client.post(
        "/offers/fetch", content="source=theflightdeal&pages=2", headers={**HTMX, **FORM}
    )
    assert "Found <strong>9</strong> offers" in response.text
    assert response.headers["hx-trigger"] == "offers-updated"
    assert (data_dir / DATABASE_NAME).exists()

    html = client.get("/offers").text
    assert html.count('<li class="deal" id=') == 9
    assert "View deal ↗" in html
    assert 'rel="noopener noreferrer"' in html
    assert "<strong>9</strong> offers" in html


def test_fetch_without_javascript_redirects(data_dir: Path, site: respx.MockRouter) -> None:
    response = _client(data_dir).post(
        "/offers/fetch", content="source=theflightdeal", headers=FORM, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/offers"


def test_refused_fetch_is_reported(data_dir: Path) -> None:
    with respx.mock(base_url=BASE_URL) as router:
        router.get("/robots.txt").respond(200, text="User-agent: *\nDisallow: /\n")
        html = _fetch(_client(data_dir))
    assert "refused the request" in html
    assert 'class="fetch-status refused"' in " ".join(html.split())


def test_unexpected_errors_finish_the_fetch(
    data_dir: Path, site: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: TheFlightDeal, client: object, options: object) -> list[object]:
        raise RuntimeError("parser exploded")

    monkeypatch.setattr(TheFlightDeal, "fetch", broken)
    html = _fetch(_client(data_dir))
    assert "Unexpected error: parser exploded" in html
    assert Store(data_dir / DATABASE_NAME).running_fetch() is None


def test_unknown_source(data_dir: Path) -> None:
    html = _fetch(_client(data_dir), "source=nope")
    assert "unknown source &#39;nope&#39;" in html


def test_running_fetch_polls_and_is_not_duplicated(data_dir: Path) -> None:
    client = _client(data_dir, submit=_never_run)
    first = _fetch(client, "source=theflightdeal&pages=9")
    assert 'hx-trigger="load delay:1s"' in first
    assert "5 pages" in first  # Clamped to the maximum.
    _fetch(client)
    store = Store(data_dir / DATABASE_NAME)
    assert len(store.recent_fetches()) == 1

    fetch_id = store.recent_fetches()[0].id
    response = client.get(f"/offers/fetches/{fetch_id}")
    assert "hx-trigger" not in response.headers
    assert "Fetching" in response.text


def test_finished_status_tells_the_list_to_reload(data_dir: Path, site: respx.MockRouter) -> None:
    client = _client(data_dir)
    _fetch(client)
    fetch_id = Store(data_dir / DATABASE_NAME).recent_fetches()[0].id
    response = client.get(f"/offers/fetches/{fetch_id}")
    assert response.headers["hx-trigger"] == "offers-updated"
    assert 'hx-trigger="load' not in response.text
    assert client.get("/offers/fetches/999").status_code == 404


def test_filters(data_dir: Path, site: respx.MockRouter) -> None:
    client = _client(data_dir)
    _fetch(client)
    html = client.get("/offers?destination=zzz-nowhere&max_price=abc").text
    assert "No offers match" in html
    assert 'value="zzz-nowhere"' in html
    cheap = client.get("/offers?max_price=1").text
    assert '<li class="deal" id=' not in cheap


def test_clear_deletes_saved_offers(data_dir: Path, site: respx.MockRouter) -> None:
    client = _client(data_dir)
    _fetch(client)
    response = client.post("/offers/clear", headers={"origin": APP_URL}, follow_redirects=False)
    assert response.status_code == 303
    assert Store(data_dir / DATABASE_NAME).counts() == (0, 0)
    assert "No offers yet" in client.get("/offers").text


def test_fetches_left_running_are_marked_interrupted(data_dir: Path) -> None:
    store = Store(data_dir / DATABASE_NAME)
    store.start_fetch("theflightdeal", 1)
    html = _client(data_dir).get("/offers").text
    assert "Interrupted" in html
    assert store.running_fetch() is None


def test_manual_offers_show_without_a_deal_button(data_dir: Path) -> None:
    from trip_offers.sources.manual import default_path

    default_path().parent.mkdir(parents=True, exist_ok=True)
    default_path().write_text(read_fixture("manual", "offers.toml"), encoding="utf-8")
    client = _client(data_dir)
    assert "Found <strong>3</strong> offers" in _fetch(client, "source=manual")
    html = client.get("/offers?destination=Tokio").text
    assert html.count('<li class="deal" id=') == 3  # NRT, "Tokyo" and HND are all Tokyo.
    narita = client.get("/offers?destination=Narita").text
    assert narita.count('<li class="deal" id=') == 2  # NRT, and "Tokyo" (may be Narita).
    assert html.count("View deal") == 1  # Only the offer with a link gets the button.
    assert 'href="https://www.example.com/gdl-nrt"' in html
