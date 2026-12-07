"""Robot → Settings → Snow preferences (web/robotsettings.js snowSpec in the shared settingsEditor), driven in node
with synthetic values: the switch stored the other way round, read-only rows, what Save asks and sends, Cancel, what
the card says after each kind of save, and its states."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "snow_prefs_card_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_save_is_off_until_something_changes(r):
    assert r["start"]["save"] == "Save to the robot" and r["start"]["disabled"] is True and r["start"]["resetHidden"]


def test_auger_in_work_plan_reads_on_when_the_robot_stores_false(r):
    assert r["start"]["augerSwitchOn"] is True
    assert r["inverted"]["edits"] == {"plan_roller_stop": True} and r["inverted"]["save"] == "Save 1 change to the robot"
    assert r["inverted"]["has"]                                   # the changed row says what the robot has
    assert r["back"] == {"edits": {}, "disabled": True}


def test_the_intake_stepper_moves_in_the_apps_steps(r):
    assert r["start"]["stepper"] == [30, 55, 5]


def test_a_row_the_app_would_hide_has_no_control_but_shows_its_value(r):
    assert r["start"]["readOnlyRow"] and r["start"]["throwText"]


def test_cancel_sends_nothing_and_keeps_the_edit(r):
    assert r["cancel"]["puts"] == 0 and r["cancel"]["edits"] == {"close_roller_battery": 14}
    assert r["cancel"]["danger"] is False and r["cancel"]["items"] == ["Turn off auger at battery: 12% → 14%"]


def test_the_verb_is_save_to_the_robot(r):
    assert r["cancel"]["action"] == "Save to the robot" and r["cancel"]["title"] == "Save 1 change to the robot?"


def test_anti_freeze_on_asks_with_the_danger_dialog_and_sends_confirm(r):
    assert r["save"]["danger"] is True and r["save"]["warned"]
    assert r["save"]["body"] == {"changes": {"close_roller_battery": 14, "anti_freeze_ctl": True},
                                 "expect": {"close_roller_battery": 12, "anti_freeze_ctl": False}, "confirm": True}
    assert "read back" in r["save"]["result"] and r["save"]["edits"] == {}
    assert r["save"]["shown"] == 14 and r["save"]["antiOn"] is True


def test_a_refused_save_says_why_in_the_card_and_keeps_the_edit(r):
    assert "kept different values" in r["refused"]["result"] and r["refused"]["edits"] == {"close_roller_battery": 11}
    assert r["refused"]["result"].startswith("The robot did not keep the change.")


def test_a_failed_put_back_says_so_and_offers_refresh(r):
    assert r["notRestored"]["result"].startswith("The old settings could not be put back.")
    assert "Yarbo app" in r["notRestored"]["result"] and r["notRestored"]["refresh"]


def test_a_save_that_opens_a_row_shows_it_editable_at_once(r):
    assert r["opened"] == {"throwEditable": True, "edits": {}}


def test_a_save_that_could_not_be_checked_says_so_and_reads_again(r):
    assert r["unverified"]["result"].startswith("Saved, but not checked") and r["unverified"]["calls"] == ["PUT", "GET"]
    assert r["unverified"]["shown"] == 13 and r["unverified"]["edits"] == {}


def test_a_refusal_before_any_send_says_nothing_was_sent_and_the_card_reads_again(r):
    assert r["refused409"]["result"] == "Not saved. The robot must be on its charger. Nothing was sent."
    assert r["refused409"]["edits"] == {"close_roller_battery": 11} and r["refused409"]["calls"] == ["PUT", "GET"]


def test_a_lost_answer_says_the_result_is_unknown_and_reads_again_without_sending_twice(r):
    assert "may have changed" in r["lost"]["result"] and "Not saved" not in r["lost"]["result"]
    assert r["lost"]["calls"] == ["PUT", "GET"] and r["lost"]["edits"] == {} and r["lost"]["shown"] == 11


def test_refresh_clears_the_last_result_and_keeps_an_edit_the_robot_does_not_hold(r):
    assert r["refreshed"] == {"result": "", "edits": {"close_roller_battery": 13}}


def test_a_blocked_card_is_read_only_and_says_why(r):
    assert r["blocked"] == {"controls": 0, "disabled": True, "why": True}


def test_a_failed_load_is_an_error_with_try_again(r):
    assert r["error"]["kind"] == "error" and "Could not load the preferences" in r["error"]["text"]
    assert r["error"]["retry"] == "function"


def test_offline_keeps_the_last_values_read_only_and_saves_nothing(r):
    assert r["offline"] == {"note": True, "controls": 0, "disabled": True, "why": True, "kept": True, "stale": "stale"}
