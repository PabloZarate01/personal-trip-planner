from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from tests.conftest import read_fixture
from trip_offers.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from trip_offers.filters import OfferFilter
from trip_offers.models import DateRange, Fare, Offer
from trip_offers.sources.manual import (
    ManualOffers,
    ManualOffersError,
    default_path,
    example_file,
    parse_manual_offers,
)

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def _parse(text: str) -> list[Offer]:
    return parse_manual_offers(text, fetched_at=NOW)


def test_parses_the_fixture() -> None:
    first, flexible, one_way = _parse(read_fixture("manual", "offers.toml"))
    assert first.url == "manual:gdl-nrt-2027-04-22-2027-04-28-example-air"
    assert first.title == "Example Air GDL – NRT"
    assert first.fares == (Fare(Decimal(24500), "MXN", "Economy"),)
    assert first.depart_window == DateRange(date(2027, 4, 22), date(2027, 4, 22))
    assert first.trip_type == "roundtrip"
    assert first.published_on == date(2026, 11, 16)
    assert first.view_url == "https://www.example.com/gdl-nrt"
    assert first.source == "manual"

    assert flexible.url == "manual:gdl-tyo-flexible"
    assert flexible.lowest_fare == Fare(Decimal(1210), "USD", "Basic")
    assert flexible.fares[1].amount == Decimal(1380)
    assert flexible.return_window == DateRange(date(2027, 4, 27), date(2027, 4, 30))

    assert one_way.trip_type == "one-way"
    assert one_way.return_window is None
    assert one_way.view_url is None  # No link: the app shows no "View deal" button.


def test_manual_offers_pass_the_trip_filters() -> None:
    offers = _parse(read_fixture("manual", "offers.toml"))
    tokio = OfferFilter(
        origin="Guadalajara",
        destination="Tokio",
        depart_between=DateRange(date(2027, 4, 22), date(2027, 4, 22)),
        return_between=DateRange(date(2027, 4, 28), date(2027, 4, 28)),
        min_days=7,
        max_days=7,
    )
    assert [offer.url for offer in tokio.apply(offers)] == [
        "manual:gdl-nrt-2027-04-22-2027-04-28-example-air",
        "manual:gdl-tyo-flexible",
    ]


def test_empty_file_has_no_offers() -> None:
    assert _parse("") == []
    assert _parse(example_file()) == []  # The example's offers are all commented out.


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('destination = "NRT"\nprice = 1\ncurrency = "MXN"', "origin is required"),
        ('origin = "GDL"\ndestination = "NRT"\ncurrency = "MXN"', "price is required"),
        ('origin = "GDL"\ndestination = "NRT"\nprice = -1\ncurrency = "MXN"', "zero or more"),
        ('origin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "pesos"', "three-letter"),
        ('origin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "MXN"\nprise = 2', "'prise'"),
        (
            'origin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "MXN"\n'
            "depart = 2027-04-28\nreturn = 2027-04-22",
            "return is before depart",
        ),
        (
            'origin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "MXN"\ndepart = "soon"',
            "depart must be a date",
        ),
        (
            'origin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "MXN"\nlink = "ftp://x"',
            "link must start",
        ),
        (
            'origin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "MXN"\n'
            "fares = [{ price = 2 }]",
            "either price or fares",
        ),
    ],
)
def test_invalid_entries_name_the_problem(body: str, message: str) -> None:
    with pytest.raises(ManualOffersError, match=message) as error:
        _parse(f"[[offers]]\n{body}\n")
    assert "offer #1" in str(error.value)


def test_duplicate_ids_are_rejected() -> None:
    entry = '[[offers]]\norigin = "GDL"\ndestination = "NRT"\nprice = 1\ncurrency = "MXN"\n'
    with pytest.raises(ManualOffersError, match="used twice"):
        _parse(entry * 2)


def test_invalid_toml() -> None:
    with pytest.raises(ManualOffersError, match="not valid TOML"):
        _parse("[[offers]\n")


def test_fetch_reads_the_default_path(tmp_path: Path) -> None:
    assert default_path() == tmp_path / "config" / "offers.toml"
    with pytest.raises(ManualOffersError, match="manual init"):
        ManualOffers().fetch(None, None)  # type: ignore[arg-type]
    default_path().parent.mkdir(parents=True)
    default_path().write_text(read_fixture("manual", "offers.toml"), encoding="utf-8")
    assert len(ManualOffers().fetch(None, None)) == 3  # type: ignore[arg-type]


def test_cli_init_path_and_fetch(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["fetch", "manual"]) == EXIT_ERROR
    assert "manual init" in capsys.readouterr().err

    assert main(["manual", "init"]) == EXIT_OK
    assert default_path().read_text(encoding="utf-8") == example_file()
    assert main(["manual", "init"]) == EXIT_USAGE  # Never overwrites without --force.
    capsys.readouterr()

    assert main(["manual", "path"]) == EXIT_OK
    assert capsys.readouterr().out.strip() == str(default_path())

    default_path().write_text(read_fixture("manual", "offers.toml"), encoding="utf-8")
    assert main(["fetch", "manual", "--to", "Japón", "--format", "json"]) == EXIT_OK
    assert '"manual:gdl-tyo-flexible"' in capsys.readouterr().out
