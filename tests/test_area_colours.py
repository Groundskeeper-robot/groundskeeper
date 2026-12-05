"""The map colours each area by the heads it is for: geo.map_to_geojson gives an area feature `heads` (its valid head
labels, sorted) and `head` ("mower", "snow", "blower", "cover", "multi" or "none"), which web/app.js colours by
(lawn mower magenta, snow blower ice blue) and Live dims for other heads. Synthetic maps only."""
import colorsys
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
