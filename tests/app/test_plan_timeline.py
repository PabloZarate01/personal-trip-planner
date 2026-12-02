"""The itinerary parser and the Timeline view, with the synthetic Tokyo notes."""

from __future__ import annotations

import re
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FIXTURES
from trip_app.app import create_app
from trip_app.plan.itinerary import parse_day_heading, parse_itinerary
from trip_app.plan.load import itinerary_for_trip, missing_for_trip
from trip_app.plan.sections import NoteBody, parse_sections
from trip_app.settings import save_trips_dir
from trip_app.trips import find_trip, read_note_text

PLAN = FIXTURES / "plan"
START, END = date(2027, 4, 17), date(2027, 4, 30)  # A Saturday to a Friday.
APP_URL = "http://127.0.0.1:8765"


def _note(name: str) -> NoteBody:
    trip = find_trip(PLAN, "2027-04-tokyo")
    assert trip is not None
    text = read_note_text(trip.note(name))  # type: ignore[arg-type]
    return NoteBody(name, text.body, text.offset)


# Day headings


@pytest.mark.parametrize(
    ("title", "day", "end", "rest", "tags"),
    [
        ("Sábado 17 · Lisboa → Oporto", date(2027, 4, 17), None, "Lisboa → Oporto", ()),
        ("Jueves 22 · Festivo · Llegada", date(2027, 4, 22), None, "Llegada", ("Festivo",)),
        ("Lunes 19 y martes 20 · Kioto", date(2027, 4, 19), date(2027, 4, 20), "Kioto", ()),
        ("Day 1 · Thu Apr 22", date(2027, 4, 22), None, "", ()),  # The date wins over "Day 1".
        ("Día 3: museos", date(2027, 4, 19), None, "", ()),
        ("Mar 20", date(2027, 4, 20), None, "", ()),  # Tuesday the 20th, not March 20.
        ("22 de abril · Ueno", date(2027, 4, 22), None, "Ueno", ()),
        ("Domingo 31 · Nada", None, None, "Nada", ()),  # No 31st in the trip.
    ],
)
def test_day_headings(
    title: str, day: date | None, end: date | None, rest: str, tags: tuple[str, ...]
) -> None:
    heading = parse_day_heading(title, start=START, end=END)
    assert heading is not None
    assert (heading.day, heading.end, heading.title, heading.tags) == (day, end, rest, tags)


@pytest.mark.parametrize(
    "title",
    [
        "Vuelos",
        "De un vistazo",
        "Fuera de esta versión",
        "Revisión del 2026-11-26 (Black Friday)",
        "Tokio, Ueno: 3 noches (jue 22 a dom 25)",
        "Sunrise hike",
    ],
)
def test_other_headings_are_not_days(title: str) -> None:
    assert parse_day_heading(title, start=START, end=END) is None


def test_sections_keep_table_rows_with_their_lines() -> None:
    note = _note("itinerary")
    sections = {section.title: section for section in parse_sections(note.body, note.offset)}
    rows = sections["Domingo 18 · Festivo · Llegada a Tokio"].rows
    assert rows[0].header
    assert rows[0].cells == ("Hora", "Qué", "Detalle")
    assert [(row.line, row.cells[0]) for row in rows[1:]] == [
        (29, "14:15"),
        (30, "~15:30"),
        (31, "Por definir"),
    ]


# The plan


