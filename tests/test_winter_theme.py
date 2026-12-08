"""The winter theme (#135) and snow on the map (#155). The theme's tokens are kept equal to brand/tokens.json, cover
the same tokens in its dark and light blocks, leave text, status and map colours alone, and keep text readable; its
Auto rule follows the snow blower. The map's snow follows the head (Live: the attached one, a run: the run's) over the
areas the snow blower clears, cut at the snow blower's width. The page script is run in node against stubs."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app import coverage

ROOT = Path(__file__).resolve().parent.parent
needs_node = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")
TOKENS = json.loads((ROOT / "brand" / "tokens.json").read_text(encoding="utf-8"))["color"]["tokens"]
# What the winter theme may change: surfaces, borders, the link, the bar fill and the label (darker in light, for its
# tinted states). Never the other text, status or map colours: JS reads some of those once at start.
SURFACES = {"bg", "side", "card", "card2", "line", "line2", "line3", "rule", "chipline", "hover", "current", "sel",
            "raised", "raised-hover", "pressed", "link", "barfill", "overlay", "label"}
TEXT = ["text", "text2", "text3", "text4", "muted", "label", "link"]       # dim is for text a reader can miss


def _tokens(block: str) -> dict[str, str]:
    return {k: re.sub(r"(?<![\d.])0\.", ".", v.replace(" ", "").lower())
            for k, v in re.findall(r"--([\w-]+):\s*([^;]+);", block)}


def _block(pattern: str) -> dict[str, str]:
    m = re.search(pattern + r"\s*\{(.*?)\}", CSS, re.S)
    assert m, f"no {pattern} block in web/style.css"
    return _tokens(m.group(1))


DARK = _tokens(CSS.split("@media")[0])
LIGHT = {**DARK, **_block(r':root\[data-theme="light"\]')}
WINTER_DARK = _block(r":root\[data-winter\]")
WINTER_LIGHT = _block(r':root\[data-winter\]\[data-theme="light"\]')
WINTER_SYSTEM_LIGHT = _block(r':root\[data-winter\]:not\(\[data-theme="dark"\]\)')


def test_the_two_winter_light_blocks_are_the_same():
    assert WINTER_LIGHT == WINTER_SYSTEM_LIGHT


def test_winter_dark_and_light_change_the_same_tokens():
    """A token set in only one of them would carry the dark value into the light theme (the dark block matches too)."""
    assert set(WINTER_DARK) == set(WINTER_LIGHT)


def test_winter_changes_only_surfaces_borders_and_the_link():
    assert set(WINTER_DARK) <= SURFACES, set(WINTER_DARK) - SURFACES
    assert set(WINTER_DARK) <= set(DARK)


def test_brand_tokens_have_the_winter_values():
    norm = lambda v: re.sub(r"(?<![\d.])0\.", ".", v.replace(" ", "").lower())
    documented = {t["name"]: t["value"] for t in TOKENS if isinstance(t["value"], dict) and "winter-dark" in t["value"]}
    assert set(documented) == set(WINTER_DARK), set(documented) ^ set(WINTER_DARK)
    themes = (("winter-dark", WINTER_DARK), ("winter-light", WINTER_LIGHT))
    differ = [(name, theme, v[theme], css[name]) for name, v in documented.items()
              for theme, css in themes if norm(v[theme]) != css[name]]
    assert not differ, f"brand/tokens.json and web/style.css disagree on the winter theme: {differ}"


def _mix(a: str, b: str, p: float) -> str:
    """color-mix(in srgb, a p, b)."""
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * p + int(b[i:i + 2], 16) * (1 - p)):02x}" for i in (1, 3, 5))


def _contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        r, g, b_ = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b_)
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _winter(theme: str) -> dict[str, str]:
    vals = {**(DARK if theme == "dark" else LIGHT), **(WINTER_DARK if theme == "dark" else WINTER_LIGHT)}
    # The top of the nav, tinted with frost (style.css: :root[data-winter] .side).
    tint = int(re.search(r":root\[data-winter\] \.side \{[^}]*var\(--frost\) (\d+)%", CSS).group(1)) / 100
    return {**vals, "navtop": _mix(vals["frost"], vals["side"], tint)}


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_text_stays_readable_in_winter(theme):
    """WCAG AA (4.5:1) for every text token but dim on the winter page, cards, wells, the nav (with its frost tint)
    and the nav's current and selected states."""
    vals = _winter(theme)
    low = [(t, s, round(_contrast(vals[t], vals[s]), 2)) for t in TEXT
           for s in ("bg", "card", "card2", "side", "current", "sel", "navtop") if _contrast(vals[t], vals[s]) < 4.5]
    assert not low, low


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_frost_accent_reads_as_a_graphic(theme):
    """The current nav icon sits on --current: 3:1, the graphics minimum."""
    vals = _winter(theme)
    assert _contrast(vals["frost"], vals["current"]) >= 3


def test_snow_and_its_walls_are_map_colours():
    """Map colours are the same in both themes: snow is defined once, and the winter theme does not touch it."""
    for name in ("snow", "snow-wall"):
        assert name in DARK and name not in _block(r':root\[data-theme="light"\]') and name not in WINTER_DARK


