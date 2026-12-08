"""Status colours stay readable (WCAG AA, 4.5:1 for small text) in every theme, measured from brand/tokens.json (the
source; tests/test_guards.py keeps web/style.css equal to it): a status word on each surface, a status tag (its text
on its own tint, at the strength style.css mixes it), and `on-accent` text on a solid status fill (primary, armed and
danger buttons, counts)."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOKENS = {t["name"]: t["value"] for t in
          json.loads((ROOT / "brand" / "tokens.json").read_text(encoding="utf-8"))["color"]["tokens"]}
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
THEMES = ("dark", "light", "winter-dark", "winter-light")
STATUS = ("ok", "warn", "bad", "info")
SURFACES = ("bg", "card", "card2", "side")
FILLS = ("ok", "warn", "bad")                          # the solid fills style.css puts on-accent text on
AA = 4.5


def value(name: str, theme: str) -> str:
    v = TOKENS[name]
    if not isinstance(v, dict):
        return v
    return v.get(theme) or v["light" if theme.endswith("light") else "dark"]


def tag_tint() -> float:
    """The tag's background: color-mix(in srgb, var(--c) N%, transparent) over the surface it sits on."""
    m = re.search(r"\.tag\.ok, \.tag\.warn, \.tag\.bad, \.tag\.info \{[^}]*var\(--c\) (\d+)%, transparent", CSS)
    assert m, "style.css: the status tag's tint has moved; update this test with it"
    return int(m.group(1)) / 100


def mix(a: str, b: str, p: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * p + int(b[i:i + 2], 16) * (1 - p)):02x}" for i in (1, 3, 5))


def contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        r, g, b_ = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b_)
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_contrast_formula():
    assert round(contrast("#000000", "#ffffff"), 1) == 21.0 and contrast("#777777", "#777777") == 1.0


@pytest.mark.parametrize("theme", THEMES)
def test_status_words_read_on_every_surface(theme):
    low = [(s, bg, round(contrast(value(s, theme), value(bg, theme)), 2)) for s in STATUS for bg in SURFACES
           if contrast(value(s, theme), value(bg, theme)) < AA]
    assert not low, low


@pytest.mark.parametrize("theme", THEMES)
def test_status_tags_read_on_their_tint(theme):
    p = tag_tint()
    low = []
    for s in STATUS:
        c = value(s, theme)
        for bg in SURFACES:
            ratio = contrast(c, mix(c, value(bg, theme), p))
            if ratio < AA:
                low.append((s, bg, round(ratio, 2)))
    assert not low, low


@pytest.mark.parametrize("theme", THEMES)
def test_text_on_a_solid_status_fill_reads(theme):
    low = [(s, round(contrast(value("on-accent", theme), value(s, theme)), 2)) for s in FILLS
           if contrast(value("on-accent", theme), value(s, theme)) < AA]
    assert not low, low