def test_timeline_of_the_tokyo_notes() -> None:
    itinerary = parse_itinerary([_note("itinerary")], start=START, end=END)
    assert not itinerary.warnings
    days = itinerary.days
    assert [(day.day, day.end, day.title, day.tags, day.sleep) for day in days] == [
        (date(2027, 4, 18), None, "Llegada a Tokio", ("Festivo",), "Tokio, Asakusa"),
        (date(2027, 4, 19), date(2027, 4, 20), "Tokio", (), "Tokio, Asakusa"),
        (date(2027, 4, 21), None, "Nikko", (), "Nikko, ryokan"),
    ]
    arrival, tokyo, nikko = days
    assert [(e.time, e.kind, e.text, e.needs_check) for e in arrival.entries] == [
        ("14:15", "flight", "Aterrizaje en Narita", False),
        ("~15:30", "transit", "Skyliner a Ueno", False),
        ("Por definir", "stay", "Check-in en Asakusa", True),
    ]
    assert (arrival.source.note, arrival.source.line, arrival.to_check) == ("itinerary", 25, 1)

    # "**Anchor:**" and "**Alternative:**" items.
    assert [(e.kind, e.time, e.text) for e in tokyo.entries] == [
        ("activity", "09:00", "Senso-ji y Nakamise"),
        ("alternative", None, "museo de historia si llueve"),
    ]
    assert [e.text for e in tokyo.alternatives] == ["museo de historia si llueve"]

    # An "Alternativa:" in a row's detail becomes the day's plan B; text under the table, a note.
    assert [(e.kind, e.text, e.detail) for e in nikko.entries] == [
        ("transit", "Tren a Nikko", None),
        ("alternative", "Kamakura si no hay lugar.", None),
        ("activity", "Toshogu", "Horario por verificar."),
        ("note", "Noche en un ryokan.", None),
    ]
    assert nikko.to_check == 1


def test_itinerary_lines_are_read_when_no_note_has_day_headings() -> None:
    itinerary = parse_itinerary([_note("progreso")], start=START, end=END)
    days = itinerary.days
    assert [day.day.day for day in days if day.day] == [17, 18, 19, 20]
    assert [(e.time, e.text) for e in days[0].entries] == [
        ("14:15", "llegada a Narita y tren a Asakusa.")
    ]
    assert [e.text for e in days[1].alternatives] == ["si llueve, museo de historia de la ciudad."]
    assert days[2].to_check == 1
    assert [e.text for e in days[3].alternatives] == ["Kamakura si el tren a Nikko no tiene lugar."]

    # With day headings in another note, those win and the "**Día N:**" lines are left alone.
    both = parse_itinerary([_note("progreso"), _note("itinerary")], start=START, end=END)
    assert {day.source.note for day in both.days} == {"itinerary"}


def test_days_that_cannot_be_read_are_reported() -> None:
    body = (
        "## Domingo 31 · Fuera\n\n- algo\n\n## Viernes 23\n\n| Hora | Qué |\n| --- | --- |\n| | |\n"
    )
    itinerary = parse_itinerary([NoteBody("plan", body, 2)], start=START, end=END)
    assert [day.day for day in itinerary.days] == [date(2027, 4, 23), None]  # Unplaced days last.
    assert itinerary.days[0].entries == ()  # The empty row is skipped.
    [warning] = itinerary.warnings
    assert (warning.source.line, warning.section) == (3, "Domingo 31 · Fuera")

    body = "## Itinerario\n\nLlegada y descanso.\n"
    [warning] = parse_itinerary([NoteBody("plan", body)], start=START, end=END).warnings
    assert warning.message.startswith("Format not recognized")


def test_skill_format_from_the_lisbon_notes() -> None:
    trip = find_trip(FIXTURES / "trips", "2027-04-lisbon")
    assert trip is not None
    days = itinerary_for_trip(trip).days
    assert [(day.day, day.plan[0].text, day.alternatives[0].text) for day in days] == [
        (date(2027, 4, 22), "arrive, walk Alfama", "tram 28 if it rains"),
        (date(2027, 4, 23), "Belém, see reservations", "MAAT"),
    ]


def test_open_times_in_day_headings_show_in_whats_missing() -> None:
    trip = find_trip(PLAN, "2027-04-tokyo")
    assert trip is not None
    report = missing_for_trip(trip, date(2026, 12, 1))
    found = [
        (item.text, item.source.line, item.detail)
        for item in report.items
        if item.source.note == "itinerary"
    ]
    assert found == [
        ("Check-in en Asakusa", 31, "Por definir · Hora por confirmar con el hotel."),
        ("Toshogu", 43, "Tarde · Horario por verificar."),
    ]


# Page