def test_the_map_cuts_snow_at_the_snow_blowers_width():
    js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert float(re.search(r"const SNOW_DECK_M = ([\d.]+);", js).group(1)) == coverage.DEFAULT_DECK_M[1]


def run_flow() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "winter_snow_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


@needs_node
def test_auto_is_on_with_the_snow_blower_and_keeps_the_last_head_when_none_is_heard():
    w = run_flow()["winterOn"]
    #                   snow   mower  none   cover  not heard
    assert w["auto"] == [True, False, False, False, False]
    assert w["autoLast"] == [True, False, False, False, True]
    assert w["always"] == w["alwaysLast"] == [True] * 5
    assert w["off"] == w["offLast"] == [False] * 5


@needs_node
def test_the_page_remembers_the_head_for_its_next_load():
    r = run_flow()
    assert r["mode"] == {"none": "auto", "unknown": "auto"}
    assert r["autoSnow"] and r["remembered"] == "1" and r["autoNotHeardAfterSnow"]
    assert not r["autoMower"] and r["rememberedMower"] == "0" and not r["autoNotHeardAfterMower"]
    assert r["writesForSameHead"] == 0                    # a status with the same head writes nothing
    assert r["alwaysMower"] and not r["offSnow"]


@needs_node
def test_snow_shows_for_the_snow_blower_live_and_for_a_snow_run():
    s = run_flow()["snowOnMap"]
    assert s["liveSnow"] and s["snowRunMowerNow"] and s["runsNoRun"] and s["runLoaded"]
    assert not any((s["liveMower"], s["liveNoStatus"], s["studioSnow"], s["mowRunSnowNow"], s["runNoHead"]))
    assert not s["runLoading"]                            # a run's page still loading: the head on Live doesn't decide


@needs_node
def test_snow_covers_the_areas_the_snow_blower_clears():
    a = run_flow()["snowArea"]
    assert a["snow"] and a["snowAndMower"] and a["none"] and a["noLabels"]
    assert not any((a["mower"], a["blower"], a["nogo"], a["line"], a["nothing"]))


@needs_node
def test_track_steps_aside_for_snow_and_comes_back():
    f = run_flow()["flow"]
    assert f["mower"] == [False, True]
    assert f["snow"] == [True, False]                      # off by default while snow shows
    assert f["pressedInSnow"] == [True, [["snowTrack", True]]]
    assert f["backToMower"] == [False, True]               # the mower's Track as it was
    assert f["pressedWithMower"] == [False, 1]             # pressing Track without snow writes nothing
    assert f["snowAgain"] == [True, True]                  # the snow's own choice, remembered
    assert f["depthAsks"] == 2                             # Live asks for the depth each time snow comes on (#155)


def test_the_nav_shows_the_winter_mark_only_in_winter():
    """The winter mark (snow in place of grass) is the generator's file, served from web/brand, and the nav swaps to it
    by CSS alone, so it is right before the first paint (index.html sets data-winter before the page draws)."""
    served = ROOT / "web" / "brand" / "groundskeeper-mark-winter.svg"
    assert served.read_bytes() == (ROOT / "brand" / "logo" / "groundskeeper-mark-winter.svg").read_bytes()
    assert "def winter_tile(" in (ROOT / "brand" / "source" / "make_brand.py").read_text(encoding="utf-8")
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'class="brandmark winter" src="/brand/groundskeeper-mark-winter.svg"' in html
    assert ".brandmark.winter, :root[data-winter] .brandmark:not(.winter) { display: none; }" in CSS
    assert ":root[data-winter] .brandmark.winter { display: block; }" in CSS


@pytest.fixture(scope="module")
def drawn() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "snow_render_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


@needs_node
def test_the_snow_is_drawn_over_snow_areas_and_cut_at_the_snow_blowers_width(drawn):
    # One fill: the snow blower's area, not the mower-only one or the stray far away. The canvas covers the yard at
    # 5 cm a pixel (20 m + 2 m margins = 480 px); the stray, had it counted, would have stretched it to 2048 px.
    full = drawn["full"]
    assert full["fills"] == 1 and full["width"] == full["height"] == 480
    walls, cut = full["strokes"]
    assert walls == {"op": "source-atop", "widthPx": 16.8, "points": 5}         # 0.6 m + two 0.12 m walls
    assert cut == {"op": "destination-out", "widthPx": 12.0, "points": 5}       # the path erased at 0.6 m


@needs_node
def test_a_replay_cuts_only_as_far_as_it_has_got(drawn):
    assert [s["points"] for s in drawn["replay"]["strokes"]] == [2, 2]


@needs_node
def test_no_snow_stays_on_the_map_once_no_area_is_for_the_snow_blower(drawn):
    left = drawn["noSnowLeft"]
    assert left["fills"] == 0 and left["strokes"] == [] and left["clears"] == 1 and left["pushed"] == 1


@needs_node
def test_3d_is_handed_every_drawing_and_told_when_there_is_none(drawn):
    assert drawn["to3d"] == ["ensw", "ensw", None]          # each drawing with its box (#155), then nothing to raise
