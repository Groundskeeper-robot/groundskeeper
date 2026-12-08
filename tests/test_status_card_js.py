"""Live's status card at rest: kept for what charging says (a problem or a no-charging period), a firmware update, an
error, a run or an emergency stop that is on (#236); left out when it would only repeat the state (web/app.js
statusCardShown, #248)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


def shown() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "status_card_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_a_scheduled_no_charging_period_keeps_the_card_on_the_dock():
    r = shown()
    assert r["noChargePeriod"] is True
    assert r["idleNoChargePeriod"] is True


def test_charging_problems_firmware_errors_and_runs_keep_it():
    r = shown()
    assert r["failed"] is True and r["hot"] is True
    assert r["ota"] is True and r["error"] is True and r["run"] is True and r["mowing"] is True


def test_plain_rest_leaves_it_out():
    r = shown()
    assert r["docked"] is False
    assert r["charging"] is False
    assert r["idle"] is False


def test_follow_me_or_a_waypoint_drive_standing_still_keeps_it():
    r = shown()
    assert r["followStill"] is True and r["waypointStill"] is True


def test_an_emergency_stop_that_is_on_keeps_the_card_and_off_or_unknown_does_not():
    r = shown()
    assert r["stopPressed"] is True and r["stopLocked"] is True
    assert r["stopOff"] is False and r["stopUnknown"] is False and r["stopOdd"] is False


def test_health_says_unknown_for_an_unknown_emergency_stop_never_off():
    t = shown()["text"]
    assert t["off"] == "off"
    assert t["pressed"].startswith("coral:pressed") and "pull the stop button" in t["pressed"]
    assert t["locked"].startswith("coral:locked") and "Yarbo app" in t["locked"]
    for k in ("unknown", "odd", "missing"):
        assert t[k].startswith("muted:unknown"), k
    assert "state 2" in t["odd"]


def test_healths_drift_line_follows_the_report_both_ways_only_when_it_changes():
    assert shown()["driftRow"] == ["Map drift: none reported", "Map drift: drift reported", "Map drift: none reported",
                                   "Map drift: not known"]


def test_healths_drift_line_is_right_after_leaving_and_coming_back():
    r = shown()
    assert r["reopened"] == "Map drift: none reported"
    assert r["afterReopen"] == ["Map drift: drift reported", "Map drift: drift reported"]
