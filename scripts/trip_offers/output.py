"""Render offers as JSON, a plain-text table, or a Markdown table for the skill."""

from __future__ import annotations

import json
from collections.abc import Sequence

from trip_offers.models import Offer

FORMATS = ("table", "json", "markdown")


def render(offers: Sequence[Offer], fmt: str) -> str:
    if fmt == "json":
        return json.dumps([offer.to_dict() for offer in offers], indent=2, ensure_ascii=False)
    if fmt == "markdown":
        return _markdown(offers)
    if fmt == "table":
        return _table(offers)
    raise ValueError(f"unknown format {fmt!r}; expected one of {', '.join(FORMATS)}")


def _price(offer: Offer) -> str:
    fare = offer.lowest_fare
    if fare is None:
        return "?"
    return f"{fare.amount:,} {fare.currency}"


def _route(offer: Offer) -> str:
    if offer.origin and offer.destination:
        arrow = "<->" if offer.both_directions else "->"
        return f"{offer.origin} {arrow} {offer.destination}"
    return offer.title


def _row(offer: Offer) -> list[str]:
    return [
        _price(offer),
        _route(offer),
        offer.carrier or "",
        offer.trip_type or "",
        offer.published_on.isoformat() if offer.published_on else "",
    ]


_HEADERS = ["Lowest price", "Route", "Carrier", "Trip", "Posted"]


def _table(offers: Sequence[Offer]) -> str:
    if not offers:
        return "No offers found."
    rows = [_HEADERS, *(_row(offer) for offer in offers)]
    widths = [max(len(row[i]) for row in rows) for i in range(len(_HEADERS))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return "\n".join(lines)


def _md_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _markdown(offers: Sequence[Offer]) -> str:
    if not offers:
        return "_No offers found._"
    headers = [*_HEADERS, "Link"]
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for offer in offers:
        cells = [_md_cell(cell) for cell in _row(offer)]
        cells.append(f"[{_md_cell(offer.source)}]({offer.url.replace(')', '%29')})")
        lines.append("| " + " | ".join(cells) + " |")
    fetched = max(offer.fetched_at for offer in offers)
    lines.append("")
    lines.append(
        f"Fetched {fetched.isoformat(timespec='minutes')}. Prices are as published by "
        "the source and must be verified before booking."
    )
    return "\n".join(lines)
