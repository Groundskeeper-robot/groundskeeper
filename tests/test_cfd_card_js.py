"""Robot → Settings → Driving without RTK (web/robotsettings.js cfdSpec in the shared settingsEditor), driven in node
with synthetic values: input checks, the Save button kept across edits, the changed mark, the longer-limit warning,
Cancel, what the save sends, and the card after a rollback and after a save."""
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
    assert {k: r["start"][k] for k in ("text", "disabled", "resetHidden")} == {
        "text": "Save to the robot", "disabled": True, "resetHidden": True}


def test_the_card_says_where_its_values_came_from_and_offers_refresh(r):
    assert r["start"]["src"].startswith("Read from the robot just now") and r["start"]["src"].endswith("Refresh")


def test_the_switches_the_app_sets_are_read_only_and_say_so(r):
    assert r["start"]["readOnly"]


def test_a_value_out_of_range_is_refused_and_the_box_shows_the_robots_value(r):
    assert "0 to 100 m" in r["range"]["toast"] and r["range"]["value"] == 50 and r["range"]["edits"] == {}


def test_a_value_off_the_rows_step_is_refused_and_whole_metres_are_taken(r):
    # 2.25 would be listed as 2.3 and saved as 2.2: never staged, typed or on blur
    assert r["step"]["edits"] == {} and r["step"]["value"] == 50 and "in steps of 1 m" in r["step"]["toast"]
    assert r["step"]["whole"] == {"area_max_low_cfd_dis": 3}


def test_typing_after_a_save_empties_the_live_region_in_place(r):
    assert r["typedAfterSave"] == {"region": True, "text": "", "result": None}


def test_every_redraw_leaves_the_live_region_in_place(r):
    assert r["liveKept"]


def test_when_the_old_values_could_not_be_put_back_the_card_reads_the_robot_again(r):
    note = "The old settings could not be put back."
    # the answer's rows (the read from before the put-back) are not used: the robot is read again and shown, and the
    # staged change is measured against that read
    assert r["restoreRead"]["read"] == 1 and r["restoreRead"]["result"].startswith(note)
    assert r["restoreRead"]["path"] == 7 and r["restoreRead"]["edits"] == {"path_max_low_cfd_dis": 5}
    # that read fails: the values from before stay, the note stays, and the staged change is not dropped
    assert r["restoreNoRead"]["read"] == 1 and r["restoreNoRead"]["result"].startswith(note)
    assert r["restoreNoRead"]["path"] == 10 and r["restoreNoRead"]["edits"] == {"path_max_low_cfd_dis": 5}
    assert r["restoreNoRead"]["readFailed"] == "no answer"


def test_an_edit_keeps_the_same_save_button_so_the_first_press_counts(r):
    assert r["edit"] == {"same": True, "text": "Save 1 change to the robot", "disabled": False, "resetHidden": False,
                         "marked": True, "has": True}


def test_cancel_sends_nothing_and_keeps_the_edit(r):
    assert r["cancel"]["asked"] == ["Save to the robot", False]          # shorter only: no danger style
    assert r["cancel"]["puts"] == 0 and r["cancel"]["edits"] == {"area_max_low_cfd_dis": 30}


def test_a_longer_limit_warns_and_the_save_says_what_the_page_showed(r):
    assert r["save"]["asked"] == ["Save to the robot", True] and r["save"]["warned"]
    assert r["save"]["title"] == "Save 2 changes to the robot?"
    assert r["save"]["body"] == {"changes": {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20},
                                 "expect": {"area_max_low_cfd_dis": 50, "path_max_low_cfd_dis": 10}}
    assert r["save"]["result"].startswith("The robot did not keep the change.")
    assert "put the old values back" in r["save"]["result"]


def test_after_a_rolled_back_save_the_card_has_the_robots_limits_and_keeps_the_edits_to_retry(r):
    assert r["after"]["robot"] == {"area_max_low_cfd_dis": 50, "path_max_low_cfd_dis": 10, "enable_advanced_fusion": True}
    assert r["after"]["edits"] == {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20} and not r["after"]["disabled"]


def test_reset_drops_the_edits_and_what_the_last_save_said(r):
    assert r["reset"] == {"edits": {}, "disabled": True, "resetHidden": True, "result": ""}
    assert r["shown"] == {"area": 50, "path": 10}


def test_typing_a_valid_value_turns_save_on_before_the_box_loses_focus(r):
    assert r["typing"] == {"disabled": False, "edits": {"path_max_low_cfd_dis": 12}}
    assert r["typedBack"] == {"disabled": True, "edits": {}}


def test_a_save_says_so_in_the_card_and_shows_the_robots_new_value(r):
    assert r["saved"] == {"result": "saved Saved 10:42 and read back: the robot has these.", "edits": {}, "shown": 40}


def test_the_result_is_announced_once_not_on_every_redraw(r):
    assert r["announcedOnce"] == {"region": True, "same": True,
                                  "text": "saved Saved 10:42 and read back: the robot has these."}


def test_a_card_that_changed_under_the_dialog_sends_nothing_and_says_why(r):
    tail = " Nothing was sent; check the values and Save again."
    assert r["readUnder"] == {"puts": 0, "edits": {"path_max_low_cfd_dis": 5},
                              "result": "Not saved. The robot's settings were being read again." + tail}
    assert r["heldNow"] == {"puts": 0, "edits": {}, "result": "Not saved. The robot has these values now." + tail}
    assert r["blockedUnder"] == {"puts": 0, "edits": {"path_max_low_cfd_dis": 5},
                                 "result": "Not saved. The robot must be on its charger." + tail}


def test_any_4xx_is_nothing_sent_and_keeps_the_edits(r):
    assert r["forbidden"] == {"result": "Not saved. Cross-site request refused. Nothing was sent.",
                              "edits": {"path_max_low_cfd_dis": 5}}
