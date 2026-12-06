"""Robot → Health → Driving without RTK (web/app.js cfdCard), driven in node with synthetic values: input checks, the
Save button kept across edits, the longer-limit warning, Cancel, what the save sends, and the card after a rollback."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "cfd_card_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_save_is_off_until_something_changes(r):
    assert r["start"] == {"text": "Save to the robot", "disabled": True, "resetHidden": True}


def test_a_value_out_of_range_is_refused_and_the_box_shows_the_robots_value(r):
    assert "0 to 100 m" in r["range"]["toast"] and r["range"]["value"] == 50 and r["range"]["edits"] == {}


def test_an_edit_keeps_the_same_save_button_so_the_first_press_counts(r):
    assert r["edit"] == {"same": True, "text": "Save 1 change to the robot", "disabled": False, "resetHidden": False}


def test_cancel_sends_nothing_and_keeps_the_edit(r):
    assert r["cancel"]["asked"] == ["Save to robot", False]              # shorter only: no danger style
    assert r["cancel"]["puts"] == 0 and r["cancel"]["edits"] == {"area_max_low_cfd_dis": 30}


def test_a_longer_limit_warns_and_the_save_says_what_the_page_showed(r):
    assert r["save"]["asked"] == ["Save to robot", True] and r["save"]["warned"]
    assert r["save"]["body"] == {"changes": {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20},
                                 "expect": {"area_max_low_cfd_dis": 50, "path_max_low_cfd_dis": 10}}
    assert r["save"]["toast"].startswith("Not saved")


def test_after_a_rolled_back_save_the_card_has_the_robots_limits_and_keeps_the_edits_to_retry(r):
    assert r["after"]["robot"] == {"area_max_low_cfd_dis": 50, "path_max_low_cfd_dis": 10, "enable_advanced_fusion": True}
    assert r["after"]["edits"] == {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20} and not r["after"]["disabled"]


def test_reset_drops_the_edits_and_shows_the_robots_values(r):
    assert r["reset"] == {"edits": {}, "disabled": True, "resetHidden": True}
    assert r["shown"] == {"area": 50, "path": 10}


def test_typing_a_valid_value_turns_save_on_before_the_box_loses_focus(r):
    assert r["typing"] == {"disabled": False, "edits": {"path_max_low_cfd_dis": 12}}
    assert r["typedBack"] == {"disabled": True, "edits": {}}
