"""The stylesheet's color tokens keep text readable (WCAG AA contrast)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CSS = Path(__file__).parents[2] / "scripts" / "trip_app" / "static" / "app.css"


def _tokens() -> dict[str, str]:
    root = re.search(r":root\s*\{(.*?)\}", CSS.read_text(encoding="utf-8"), re.DOTALL)
    assert root is not None
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\b", root.group(1)))


def _luminance(hex_color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


TOKENS = _tokens()

# (text, background): every pair of tokens the stylesheet puts text on.
TEXT_PAIRS = [
    ("ink", "bg"),
    ("ink", "surface"),
    ("ink", "surface-2"),
    ("ink", "free"),
    ("ink", "vacation-soft"),
    ("muted", "bg"),
    ("muted", "surface"),
    ("muted", "surface-2"),
    ("brand", "bg"),
    ("brand", "surface"),
    ("brand", "surface-2"),
    ("surface", "brand"),  # Primary buttons, badges, rank 1.
    ("off-ink", "off"),
    ("off", "free"),
    ("vacation", "surface"),
    ("vacation", "surface-2"),
    ("vacation", "vacation-soft"),
    ("vacation-ink", "vacation-fill"),
    ("trip", "surface"),
    ("trip", "surface-2"),
    ("selected-edge", "selected"),
]


def test_theme_is_dark_only() -> None:
    css = CSS.read_text(encoding="utf-8")
    assert "prefers-color-scheme" not in css
    assert "color-scheme: dark;" in css


@pytest.mark.parametrize(("text", "background"), TEXT_PAIRS)
def test_text_contrast(text: str, background: str) -> None:
    ratio = contrast(TOKENS[text], TOKENS[background])
    assert ratio >= 4.5, f"--{text} on --{background}: {ratio:.2f}"


def test_contrast_formula() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
