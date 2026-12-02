"""The plan parser and the "What's missing" view, with the synthetic Tokyo notes."""

from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.conftest import FIXTURES
from trip_app.app import create_app
from trip_app.plan.dates import find_date
from trip_app.plan.load import missing_for_trip, notes_stamp
from trip_app.plan.missing import NoteBody, collect_missing
from trip_app.plan.models import PendingItem, SourceRef
from trip_app.plan.sections import parse_sections, section_key
from trip_app.settings import save_trips_dir
from trip_app.trips import find_trip, parse_reservations, read_note_text, render_note

PLAN = FIXTURES / "plan"
TODAY = date(2026, 12, 1)
APR_17 = date(2027, 4, 17)
APP_URL = "http://127.0.0.1:8765"


def _progress() -> str:
    return (PLAN / "2027-04-tokyo" / "progreso.md").read_text(encoding="utf-8")


# Sections


@pytest.mark.parametrize(
    ("title", "key"),
    [
        ("Pendientes", "pending"),
        ("pendiente", "pending"),
        ("📌 Pendientes (abril)", "pending"),
        ("3. To do", "pending"),
        ("Horarios verificados", "verified_times"),
        ("Itinerario", "itinerary"),
        ("Flujo y recordatorios", "reminders"),
        ("Presupuesto", "budget"),
        ("Pendientes-extra", "pending"),
        ("Pendientesx", None),
        ("Notas", None),
    ],
)
def test_section_keys(title: str, key: str | None) -> None:
    assert section_key(title) == key


def test_sections_keep_file_lines_and_task_boxes() -> None:
    text = read_note_text(find_trip(PLAN, "2027-04-tokyo").note("progreso"))  # type: ignore[union-attr]
    sections = {section.key: section for section in parse_sections(text.body, text.offset)}
    assert list(sections) == ["itinerary", "verified_times", "budget", "pending", "reminders"]

    itinerary = sections["itinerary"]
    assert itinerary.line == 7
    # One paragraph, read line by line, including the "Alt.:" lines.
    assert [(line.line, line.text[:12]) for line in itinerary.lines] == [
        (9, "**Día 1:** 1"),
        (10, "**Día 2:** 0"),
        (11, "Alt.: si llu"),
        (12, "**Día 3:** 1"),
        (13, "**Día 4:** e"),
        (14, "Alt.: Kamaku"),
    ]
    assert not itinerary.items

    pending = sections["pending"].items
    assert pending[0].text == "Comprar vuelos"
    assert pending[0].checked is True  # The checked box.
    assert pending[1].checked is False
    assert pending[1].line == 32


def test_wrapped_items_and_sub_items() -> None:
    body = "## To do\n\n- [ ] Book the\n  ryokan\n  - ask about dinner\n- plain item\n"
    [section] = parse_sections(body, offset=4)
    assert [(line.text, line.line, line.checked, line.depth) for line in section.items] == [
        ("Book the ryokan", 7, False, 1),
        ("ask about dinner", 9, None, 2),
        ("plain item", 10, None, 1),
    ]


# Dates


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("antes del 2027-01-15", date(2027, 1, 15)),
        ("1 mar: pedir vacaciones", date(2027, 3, 1)),
        ("el 1 de marzo de 2028", date(2028, 3, 1)),
        ("15 dic: comprar", date(2026, 12, 15)),  # Closest to the trip, so the year before.
        ("Apr 21 flight", date(2027, 4, 21)),
        ("April 21, 2026", date(2026, 4, 21)),
        ("31 feb", None),
        ("6 noches, 10 % del tope", None),
    ],
)
def test_find_date(text: str, found: date | None) -> None:
    assert find_date(text, APR_17) == found


# Missing items


def test_missing_items_from_the_tokyo_notes() -> None:
    trip = find_trip(PLAN, "2027-04-tokyo")
    assert trip is not None
    report = missing_for_trip(trip, TODAY)
    rows = [
        (item.kind, item.due, f"{item.source.note}:{item.source.line}", item.text)
        for item in report.items
    ]
    assert rows == [
        ("reservation", date(2027, 1, 15), "reservations:9", "Hospedaje en Tokio"),
        (
            "task",
            date(2027, 1, 15),
            "progreso:32",
            "Reservar hospedaje en Tokio antes del 2027-01-15",
        ),
        (
            "reminder",
            date(2027, 1, 15),
            "progreso:39",
            "2027-01-15: vence la cancelación gratis del hospedaje.",
        ),
        ("reminder", date(2027, 3, 1), "progreso:40", "1 mar: pedir los días de vacaciones."),
        ("reservation", date(2027, 3, 20), "reservations:11", "Tren a Nikko"),
        ("decision", None, "progreso:33", "Decidir seguro de viaje"),
        ("decision", None, "progreso:34", "Confirmar hora del vuelo de regreso"),
        ("decision", None, "reservations:10", "Seguro de viaje"),
        # Open times in the itinerary's day headings.
        ("verify", None, "itinerary:31", "Check-in en Asakusa"),
        ("verify", None, "itinerary:43", "Toshogu"),
        (
            "verify",
            None,
            "progreso:12",
            "Día 3: 10:00 museo de arte digital (verificar horario).",
        ),
        (
            "verify",
            None,
            "progreso:19",
            "Museo de arte digital: 09:00 o 10:00, fuentes distintas. "
            "Verificar en el sitio oficial.",
        ),
        (
            "verify",
            None,
            "progreso:20",
            "Museo de historia: cerrado por renovación; verificar la reapertura.",
        ),
        ("verify", None, "reservations:8", "Cargo extra de la aerolínea"),
        ("task", None, "00-summary:20", "Hospedaje en Tokio (6 noches)."),
        ("task", None, "00-summary:21", "Pasaporte vigente para Japón."),
        ("task", None, "progreso:35", "Tramitar el pasaporte"),
    ]
    # The checked box counts as done and isn't listed.
    assert (report.done, report.total_tasks) == (1, 7)
    assert "Comprar vuelos" not in {item.text for item in report.items}
    # The booked flight is closed; the booked charge is listed only because its notes ask.
    assert report.items[13].detail == "Confirmar si es parte del mismo vuelo."
    [warning] = report.warnings
    assert (warning.source.note, warning.source.line, warning.section) == ("ideas", 3, "Pendientes")
    assert warning.message.startswith("Format not recognized")


