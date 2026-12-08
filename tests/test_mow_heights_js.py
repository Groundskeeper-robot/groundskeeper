"""Map Studio's mow settings settled by a static read (web/studio.js settingRow's height stepper, restoreDefaults):
the stepper walks the mower head's table in 0.1 in steps and warns below 2.7 in, and Restore defaults asks first and
leaves an Undo that puts the whole earlier record back."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "mow_heights_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_the_height_stepper_walks_the_table(r):
    assert "3.3 in" in r["at"]["shown"]
    assert r["at"]["lower"] == 28 and r["at"]["higher"] == 22            # 3.2 in and 3.4 in


def test_below_the_apps_limit_the_warning_shows(r):
    assert "2.6 in" in r["low"] and "Yarbo advises against" in r["low"]


def test_in_metric_the_stepper_and_its_warning_are_in_cm(r):
    assert "8.4 cm" in r["metric"]["at"] and " in" not in r["metric"]["at"]
    assert "6.6 cm" in r["metric"]["low"] and "Below 6.9 cm: Yarbo advises against" in r["metric"]["low"]


def test_the_ends_of_the_table_stop_the_stepper(r):
    assert r["ends"] == [True, False, False, True]                      # 0.8 in: no lower; 4.0 in: no higher


def test_a_value_off_the_table_steps_onto_it(r):
    assert "stored 24" in r["off"]["shown"]
    assert r["off"]["lower"] == 25 and r["off"]["higher"] == 22


def test_restore_asks_posts_and_leaves_an_undo_of_the_whole_record(r):
    assert r["restore"]["asked"] == [["Restore defaults", True]]
    assert r["restore"]["post"] == ["POST", "/api/areas/7/settings/defaults", None]
    assert r["restore"]["toast"].startswith("Restored")
    assert r["restore"]["undo"] == {"put_back": 41}                    # the server's kept copy, never a record


def test_undo_restore_sends_the_record_and_is_then_spent(r):
    assert r["undo"]["put"] == ["PUT", "/api/areas/7/settings", {"put_back": 41}]
    assert r["undo"]["cleared"] is None


def test_undo_of_a_height_save_names_the_servers_copy_from_before_it(r):
    assert r["heightUndo"]["kept"] == {"first_clean_params.blade_height": 24, "_undo": 55}
    assert r["heightUndo"]["put"] == ["PUT", "/api/areas/7/settings",
                                      {"changes": {"first_clean_params.blade_height": 24}, "mower_head": 5, "undo": 55}]