@pytest.fixture
def make_client(tmp_path: Path):
    folder = tmp_path / "trips"
    shutil.copytree(PLAN / "2027-04-tokyo", folder / "2027-04-tokyo")
    settings = tmp_path / "config" / "app.toml"
    save_trips_dir(settings, folder)

    def make(today: date) -> TestClient:
        app = create_app(app_config=settings, today=lambda: today, submit=lambda job: None)
        return TestClient(app, base_url=APP_URL)

    return make


def test_timeline_page(make_client) -> None:
    html = make_client(date(2026, 12, 1)).get("/trips/2027-04-tokyo/-/timeline").text
    assert 'aria-current="page">Timeline</a>' in html
    assert "3 days · 2 with a plan B · 2 times to verify" in html
    assert '<span class="tag day-tag">Festivo</span>' in html
    assert "Night: Tokio, Asakusa" in html
    assert 'href="/trips/2027-04-tokyo/itinerary#L25" title="itinerary.md, line 25">' in html
    assert '<span class="visually-hidden">itinerary.md:25</span>' in html
    assert "<summary>Plan B" in html
    assert 'class="entry kind-stay check"' in html
    assert ">Today</span>" not in html
    assert "What's missing <span" in html  # The other tab keeps its count.
    assert "2Fitinerary.md" in html  # "Open in Obsidian" opens the itinerary note.


def test_timeline_marks_today_during_the_trip(make_client) -> None:
    html = make_client(date(2027, 4, 20)).get("/trips/2027-04-tokyo/-/timeline").text
    assert html.count(">Today</span>") == 1
    assert 'class="tl-day card today"' in html
    assert 'class="tl-day card past has-check"' in html  # The 18th, with a time to verify.


def test_timeline_without_days(tmp_path: Path) -> None:
    folder = tmp_path / "trips" / "2027-05-empty"
    folder.mkdir(parents=True)
    (folder / "00-summary.md").write_text("---\ntitle: Vacío\n---\n\n# Vacío\n", encoding="utf-8")
    settings = tmp_path / "app.toml"
    save_trips_dir(settings, folder.parent)
    app = create_app(app_config=settings, today=lambda: date(2026, 12, 1), submit=lambda job: None)
    html = TestClient(app, base_url=APP_URL).get("/trips/2027-05-empty/-/timeline").text
    assert "No days found in the notes." in html


def test_timeline_groups_days_by_where_the_nights_are_spent(make_client) -> None:
    html = make_client(date(2026, 12, 1)).get("/trips/2027-04-tokyo/-/timeline").text
    stages = re.findall(
        r'<div class="stage-title">\s*<h3>([^<]+)</h3>\s*<span class="muted">([^<]+)</span>', html
    )
    assert stages == [("Tokio", "3 nights"), ("Nikko", "1 night")]
    # The Tokyo stage shows the stay booked there, with a link to its row.
    assert 'class="stay-item" href="/trips/2027-04-tokyo/reservations#L' in html
    assert ">Hospedaje en Tokio</a>" in html
    assert '<span class="tag stay-status">Free cancellation until</span>' in html


def test_day_strip_links_to_each_day(make_client) -> None:
    html = make_client(date(2027, 4, 19)).get("/trips/2027-04-tokyo/-/timeline").text
    strip = html[
        html.index('<nav class="day-strip"') : html.index("</nav>", html.index('class="day-strip"'))
    ]
    assert strip.count('class="strip-day') == 3
    assert 'href="#day-2027-04-19"' in strip
    assert 'aria-current="date"' in strip  # The 19th–20th heading covers today.
    assert 'class="strip-day past has-check"' in strip  # The 18th, with a time to verify.


def test_entry_times_are_marked_exact_approximate_or_label(make_client) -> None:
    html = make_client(date(2026, 12, 1)).get("/trips/2027-04-tokyo/-/timeline").text
    assert '<span class="time exact">14:15</span>' in html
    assert '<span class="time approx">~15:30</span>' in html
    assert '<span class="time label">Por definir</span>' in html


def test_stylesheet_url_changes_with_its_content(make_client) -> None:
    html = make_client(date(2026, 12, 1)).get("/trips").text
    assert re.search(r'href="/static/app\.css\?v=[0-9a-f]{10}"', html)