def test_reminders_show_only_when_due_soon_or_unchecked() -> None:
    body = (
        "## Recordatorios\n\n"
        "- 2026-12-20: pagar el hotel\n"  # Within 60 days.
        "- 2027-04-17: salida\n"  # Too far ahead.
        "- 2026-11-01: ya pasó\n"  # In the past.
        "- [ ] llamar al banco\n"  # Unchecked, no date.
        "- [x] 2026-12-02: hecho\n"
    )
    report = collect_missing([NoteBody("flujo", body)], today=TODAY, anchor=APR_17)
    assert [item.text for item in report.items] == ["2026-12-20: pagar el hotel", "llamar al banco"]


def test_pending_without_reservations_note_and_empty_items() -> None:
    body = "## Pendientes\n\n- [ ] \n- [ ] Comprar adaptador\n"
    report = collect_missing([NoteBody("notas", body)], today=TODAY, anchor=APR_17)
    assert [item.text for item in report.items] == ["Comprar adaptador"]
    [warning] = report.warnings
    assert (warning.source.line, warning.message) == (3, "An item with no text was skipped.")
    with pytest.raises(ValidationError):
        PendingItem(kind="task", text="  ", source=SourceRef(note="notas", line=3))
    with pytest.raises(ValidationError):
        SourceRef(note="notas", line=0)


def test_reservation_rows_know_their_file_line() -> None:
    note = find_trip(PLAN, "2027-04-tokyo").note("reservations")  # type: ignore[union-attr]
    text = read_note_text(note)  # type: ignore[arg-type]
    rows = parse_reservations(text.body, text.offset)
    assert [(row.item, row.line) for row in rows][:2] == [
        ("Vuelo MEX → NRT, 21 abr", 7),
        ("Cargo extra de la aerolínea", 8),
    ]
    assert rows[1].notes == "Confirmar si es parte del mismo vuelo."
    assert [row.open for row in rows] == [False, False, True, True, True]


def test_rendered_notes_have_line_anchors() -> None:
    trip = find_trip(PLAN, "2027-04-tokyo")
    assert trip is not None
    text = read_note_text(trip.note("progreso"))  # type: ignore[arg-type]
    html = render_note(trip, text.body, text.offset)
    assert '<h2 id="L7">Itinerario</h2>' in html
    assert '<p id="L9">' in html
    assert '<span class="line-anchor" id="L11"></span>Alt.:' in html  # A line inside a paragraph.
    assert '<li id="L32">' in html or 'id="L32"' in html


# Page


@pytest.fixture
def trips_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "trips"
    shutil.copytree(PLAN / "2027-04-tokyo", folder / "2027-04-tokyo")
    return folder


@pytest.fixture
def client(trips_dir: Path, tmp_path: Path) -> TestClient:
    settings = tmp_path / "config" / "app.toml"
    save_trips_dir(settings, trips_dir)
    app = create_app(app_config=settings, today=lambda: TODAY, submit=lambda job: None)
    return TestClient(app, base_url=APP_URL)


def test_trip_page_opens_on_whats_missing(client: TestClient) -> None:
    html = client.get("/trips/2027-04-tokyo").text
    assert 'aria-current="page">What\'s missing <span class="count">17</span></a>' in html
    assert "1 of 7 to-dos done" in html
    assert '<span class="tag kind">Book</span>' in html
    assert 'href="/trips/2027-04-tokyo/reservations#L9">reservations.md:9</a>' in html
    assert "in 45 days" in html  # 2027-01-15, from 2026-12-01.
    assert "Couldn't read" in html
    assert 'href="/trips/2027-04-tokyo/ideas#L3">ideas.md:3</a>' in html
    # The first deadline is listed before the undated items.
    assert html.index("Hospedaje en Tokio") < html.index("Tramitar el pasaporte")
    assert 'hx-get="/trips/2027-04-tokyo/-/stamp?seen=' in html
    assert ">Refresh</a>" in html


def test_note_tab_still_renders_the_note(client: TestClient) -> None:
    html = client.get("/trips/2027-04-tokyo/progreso").text
    assert 'aria-current="page">Progreso</a>' in html
    assert 'id="L32"' in html
    assert "What's missing" in html


def test_stamp_asks_for_a_reload_when_a_note_changes(client: TestClient, trips_dir: Path) -> None:
    folder = trips_dir / "2027-04-tokyo"
    stamp = notes_stamp(folder)
    url = f"/trips/2027-04-tokyo/-/stamp?seen={stamp}"
    assert client.get(url).status_code == 204

    note = folder / "progreso.md"
    note.write_text(_progress() + "\n- [ ] Algo nuevo\n", encoding="utf-8")
    later = note.stat().st_mtime_ns + 1_000_000_000
    os.utime(note, ns=(later, later))
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["hx-refresh"] == "true"
    assert client.get("/trips/nope/-/stamp?seen=x").status_code == 204
