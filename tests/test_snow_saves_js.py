"""Map Studio's Snow tab saving (web/studio.js snowSettings, saveSnow): editable rows drawn like the mow settings, a
confirm before anything is sent, the toast with the robot backup's note, and a blocked save shown with its reason."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "snow_saves_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_editable_rows_are_the_mow_settings_rows_and_the_rest_stay_read_only(r):
    assert r["rows"] == [["pwrow stack", "Auger speed mode"], ["pwrow", "Auger minimum height"],
                         ["pwrow stack", "Overlap"]]                 # Not in the app: hidden without Fine control
    assert r["notes"] == ["On the robot: 1600 · Quiet or Power", "On the robot: 30 (about 3.2 cm)"]
    assert r["saveOff"] is True


def test_an_edit_enables_save_and_drops_the_robots_note_for_that_row(r):
    assert r["edits"] == {"first_clean_params.roller_speed": 1800, "first_clean_params.land_push_pod_place": 31}
    assert r["saveLabel"] == "Save 2 changes to the robot"
    assert r["notesAfterEdit"] == []


def test_save_asks_first_listing_each_change_and_sends_nothing_on_no(r):
    assert r["declined"] == {"asked": ["Save to robot"], "puts": 0}
    assert r["listed"] == ["First pass · Auger speed mode: 1600 → 1800", "First pass · Auger minimum height: 30 → 31"]


def test_save_sends_the_changes_and_says_what_happened(r):
    assert r["put"][0] == ["PUT", "/api/snow-settings/areas/7",
                           {"changes": {"first_clean_params.roller_speed": 1800,
                                        "first_clean_params.land_push_pod_place": 31}}]
    assert r["toast"] == ("Saved: the robot has the new settings (read back and checked). Backup made: Groundskeeper "
                          "before area 7.")
    assert r["editsAfter"] == {}


def test_a_refused_save_keeps_the_edits(r):
    assert r["failed"] == {"toast": "Not saved: a plan is running", "edits": {"gap": 0.3}}


def test_a_blocked_save_is_off_with_the_reason_on_screen(r):
    assert r["blocked"] == {"save": True, "line": ["Read-only now: map writing is switched off."], "option": True}
