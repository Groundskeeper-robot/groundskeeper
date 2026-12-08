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
    assert r["snow"] == {"tabs": [], "open": "snow"}                # a snow blower area: its snow settings, no mow ones
    assert r["mower"] == {"tabs": [], "open": "mow"}
    assert r["cover"] == {"tabs": [], "open": "cover"}               # a Smart Cover area: its settings, read only (#321)


def test_no_labels_or_labels_not_read_keep_the_mow_settings(r):
    # (no labels: not tied to another head; not read: the server checks the area's record and keeps it read-only)
    assert r["none"]["open"] == "mow" and r["unread"]["open"] == "mow"


def test_an_area_for_several_heads_has_a_tab_each_and_opens_the_attached_ones(r):
    assert r["mowAndBlow"] == {"tabs": ["Mow", "Blow"], "open": "mow"}      # snow attached, not one of them: first
    assert r["allThree"] == {"tabs": ["Mow", "Blow", "Snow"], "open": "snow"}


def test_a_pathway_has_every_tab_and_a_picked_one_stays(r):
    assert r["pathway"] == {"tabs": ["Mow", "Blow", "Snow", "Smart Cover"], "open": "snow"}
    assert r["pathwayAfterMow"] == "mow"
    assert r["pathwayMowerPro"] == "mow"                             # Mower Pro is a lawn mower


def test_a_snow_blower_sidewalk_shows_the_snow_settings_and_a_patrol_line_the_smart_covers(r):
    assert r["walk"] == {"tabs": [], "open": "snow"}
    assert r["patrol"] == {"tabs": [], "open": "cover"}


def test_the_tabs_are_a_tablist_with_one_tab_in_the_tab_order(r):
    # Mow, Blow, Snow, Smart Cover with the snow blower attached: Snow is open, the only tab reached with Tab, and no
    # toggle state
    assert r["tabAttrs"] == [["false", "-1", None], ["false", "-1", None], ["true", "0", None], ["false", "-1", None]]
    assert r["panel"] == "Snow settings" and r["listLabel"] == "Settings for each head"


def test_the_head_tabs_are_the_toolkits_tabs_in_each_heads_colour(r):
    assert r["cls"] == ["tab headtag h3", "tab headtag h2", "tab headtag h1", "tab headtag h4"]


def test_arrow_keys_move_between_the_tabs_and_open_the_one_moved_to(r):
    assert r["right"] == {"focused": "headtab-4", "prevented": True}     # from Snow to Smart Cover
    assert r["afterRight"] == "cover"
    assert r["wrapRight"] == "headtab-3" and r["afterWrap"] == "mow"     # from the last: round to Mow
    assert r["left"] == "headtab-4"                                       # from Mow, round to the last
    assert r["end"] == "headtab-4"
    assert r["other"] == {"focused": None, "prevented": False}                        # other keys are left alone
