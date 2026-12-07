"""Map Studio's Route pattern and Boundary obstacle avoidance rows (#14, web/studio.js settingRow, settingDiagram): a
choice the app refuses with another setting (Spiral with U-Turn) is crossed out with its reason, against the values
about to be saved, and the chosen pattern and the boundary switch show a drawing of what they do."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "route_pattern_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_spiral_is_crossed_out_with_its_reason_while_u_turn_is_set(r):
    w = r["withUTurn"]
    assert w["spiralOff"] and w["title"] == "Spiral: not with U-Turn." and w["clash"] == ["Spiral: not with U-Turn."]
    assert w["others"] == [False, False, False, False]
    assert r["picked"] == {"route_pattern": 2}


def test_the_check_uses_the_edits_about_to_be_saved_and_works_both_ways(r):
    assert r["afterTurnEdit"] == {"spiralOff": False, "clash": []}
    assert r["turnWithSpiral"] == {"uturnOff": True, "clash": ["U-Turn: not with Spiral."]}


def test_the_chosen_pattern_shows_its_drawing_and_an_edit_shows_the_new_one(r):
    assert r["withUTurn"]["dia"].startswith("Parallel")
    assert r["editShown"].startswith("Diamond")


def test_a_pattern_that_could_not_be_read_has_no_drawing_and_stays_read_only(r):
    assert r["unread"]["dia"] is None and "not read" not in r["unread"]["text"] and r["unread"]["off"]


def test_a_locked_row_says_why_on_screen_not_only_in_a_title(r):
    assert r["unread"]["lock"].startswith("Read-only: ") and "(9)" in r["unread"]["lock"] and r["unread"]["stacked"]
    assert r["avoidLock"] == "Read-only: the bits don't match." and r["noLock"]


def test_the_boundary_switch_shows_on_or_off_and_nothing_without_a_mower_head(r):
    on, off, unknown = r["edge"]
    assert on.startswith("On:") and off.startswith("Off:") and unknown is None


def test_every_pattern_has_a_drawing_with_its_own_clip(r):
    assert all(p["role"] == "img" and p["paths"] >= 1 for p in r["all"])
    assert r["all"][3]["clips"] == ["dia-clip-inner"] and r["all"][4]["clips"] == ["dia-clip-adapt"]
