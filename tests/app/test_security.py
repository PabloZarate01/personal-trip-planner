from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trip_app.app import create_app

BASE_URL = "http://127.0.0.1:8765"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = create_app(calendar_config=tmp_path / "calendar.toml", min_interval=0.0)
    return TestClient(app, base_url=BASE_URL)


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765", "localhost"])
def test_loopback_hosts_are_served(client: TestClient, host: str) -> None:
    assert client.get("/calendar", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example:8765", "192.168.1.10:8765", "", "[bad"])
def test_other_hosts_are_refused(client: TestClient, host: str) -> None:
    """A DNS name rebound to 127.0.0.1 still sends its own Host header."""
    response = client.get("/calendar", headers={"host": host})
    assert response.status_code == 400


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "http://localhost:3000"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site", "origin": BASE_URL},
    ],
)
def test_cross_site_writes_are_refused(
    client: TestClient, tmp_path: Path, headers: dict[str, str]
) -> None:
    response = client.post("/calendar/init", headers=headers, follow_redirects=False)
    assert response.status_code == 403
    assert not (tmp_path / "calendar.toml").exists()


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": BASE_URL, "sec-fetch-site": "same-origin"},
        {},  # curl and other local programs send neither header.
    ],
)
def test_same_origin_writes_are_allowed(client: TestClient, headers: dict[str, str]) -> None:
    response = client.post("/calendar/init", headers=headers, follow_redirects=False)
    assert response.status_code == 303


def test_cross_site_reads_are_allowed(client: TestClient) -> None:
    """Reads change nothing; a link from elsewhere may open the app."""
    response = client.get("/calendar", headers={"sec-fetch-site": "cross-site"})
    assert response.status_code == 200


# Tailscale

TAILNET = "my-mac.example-tailnet.ts.net"


@pytest.fixture
def tailnet_client(tmp_path: Path) -> TestClient:
    settings = tmp_path / "app.toml"
    settings.write_text(f'[web]\ntailnet_hosts = ["{TAILNET.upper()}"]\n', encoding="utf-8")
    app = create_app(
        calendar_config=tmp_path / "calendar.toml", app_config=settings, min_interval=0.0
    )
    return TestClient(app, base_url=f"https://{TAILNET}")


def test_listed_tailnet_name_is_served(tailnet_client: TestClient) -> None:
    response = tailnet_client.get("/calendar")
    assert response.status_code == 200
    # Root-relative assets, so an https page behind `tailscale serve` can load them.
    assert '<link rel="stylesheet" href="/static/app.css?v=' in response.text
    assert tailnet_client.get("/calendar", headers={"host": "127.0.0.1:8765"}).status_code == 200


@pytest.mark.parametrize("host", ["other-mac.example-tailnet.ts.net", "evil.example"])
def test_unlisted_names_are_still_refused(tailnet_client: TestClient, host: str) -> None:
    assert tailnet_client.get("/calendar", headers={"host": host}).status_code == 400


def test_tailnet_writes_need_the_same_origin(tailnet_client: TestClient) -> None:
    same = {"origin": f"https://{TAILNET}", "sec-fetch-site": "same-origin"}
    assert (
        tailnet_client.post("/calendar/init", headers=same, follow_redirects=False).status_code
        == 303
    )
    cross = {"origin": "https://evil.example", "sec-fetch-site": "cross-site"}
    assert tailnet_client.post("/calendar/init", headers=cross).status_code == 403
