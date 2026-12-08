"""A run command the panel never answers (#339 review): after 20 s the page says the command may have been sent, never
that it was not, and keeps holding it (the emergency button, a scheduled run's Start it, the start confirm's hold on
Start) until the answer comes, so a send can't be repeated while the first may still be going. Stop still goes while
one is held. A late answer is still shown. The real code from web/ops.js runs in Node (tests/send_timeout_flow.cjs)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI

MAY = "may have been sent. The panel did not answer in 20 s; check the robot and Events before sending it again."


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "send_timeout_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_the_wait_is_twenty_seconds(r):
    assert r["wait"] == 20000


def test_the_emergency_button_stays_held_past_the_wait_until_answered(r):
    assert r["emergHeld"] == {"sending": "resume", "done": False, "toasts": []}
    assert r["emergBefore"] == {"sending": "resume", "done": False}
    assert r["emergAfter"] == {"sending": "resume", "done": False, "toasts": [f"Resume: {MAY}"]}
    assert r["emergStill"] == {"sending": "resume", "done": False}
    assert r["emergAgain"] == 0


def test_stop_still_goes_while_a_send_is_held_and_does_not_lift_it(r):
    assert r["stopWhileHeld"] == {"sent": 1, "cmd": "stop"}
    assert r["stopAnswered"] == {"done": True, "sending": "resume", "toasts": ["Stop: done, the robot stopped"]}
    assert r["stopWhilePending"] == "stop"
    assert r["stopPendingAnswered"] == {"done": True, "sending": "pending-start"}
    assert r["confirmStop"] == "stop"
    assert r["confirmStopAnswered"] == {"done": True, "held": True}


def test_the_page_never_says_not_sent_when_it_does_not_know(r):
    for key in ("emergAfter", "pendingAfter", "confirmAfter"):
        assert not any("not sent" in t.lower() or "not started" in t.lower() for t in r[key]["toasts"])


def test_a_late_answer_is_shown_and_lets_go(r):
    assert r["emergLate"] == {"toasts": ["Resume: done, the robot is mowing"], "sending": None, "done": True}
    assert r["pendingLate"] == {"sending": None, "held": False, "done": True,
                                "toasts": ["Not started: the robot is not docked"]}
    assert r["confirmLate"] == {"toasts": ["Network error"], "held": False, "done": True, "blocks": False}


def test_an_answer_in_time_is_shown_and_its_wait_cleared(r):
    assert r["inTime"] == {"done": True, "toasts": ["Stop: not sent: control is off"], "waits": 0}


def test_a_scheduled_runs_start_it_stays_held_past_the_wait(r):
    assert r["pendingHeld"] == "pending-start"
    assert r["pendingAfter"] == {"sending": "pending-start", "held": True, "done": False,
                                 "toasts": [f"Start Front lawn: {MAY}"]}


def test_the_confirms_hold_on_start_stays_past_the_wait(r):
    assert r["confirmHeld"] is True
    assert r["confirmAfter"] == {"held": True, "done": False, "toasts": [f"Start Front lawn: {MAY}"],
                                 "blocks": [True, True, False], "startIt": True}
