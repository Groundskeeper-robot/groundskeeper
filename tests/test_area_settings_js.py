"""Map Studio's settings per head (web/studio.js headSettings): the robot keeps each head's settings in a record of its
own, so a feature shows a tab per head it can be used with (Mow / Blow / Snow) and none when there is one. An area's
heads are its labels; a pathway can be used with any of them. The open tab follows the head on the robot."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "area_settings_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_one_head_has_no_tabs_and_shows_only_its_settings(r):
    assert r["snow"] == {"tabs": [], "open": "headnote-1"}          # a snow blower area: no mow settings
    assert r["mower"] == {"tabs": [], "open": "mow"}
    assert r["cover"] == {"tabs": [], "open": "headnote-4"}


def test_no_labels_or_labels_not_read_keep_the_mow_settings(r):
    # (no labels: not tied to another head; not read: the server checks the area's record and keeps it read-only)
    assert r["none"]["open"] == "mow" and r["unread"]["open"] == "mow"


def test_an_area_for_several_heads_has_a_tab_each_and_opens_the_attached_ones(r):
    assert r["mowAndBlow"] == {"tabs": ["Mow", "Blow"], "open": "mow"}      # snow attached, not one of them: first
    assert r["allThree"] == {"tabs": ["Mow", "Blow", "Snow"], "open": "headnote-1"}


def test_a_pathway_has_every_tab_and_a_picked_one_stays(r):
    assert r["pathway"] == {"tabs": ["Mow", "Blow", "Snow"], "open": "headnote-1"}
    assert r["pathwayAfterMow"] == "mow"
    assert r["pathwayMowerPro"] == "mow"                             # Mower Pro is a lawn mower
