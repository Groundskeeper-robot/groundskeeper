"""Map Studio and Align by touch (#315, docs/dev/ui-design.md → Layout: map editing works with touch as well as a
mouse). The real handlers from web/studio.js and web/app.js run in Node against a stand-in map
(tests/studio_touch_flow.cjs)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "studio_touch_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_a_finger_drags_a_corner_and_lets_go_of_the_map_after(r):
    d = r["dragCorner"]
    assert d["prevented"] and d["pans"] == ["off", "on"] and d["left"] == [0, 0, 0]
    assert d["edits"] == [{"op": "shape", "kind": "nogozones", "id": 7,
                           "coords": [[0, 0], [150, 20], [100, 100], [0, 100]]}]


def test_a_tap_on_a_corner_picks_it_and_the_click_after_selects_nothing(r):
    assert r["tapPicks"] == {"picked": [3], "edits": 0, "selected": 0}
    assert r["tapDrops"] == []


def test_a_finger_on_a_midpoint_adds_a_corner(r):
    assert r["dragMid"] == [[[0, 0], [50, -30], [100, 0], [100, 100], [0, 100]]]


def test_with_a_corner_and_a_midpoint_in_reach_only_the_nearest_is_taken(r):
    narrow = [[0, 0], [20, 0], [20, 100], [0, 100]]
    assert r["nearCornerWobble"] == {"edits": 0, "coords": narrow, "picked": [1]}       # a tap: picked, not moved
    assert r["nearCornerDrag"] == [[[0, 0], [40, -20], [20, 100], [0, 100]]]
    assert r["nearMidDrag"] == [[[0, 0], [12, -30], [20, 0], [20, 100], [0, 100]]]


def test_a_finger_on_a_midpoint_adds_no_corner_until_it_really_moves(r):
    assert r["nearMidWobble"] == {"onDown": 4, "onWobble": 4, "edits": 0,
                                  "coords": [[0, 0], [20, 0], [20, 100], [0, 100]], "picked": []}


def test_a_finger_moves_a_whole_zone_and_a_second_finger_is_ignored(r):
    assert r["dragZone"] == [[[10, -5], [110, -5], [110, 95], [10, 95]]]


def test_two_fingers_or_a_touch_off_the_handles_leave_the_map_to_pan_and_pinch(r):
    assert r["twoFingers"] == {"prevented": False, "pans": [], "moves": 0}
    assert r["areaInside"] == {"prevented": False, "pans": []}


def test_the_mouse_works_as_before(r):
    assert r["mouse"] == [[[0, 0], [100, 0], [120, 130], [0, 100]]]
    assert r["mouseMiss"] == {"prevented": False, "moves": 0}       # only a finger gets the wider reach


def test_delete_removes_the_picked_corners_in_one_edit_and_keeps_a_shape_whole(r):
    assert r["deleted"] == {"edits": [[[0, 0], [100, 0], [0, 100]]], "picks": 0}
    assert r["tooFew"] == {"edits": 0, "toasts": ["A shape needs at least 3 corners."]}
    assert r["rightClick"] == [[[0, 0], [100, 100]]]


def test_align_slides_the_imagery_by_one_finger_and_lets_two_pinch(r):
    a = r["align"]
    assert a["touchHandlers"] == [1, 1, 1, 1]
    assert a["slid"] == {"e": 11, "n": 22} and a["pinched"] == a["slid"] and a["lifted"] == a["slid"]
    assert a["pans"] == ["off", "on"] and a["after"] == [0, 0, 0, 0, 0, 0]
