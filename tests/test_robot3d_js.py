"""Which head the 3D robot draws (#134): the Snow Blower when it is the head, else the mower; live the attached
head, in a replay the head the run was driven with. The page script is run in node against stubs (no browser, no
three.js, no map)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
needs_node = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


def run_flow() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "robot3d_head_flow.cjs"),
                          str(ROOT / "web" / "robot3d.js")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


@needs_node
def test_live_it_draws_the_snow_blower_only_when_that_is_the_attached_head():
    live = run_flow()["live"]
    assert live["snow"] == live["snowAsText"] == live["snowAgain"] == live["snowOnceMore"] == "snow"
    assert live["mowerPro"] == live["mower"] == live["leafBlower"] == live["none"] == "mower"


@needs_node
def test_a_status_with_no_head_puts_the_mower_back():
    r = run_flow()
    assert r["live"]["notHeard"] == "mower" and r["live"]["missing"] == "mower"
    assert r["noStatus"] == "snow"                       # no status at all changes nothing


@needs_node
def test_a_head_heard_before_3d_is_switched_on_is_drawn_when_the_model_is_built():
    r = run_flow()
    assert r["beforeBuild"] == 1 and r["afterBuild"] == "snow"


@needs_node
def test_a_replay_draws_the_head_the_run_was_driven_with():
    r = run_flow()
    assert r["replay"]["snowRunMowerNow"] == "snow" and r["replay"]["mowerRunSnowNow"] == "mower"
    assert r["replay"]["runWithNoHead"] == "mower" and r["replay"]["runWithNoInfo"] == "mower"
    assert r["backToLive"] == "snow"                     # the attached head again once the replay is closed


@needs_node
def test_the_map_is_redrawn_only_when_the_head_changes():
    r = run_flow()
    assert r["repaintsSameHead"] == 0 and r["repaintsOnChange"] == 1


# -- snow in 3D (#155) -------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def snow3d() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "snow3d_flow.cjs"), str(ROOT / "web" / "robot3d.js")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


@needs_node
def test_the_snow_grid_covers_the_drawings_box_on_the_drawn_ground(snow3d):
    g = snow3d["grid"]
    assert g["nx"] == 9 and g["ny"] == 5 and g["triangles"] == 2 * 8 * 4          # 2 m by 1 m at 25 cm a cell
    assert g["base"] == 20 and g["exag"] == 2 and g["origin"] == [0, 0]            # the SW corner, Height in
    c = snow3d["corners"]
    assert c["swX"] == c["swY"] == 0 and c["neX"] == pytest.approx(2, abs=0.01) and c["neY"] == pytest.approx(1, abs=0.01)
    assert snow3d["groundEast"] == pytest.approx(4)                                  # 2 m of rise, times 2


@needs_node
def test_snow_stands_at_its_depth_times_the_height_menu_only_where_there_is_snow(snow3d):
    r = snow3d["raised"]
    assert r["west"] == pytest.approx(0.2) and r["east"] == pytest.approx(4) and r["normals"] == 1
    assert snow3d["deeper"] == pytest.approx(0.6)                                    # a new depth moves the snow


@needs_node
def test_the_ground_is_waited_for_then_the_snow_lies_flat(snow3d):
    assert snow3d["tries"] == ["wait"] * 5 + ["grid"] and snow3d["flatBase"]


@needs_node
def test_3d_snow_redraws_only_when_on_and_hides_with_no_drawing(snow3d):
    assert snow3d["offRepaints"] == 0 and snow3d["onRepaints"] == 1
    assert snow3d["newBoxTries"] == 0 and snow3d["sameBoxTries"] > 0
    assert snow3d["noneVisible"] is False and snow3d["offVisible"] is False


@needs_node
def test_ground_that_came_in_after_the_snow_was_built_is_seen(snow3d):
    assert snow3d["sameGround"] is False and snow3d["tooSoon"] is False and snow3d["moved"] is True
    assert snow3d["panned"] is False                    # a pan moves every height alike: no rebuild


@needs_node
def test_the_grid_remembers_the_ground_version_it_was_read_from(snow3d):
    assert snow3d["groundVersion"] == "a"              # s3dRender reads the ground again when the panel's changes
