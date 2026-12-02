from __future__ import annotations

import tomllib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from trip_app.offers_page import date_range, parse_day, parse_days, parse_rates
from trip_app.settings import (
    SettingsError,
    load_settings,
    save_exchange,
    save_trips_dir,
)
from trip_offers.models import DateRange
from trip_offers.money import ExchangeRates
from trip_offers.search_links import place_code, search_links

APR_22, APR_28 = date(2027, 4, 22), date(2027, 4, 28)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("GDL", "GDL"),
        ("Guadalajara (GDL)", "GDL"),
        ("Tokio, Japón", "TYO"),
        ("Narita", "NRT"),
        ("Japan", None),  # A country is too broad for a search.
        ("Jalisco", None),
        ("Atlantis", None),
        (None, None),
    ],
)
def test_place_code(text: str | None, code: str | None) -> None:
    assert place_code(text) == code


def test_round_trip_links() -> None:
    links = {link.site: link.url for link in search_links("GDL", "Tokio", APR_22, APR_28)}
    assert links == {
        "KAYAK": "https://www.kayak.com.mx/flights/GDL-TYO/2027-04-22/2027-04-28",
        "Skyscanner": "https://www.skyscanner.com.mx/transporte/vuelos/gdl/tyoa/270422/270428/",
        "Despegar": (
            "https://www.despegar.com.mx/shop/flights/results/roundtrip/GDL/TYO/"
            "2027-04-22/2027-04-28/1/0/0"
        ),
    }


def test_one_way_links() -> None:
    links = {link.site: link.url for link in search_links("NRT", "GDL", APR_28)}
    assert links["KAYAK"] == "https://www.kayak.com.mx/flights/NRT-GDL/2027-04-28"
    assert links["Despegar"].endswith("/oneway/NRT/GDL/2027-04-28/1/0/0")


@pytest.mark.parametrize(
    ("origin", "destination", "depart", "back"),
    [
        ("Japan", "GDL", APR_22, APR_28),
        ("GDL", "Tokio", None, APR_28),
        ("GDL", "Tokio", APR_28, APR_22),
    ],
)
def test_no_links_when_something_is_missing(
    origin: str, destination: str, depart: date | None, back: date | None
) -> None:
    assert search_links(origin, destination, depart, back) == []


def test_form_parsing() -> None:
    assert parse_day("2027-04-22") == APR_22
    assert parse_day("22/04/2027") is None
    assert parse_day("") is None
    assert parse_days("7") == 7
    assert parse_days("0") is None
    assert parse_days("x") is None
    assert date_range(APR_22, APR_28) == DateRange(APR_22, APR_28)
    assert date_range(APR_28, APR_22) == DateRange(APR_22, APR_28)
    assert date_range(APR_22, None) == DateRange(APR_22, APR_22)
    assert date_range(None, None) is None
    assert parse_rates("usd=18.6; EUR = 20.1") == {"USD": Decimal("18.6"), "EUR": Decimal("20.1")}
    with pytest.raises(SettingsError, match="CODE=number"):
        parse_rates("18.6")
    with pytest.raises(SettingsError, match="positive"):
        parse_rates("USD=0")


def test_currency_settings_round_trip_and_keep_trips_dir(tmp_path: Path) -> None:
    path = tmp_path / "app.toml"
    save_trips_dir(path, tmp_path / "trips")
    exchange = ExchangeRates("MXN", {"USD": Decimal("18.6")}, as_of=date(2026, 11, 16))
    save_exchange(path, exchange)

    settings = load_settings(path)
    assert settings.trips_dir == tmp_path / "trips"
    assert settings.exchange == exchange
    assert tomllib.loads(path.read_text(encoding="utf-8"))["currency"]["rates"] == {"USD": 18.6}

    save_trips_dir(path, tmp_path / "other")  # Changing the folder keeps the currency.
    assert load_settings(path).exchange == exchange
    save_exchange(path, None)
    assert load_settings(path) == load_settings(path).__class__(trips_dir=tmp_path / "other")


@pytest.mark.parametrize(
    "body",
    [
        '[currency]\nshow_in = "pesos"\n',
        '[currency]\nshow_in = "MXN"\nrates = { USD = -1 }\n',
        '[currency]\nshow_in = "MXN"\nas_of = "yesterday"\n',
    ],
)
def test_invalid_currency_settings(tmp_path: Path, body: str) -> None:
    path = tmp_path / "app.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(SettingsError, match=r"\[currency\]"):
        load_settings(path)


def test_tailnet_hosts_are_kept_when_other_settings_change(tmp_path: Path) -> None:
    path = tmp_path / "app.toml"
    path.write_text(
        '[web]\ntailnet_hosts = ["My-Mac.example-tailnet.ts.net.", '
        '"my-mac.example-tailnet.ts.net"]\n',
        encoding="utf-8",
    )
    assert load_settings(path).tailnet_hosts == ("my-mac.example-tailnet.ts.net",)
    save_trips_dir(path, tmp_path / "trips")
    save_exchange(path, ExchangeRates("MXN", {"USD": Decimal("18.6")}))
    settings = load_settings(path)
    assert settings.tailnet_hosts == ("my-mac.example-tailnet.ts.net",)
    assert settings.trips_dir == tmp_path / "trips"


@pytest.mark.parametrize(
    "body",
    [
        '[web]\ntailnet_hosts = ["evil.example"]\n',  # Not a Tailscale name.
        '[web]\ntailnet_hosts = ["*.ts.net"]\n',
        '[web]\ntailnet_hosts = ["ts.net"]\n',
        '[web]\ntailnet_hosts = "my-mac.example-tailnet.ts.net"\n',  # Not a list.
        "[web]\ntailnet_hosts = [1]\n",
    ],
)
def test_invalid_tailnet_hosts(tmp_path: Path, body: str) -> None:
    path = tmp_path / "app.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(SettingsError, match=r"\[web\]"):
        load_settings(path)
