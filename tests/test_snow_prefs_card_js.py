"""Robot → Health → Snow blower preferences (web/app.js snowPrefsCard), driven in node with synthetic values: the
switch stored the other way round, read-only rows, what Send asks and sends, Cancel, a refusal and the states."""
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


def test_send_is_off_until_something_changes(r):
    assert r["start"]["send"] == "Send to robot" and r["start"]["disabled"] is True and not r["start"]["reset"]


def test_auger_in_work_plan_reads_on_when_the_robot_stores_false(r):
    assert r["start"]["augerSwitchOn"] is True
    assert r["inverted"]["edits"] == {"plan_roller_stop": True} and r["inverted"]["send"] == "Send 1 change to robot"
    assert r["back"] == {"edits": {}, "disabled": True}


def test_the_intake_stepper_moves_in_the_apps_steps(r):
    assert r["start"]["stepper"] == [30, 55, 5]


def test_a_row_the_app_would_hide_has_no_control_but_shows_its_value(r):
    assert r["start"]["readOnlyRow"] and r["start"]["throwText"]


def test_cancel_sends_nothing_and_keeps_the_edit(r):
    assert r["cancel"]["puts"] == 0 and r["cancel"]["edits"] == {"close_roller_battery": 14}
    assert r["cancel"]["danger"] is False and r["cancel"]["items"] == ["Turn off auger at battery: 12% → 14%"]


def test_anti_freeze_on_asks_with_the_danger_dialog_and_sends_confirm(r):
    assert r["save"]["danger"] is True and r["save"]["warned"]
    assert r["save"]["body"] == {"changes": {"close_roller_battery": 14, "anti_freeze_ctl": True},
                                 "expect": {"close_roller_battery": 12, "anti_freeze_ctl": False}, "confirm": True}
    assert r["save"]["toast"].startswith("Sent") and r["save"]["edits"] == {}
    assert r["save"]["shown"] == 14 and r["save"]["antiOn"] is True


def test_a_refused_save_says_why_and_keeps_the_edit(r):
    assert "kept different values" in r["refused"]["toast"] and r["refused"]["edits"] == {"close_roller_battery": 11}


def test_a_save_that_opens_a_row_shows_it_editable_at_once(r):
    assert r["opened"] == {"throwEditable": True, "edits": {}}


def test_a_send_that_could_not_be_checked_says_so_and_reads_again(r):
    assert r["unverified"]["toast"].startswith("Sent, but not checked") and r["unverified"]["calls"] == ["PUT", "GET"]
    assert r["unverified"]["shown"] == 13 and r["unverified"]["edits"] == {}


def test_a_refusal_before_any_send_is_not_sent_and_the_card_reads_again(r):
    assert r["refused409"]["toast"] == "Not sent: the robot must be on its charger"
    assert r["refused409"]["edits"] == {"close_roller_battery": 11} and r["refused409"]["calls"] == ["PUT", "GET"]


def test_a_lost_answer_says_the_result_is_unknown_and_reads_again_without_sending_twice(r):
    assert "may have changed" in r["lost"]["toast"] and "Not sent" not in r["lost"]["toast"]
    assert r["lost"]["calls"] == ["PUT", "GET"] and r["lost"]["edits"] == {} and r["lost"]["shown"] == 11


def test_a_blocked_card_is_read_only_and_says_why(r):
    assert r["blocked"] == {"controls": 0, "disabled": True, "why": True}


def test_a_failed_load_is_an_error_with_try_again(r):
    assert r["error"]["kind"] == "error" and "Could not load the preferences" in r["error"]["text"]
    assert r["error"]["retry"] == "function"
