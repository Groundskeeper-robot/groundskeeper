"""Robot → Settings → Security, Sound and Find my Yarbo in the page (web/robotsettings.js): Security is read-only and
shows unknown as unknown, the child lock says why it is read-only off a Yarbo Mini, Sentry Mode on says what it holds;
Sound saves through the shared editor with what the page saw; Find my Yarbo plays and stops and claims no more than
that it was sent. tests/device_settings_flow.cjs runs the real page code in node against stubs; no browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def flow():
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "device_settings_flow.cjs")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_security_shows_what_the_robot_reports_and_unknown_as_unknown(flow):
    on, unknown = flow["securityOn"], flow["securityUnknown"]
    assert (on["sentry"], on["lock"], on["person"]) == ("on", "unknown", "on")
    assert (unknown["sentry"], unknown["lock"], unknown["person"]) == ("unknown", "off", "unknown")


def test_security_is_read_only_and_says_where_to_switch(flow):
    assert flow["securityOn"]["save"] is True                      # Save is disabled
    assert "switch them in the Yarbo app" in flow["securityOn"]["all"]


def test_the_child_lock_says_why_off_a_mini_and_not_on_one(flow):
    assert "only on a Yarbo Mini" in flow["securityOn"]["lockWhy"]
    assert "Mini" not in flow["securityUnknown"]["lockWhy"]


def test_sentry_on_says_what_the_panel_holds_and_what_still_works(flow):
    text = flow["securityOn"]["all"]
    assert "refuses runs" in text and "Stop, Pause and Return to dock still work" in text
    assert "refuses runs" not in flow["securityUnknown"]["all"]
    assert flow["securityOn"]["tip"] == 1


def test_find_my_yarbo_blocked_says_why_and_offers_nothing(flow):
    blocked = flow["findBlocked"]
    assert blocked["play"] is True and blocked["stop"] is True
    assert "Not now: map writing is switched off" in blocked["text"]


def test_find_my_yarbo_plays_and_stops_and_claims_only_a_send(flow):
    find = flow["find"]
    assert find["calls"] == [["POST", "/api/robot/find", {"play": True}], ["POST", "/api/robot/find", {"play": False}]]
    assert "Stop sent 10:42" in find["text"] and "does not say whether it played" in find["text"]
    assert find["same"] is True                                    # redrawn in place: focus is not lost


def test_sound_saves_the_changes_with_what_the_page_saw(flow):
    sound = flow["sound"]
    assert sound["put"] == ["PUT", "/api/robot/sound", {"changes": {"volume": 60, "voice_locale": "japanese"},
                                                         "expect": {"volume": 40, "voice_locale": "en_amanda"}}]
    assert sound["asked"]["items"] == ["Volume: 40% → 60%", "Voice: English (Amanda) → Japanese"]
    assert "puts the old ones back" in sound["asked"]["text"]
    assert sound["edits"] == {} and "read back" in sound["text"]


def test_a_robot_that_did_not_answer_shows_what_it_last_reported_and_when(flow):
    quiet = flow["quiet"]
    assert quiet["sentry"] == "off" and "The robot did not answer: last reported 300 s ago" in quiet["all"]
    assert quiet["src"] == "stale" and "Could not load" not in quiet["all"]
    assert "The robot did not answer: it has reported none of these yet" in flow["quietNone"]
