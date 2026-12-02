from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tests.conftest import FIXTURES
from trip_app import trips

TRIPS = FIXTURES / "trips"
TODAY = date(2027, 3, 1)


def _by_slug() -> dict[str, trips.Trip]:
    return {trip.slug: trip for trip in trips.load_trips(TRIPS)}


def test_lists_trip_folders_only() -> None:
    assert [trip.slug for trip in trips.load_trips(TRIPS)] == [
        "2026-03-oaxaca",
        "2027-04-lisbon",
        "2027-10-kyoto",
        "2027-06-broken",
        "someday-patagonia",
    ]


def test_reads_summary_frontmatter() -> None:
    lisbon = _by_slug()["2027-04-lisbon"]
    assert lisbon.title == "Lisbon in spring"
    assert lisbon.destination == "Lisbon, Portugal"
    assert (lisbon.start, lisbon.end, lisbon.days) == (date(2027, 4, 22), date(2027, 4, 29), 8)
    assert lisbon.status == "booked"
    assert lisbon.travelers == 2
    assert (lisbon.budget_total, lisbon.currency) == (Decimal(2400), "EUR")
    assert [note.label for note in lisbon.notes] == [
        "Summary",
        "Itinerary",
        "Reservations",
        "Budget",
        "Logistics",
    ]
    assert lisbon.warnings == ()


def test_lenient_values() -> None:
    kyoto = _by_slug()["2027-10-kyoto"]
    assert kyoto.status == "planning"  # Case is normalized.
    assert kyoto.budget_total == Decimal(350000)  # "350,000" as a string.


def test_falls_back_to_folder_name() -> None:
    patagonia = _by_slug()["someday-patagonia"]
    assert patagonia.title == "Someday Patagonia"
    assert patagonia.start is None
    assert patagonia.phase(TODAY) == "undated"
    assert "No 00-summary.md" in patagonia.warnings[0]


def test_reports_broken_frontmatter() -> None:
    broken = _by_slug()["2027-06-broken"]
    assert broken.title == "Broken"
    assert broken.start is None
    assert "not valid YAML" in broken.warnings[0]


def test_phases() -> None:
    by_slug = _by_slug()
    assert by_slug["2026-03-oaxaca"].phase(TODAY) == "past"
    assert by_slug["2027-04-lisbon"].phase(TODAY) == "upcoming"
    assert by_slug["2027-04-lisbon"].phase(date(2027, 4, 25)) == "ongoing"


def test_reservations_table() -> None:
    lisbon = _by_slug()["2027-04-lisbon"]
    assert [(r.item, r.status, r.deadline, r.open) for r in lisbon.reservations] == [
        ("Flights MEX–LIS", "booked", date(2026, 12, 1), False),
        ("Hotel in Alfama", "free cancellation until", date(2027, 4, 8), True),
        ("Belém Tower tickets", "pending", date(2027, 3, 5), True),
        ("Restaurant", "pending", None, True),
    ]


def test_open_deadlines_are_sorted_and_skip_closed() -> None:
    deadlines = trips.open_deadlines(trips.load_trips(TRIPS))
    assert [(d.day, d.reservation.item) for d in deadlines] == [
        (date(2027, 2, 20), "Ryokan in Arashiyama"),
        (date(2027, 3, 5), "Belém Tower tickets"),
        (date(2027, 4, 8), "Hotel in Alfama"),
        (date(2027, 9, 1), "JR Pass"),
    ]


def test_render_escapes_html_and_links_notes() -> None:
    lisbon = _by_slug()["2027-04-lisbon"]
    _, body = trips.read_note(lisbon.notes[0])
    html = trips.render_note(lisbon, body)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert '<a href="/trips/2027-04-lisbon/itinerary">itinerary</a>' in html
    assert '<a href="/trips/2027-04-lisbon/reservations">what to book</a>' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html


def test_render_tasks_tables_and_unknown_wikilinks() -> None:
    lisbon = _by_slug()["2027-04-lisbon"]
    html = trips.render_note(lisbon, "- [x] done\n- [ ] todo\n\nSee [[missing note]].\n")
    assert 'type="checkbox"' in html
    assert "See missing note." in html
    assert "<a" not in html


@pytest.mark.parametrize("slug", ["", "..", ".trash", "../trips", "a/b", "no-notes", "nope"])
def test_find_trip_refuses_anything_but_trip_folders(slug: str) -> None:
    assert trips.find_trip(TRIPS, slug) is None


def test_find_trip_ignores_symlinks_out_of_the_folder(tmp_path: Path) -> None:
    root = tmp_path / "trips"
    root.mkdir()
    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "00-summary.md").write_text("secret", encoding="utf-8")
    (root / "link").symlink_to(outside, target_is_directory=True)
    assert trips.find_trip(root, "link") is None
    assert trips.load_trips(root) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("no frontmatter", ({}, "no frontmatter", None)),
        ("---\na: 1\n---\nbody", ({"a": 1}, "body", None)),
        ("---\n- a\n---\nbody", ({}, "body", "frontmatter is not a set of fields")),
        ("---\na: 1\nbody", ({}, "---\na: 1\nbody", "frontmatter is not closed with ---")),
    ],
)
def test_split_frontmatter(text: str, expected: tuple[object, ...]) -> None:
    assert trips.split_frontmatter(text) == expected
