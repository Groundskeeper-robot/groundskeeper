"""A run command the panel never answers (#339 review): after 20 s the page stops waiting (the emergency button, a
scheduled run's Start it, the start confirm's hold on Start), and says the command may have been sent, never that it
was not. A late answer is still shown. The real code from web/ops.js runs in Node (tests/send_timeout_flow.cjs)."""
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


def test_the_emergency_button_is_held_until_the_wait_is_over_then_let_go(r):
    assert r["emergHeld"] == {"sending": "resume", "done": False, "toasts": []}
    assert r["emergBefore"] == {"sending": "resume", "done": False}
    assert r["emergAfter"] == {"sending": None, "done": True, "toasts": [f"Resume: {MAY}"]}


def test_the_page_never_says_not_sent_when_it_does_not_know(r):
    for key in ("emergAfter", "pendingAfter", "confirmAfter"):
        assert not any("not sent" in t.lower() or "not started" in t.lower() for t in r[key]["toasts"])


def test_a_late_answer_is_still_shown(r):
    assert r["emergLate"] == {"toasts": ["Resume: done, the robot is mowing"], "sending": None}
    assert r["confirmLate"] == ["Network error"]


def test_an_answer_in_time_is_shown_and_its_wait_cleared(r):
    assert r["inTime"] == {"done": True, "toasts": ["Stop: not sent: control is off"], "waits": 0}


def test_a_scheduled_runs_start_it_is_let_go_too(r):
    assert r["pendingHeld"] == "pending-start"
    assert r["pendingAfter"] == {"sending": None, "done": True, "toasts": [f"Start Front lawn: {MAY}"]}


def test_the_confirms_hold_on_start_is_lifted(r):
    assert r["confirmHeld"] is True
    assert r["confirmAfter"] == {"held": False, "done": True, "toasts": [f"Start Front lawn: {MAY}"]}
