"""The map colours each area by the heads it is for: geo.map_to_geojson gives an area feature `heads` (its valid head
labels, sorted) and `head` ("mower", "snow", "blower", "cover", "multi" or "none"), which web/app.js colours by
(lawn mower magenta, snow blower blue, blower ochre, Smart Cover mauve) and Live dims for other heads. Synthetic maps only."""
import colorsys
import math
import re
from pathlib import Path

import pytest

from app import geo
from tests.test_mapstudio import REF, sample_map


@pytest.mark.parametrize("labels, heads, head", [
    ([3], [3], "mower"), ([1], [1], "snow"), ([2], [2], "blower"), ([4], [4], "cover"),
    ([3, 1], [1, 3], "multi"), ([], [], "none"), (None, [], "none"),
    ([5], [], "none"), ([3, 3], [], "none"), (["3"], [], "none"), ([True], [], "none"), ("3", [], "none"),
])
def test_an_areas_heads_and_its_colour_key(labels, heads, head):
    assert geo.area_head_props(labels) == {"heads": heads, "head": head}


def test_area_features_carry_their_heads_and_other_kinds_do_not():
    m = sample_map()
    m["areas"][0]["labels"] = [1]
    fc = geo.map_to_geojson(m, REF)
    props = {(f["properties"]["kind"], f["properties"]["id"]): f["properties"] for f in fc["features"]}
    assert props[("areas", 1)]["head"] == "snow" and props[("areas", 1)]["heads"] == [1]
    assert props[("areas", 11)]["head"] == "none"                 # no labels on the robot's map
    assert "head" not in props[("nogozones", 45)]


def _hue(css: str, token: str) -> float:
    r, g, b = (int(re.search(rf"--{token}: #([0-9A-Fa-f]{{6}});", css).group(1)[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return colorsys.rgb_to_hls(r, g, b)[0] * 360


@pytest.mark.parametrize("mower", ["head-mower", "head-mower-fill"])
@pytest.mark.parametrize("green", ["ok", "trk-fixed"])
def test_a_mow_area_is_never_the_green_of_ok_or_the_rtk_fixed_track(mower, green):
    """docs/dev/ui-design.md: a shape and a measurement never share a colour on one map. The RTK-fixed track is drawn
    inside mowing areas, so the lawn mower's area colour stays a quarter of the colour wheel away from green."""
    css = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text(encoding="utf-8").split("@media")[0]
    apart = abs(_hue(css, mower) - _hue(css, green))
    assert min(apart, 360 - apart) >= 90, f"--{mower} is {apart:.0f} degrees of hue from --{green}: too close to green"


# -- Heads are their own family (ADR 0020) ---------------------------------------------------------------------------

def _oklab(hex6: str) -> tuple[float, float, float]:
    """sRGB hex to OKLab (Björn Ottosson's matrices): straight-line distance there is how different two colours look."""
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(int(hex6[i:i + 2], 16) / 255) for i in (0, 2, 4))
    lms = [(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3),
           (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3),
           (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)]
    l, m, s = lms
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


HEADS = ["mower", "snow", "blower", "cover"]
# What a head's area shares the map with: status colours, the robot, the tracks and the other shapes. The problem
# areas are a map tool drawn over everything on request and are left out.
NEIGHBOURS = ["ok", "warn", "bad", "info", "area", "nogo", "novis", "fence", "road", "obstacle", "trk-fixed", "trk-float",
              "trk-single", "gap", "offplan", "edge", "robot", "robot-held", "robot-error", "camera", "sidewalk", "route",
              "snow", "snow-wall"]
APART = 0.11      # the lawn mower's nearest neighbour is 0.118; the old snow blower sat 0.013 from the robot


def _tokens() -> dict[str, str]:
    css = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text(encoding="utf-8").split("@media")[0]
    root = css[css.index(":root"):css.index("}", css.index(":root"))]
    return dict(re.findall(r"--([\w-]+):\s*#([0-9A-Fa-f]{6})", root))


@pytest.mark.parametrize("head", HEADS)
@pytest.mark.parametrize("part", ["", "-fill"])
def test_a_heads_colour_is_never_a_status_robot_track_or_other_map_colour(head, part):
    t = _tokens()
    mine = _oklab(t[f"head-{head}{part}"])
    others = {n: t[n] for n in NEIGHBOURS}
    others.update({f"head-{o}{p}": t[f"head-{o}{p}"] for o in HEADS if o != head for p in ("", "-fill")})
    near = min(others, key=lambda n: math.dist(mine, _oklab(others[n])))
    gap = math.dist(mine, _oklab(others[near]))
    assert gap >= APART, f"--head-{head}{part} is {gap:.3f} from --{near} (OKLab): pick a colour at least {APART} away"


# -- Map Studio's edit colour and the track ramp (#315) ---------------------------------------------------------------

def test_the_edit_colour_is_never_a_shape_head_status_robot_or_track_colour():
    """A selected, hovered or half-drawn shape is a state (docs/dev/ui-design.md → Colours): it must look different from
    every shape it can be drawn over, so a selected no-vision zone no longer looks like an unselected one."""
    t = _tokens()
    others = {n: t[n] for n in NEIGHBOURS}
    others.update({f"head-{o}{p}": t[f"head-{o}{p}"] for o in HEADS for p in ("", "-fill")})
    others.update({f"ramp-{i}": t[f"ramp-{i}"] for i in range(1, 5)})
    mine = _oklab(t["edit"])
    near = min(others, key=lambda n: math.dist(mine, _oklab(others[n])))
    gap = math.dist(mine, _oklab(others[near]))
    assert gap >= APART, f"--edit is {gap:.3f} from --{near} (OKLab): pick a colour at least {APART} away"


@pytest.mark.parametrize("token", ["edit", "ramp-1", "ramp-2", "ramp-3", "ramp-4", "dock-on", "dock-off"])
def test_map_colours_are_the_same_in_both_themes(token):
    """The edit colour and the ramp are drawn on the aerial photo (the ramp's legend swatch with them), so the light
    theme leaves them alone, as every other map colour."""
    css = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text(encoding="utf-8")
    themed = css[css.index("@media"):]
    assert f"--{token}:" not in themed, f"--{token} is a map colour: the light and winter blocks must not set it"


def test_the_scripts_take_the_ramp_and_the_studio_selection_from_the_tokens():
    web = Path(__file__).resolve().parent.parent / "web"
    app, studio = (web / "app.js").read_text(encoding="utf-8"), (web / "studio.js").read_text(encoding="utf-8")
    ramp = re.search(r"const RAMP = \[(.*?)\];", app).group(1)
    assert [m for m in re.findall(r'tok\("(--ramp-\d)"', ramp)] == ["--ramp-1", "--ramp-2", "--ramp-3", "--ramp-4"]
    setup = studio[studio.index("function studioMapInit"):studio.index("function setStudioLayers")]
    for layer in ("studio-hover-line", "studio-sel-line", "studio-work-line"):
        paint = setup[setup.index(f'id: "{layer}"'):].split("});", 1)[0]
        assert "MAP.edit" in paint and "SKY" not in paint, layer


def test_charging_and_start_points_take_their_colours_from_the_map_tokens():
    app = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
    for layer in ("charging", "startpoints"):
        paint = app[app.index(f'{{ id: "{layer}", type: "circle"'):].split("} },", 1)[0]
        assert "MAP.dockOn" in paint and "MAP.dockOff" in paint, layer
        assert "GREEN" not in paint and "MUTED" not in paint, layer          # status colours change with the theme
