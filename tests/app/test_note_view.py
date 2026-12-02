from __future__ import annotations

import re

import pytest

from tests.conftest import FIXTURES
from trip_app import trips
from trip_app.note_view import CELL_HEAD, CELL_LIMIT, split_long

NOTE = (FIXTURES / "notes" / "lodging.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def html() -> str:
    lisbon = next(t for t in trips.load_trips(FIXTURES / "trips") if t.slug == "2027-04-lisbon")
    return trips.render_note(lisbon, NOTE)


def _row(html: str, text: str) -> str:
    rows = re.findall(r"<tr[^>]*>.*?</tr>", html, re.DOTALL)
    return next(row for row in rows if text in row)


def test_recommended_cell_gets_a_badge_and_highlights_its_row(html: str) -> None:
    row = _row(html, "Hotel Alfama Steps")
    assert row.startswith('<tr class="is-recommended"')
    assert '<span class="badge recommended">Recommended</span> Hotel Alfama Steps' in row
    assert "Recommended:" not in row


def test_bold_marker_that_also_wraps_the_name_keeps_the_name_bold(html: str) -> None:
    assert (
        '<span class="badge recommended">Recommended</span> <strong>Hotel Alfama Steps.</strong>'
        " Breakfast" in html
    )


def test_recommended_list_item_and_plain_rows(html: str) -> None:
    assert re.search(r'<li[^>]*class="is-recommended"[^>]*>.*?take the airport metro', html)
    assert 'class="is-recommended"' not in _row(html, "Casa Ribeira")


def test_rank_chips_only_in_tables_headed_by_hash(html: str) -> None:
    assert '<span class="rank rank-1">1</span>' in html
    assert '<span class="rank rank-3">3</span>' in html
    assert html.count('class="rank ') == 3


def test_long_cell_folds_after_its_first_part(html: str) -> None:
    row = _row(html, "Casa Ribeira")
    assert (
        'Casa Ribeira:<details class="more"><summary>More details</summary>'
        '<span class="more-body">no breakfast' in row
    )
    assert "Pension Baixa</td>" in html  # Short cells stay as they are.


def test_long_one_line_paragraph_becomes_a_div_with_details(html: str) -> None:
    assert re.search(r'<div [^>]*class="para"[^>]*>Why Alfama:<details class="more">', html)
    assert "<p" not in re.search(r"Why Alfama.*?</div>", html, re.DOTALL).group(0)


def test_multi_line_paragraph_is_left_whole_so_its_lines_keep_their_anchors(html: str) -> None:
    day = re.search(r"<p[^>]*>Day 1:.*?</p>", html, re.DOTALL)
    assert day is not None
    assert "<details" not in day.group(0)
    assert 'class="line-anchor"' in day.group(0)


def test_line_ids_still_point_at_the_source_lines(html: str) -> None:
    lines = NOTE.splitlines()
    for line_id in re.findall(r'id="L(\d+)"', html):
        assert lines[int(line_id) - 1].strip()


def test_split_long_keeps_markup_whole() -> None:
    text = "**Hotel Tejo: rooftop pool** open from May, quiet rooms on the back. A ten minute walk."
    text += " More words so it is long enough to fold." * 2
    first, rest = split_long(text, CELL_LIMIT, CELL_HEAD) or ("", "")
    assert first.count("**") % 2 == 0
    assert rest.startswith("A ten minute walk")


def test_split_long_leaves_short_text_and_text_with_no_break() -> None:
    assert split_long("Short: text", CELL_LIMIT, CELL_HEAD) is None
    assert split_long("word " * 40, CELL_LIMIT, CELL_HEAD) is None


def test_reservations_parsing_is_unchanged_by_the_view_rule() -> None:
    lisbon = next(t for t in trips.load_trips(FIXTURES / "trips") if t.slug == "2027-04-lisbon")
    assert trips._markdown().core.ruler.__rules__[-1].name == "line_ids"
    assert lisbon.reservations  # Parsed with the plain renderer, no badges or details.
