"""Robot → Settings (web/robotsettings.js): the robot's own settings have one home, a fourth Robot tab with its own
addresses, built from the one settings editor (settingsEditor in web/app.js); Health keeps what the robot reports."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
RS = (WEB / "robotsettings.js").read_text(encoding="utf-8")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def _health() -> str:
    a = APP.index("async function renderHealth(")
    return APP[a:APP.index("\n}\n", a)]


def test_settings_is_a_fourth_robot_tab_with_its_own_address():
    assert '["robotsettings", "Settings"]' in APP
    assert 'TAB_HASH = { robotsettings: "robot/settings" }' in APP
    assert 'if (name === "robot" && sub === "settings") [name, sub] = ["robotsettings", more];' in APP
    assert '<div class="view" id="p-robotsettings" hidden></div>' in INDEX


def test_the_page_loads_after_settings_js_whose_helpers_it_uses():
    scripts = re.findall(r'<script src="/([a-z0-9]+)\.js"></script>', INDEX)
    assert scripts.index("robotsettings") == scripts.index("settings") + 1


def test_its_sections_are_the_settings_that_exist_today():
    assert re.findall(r'^\s*\["([a-z]+)", "', RS, re.M) == ["snow", "blower", "trimmer", "security", "sound",
                                                            "charging", "rtk"]


def test_health_no_longer_edits_the_robots_settings():
    health = _health()
    assert "cfdCard" not in APP and "snowPrefsCard" not in APP
    assert "settingsEditor" not in health and "networkCard()" in health and "restartRow(" in health


def test_every_section_is_one_shared_editor_and_saves_once():
    assert RS.count("settingsEditor(") == 1                 # rsEditor: one per section, kept across sections
    assert "putJSON(" in RS and RS.count("putJSON(") == 6     # the six saves (the two heads' share one), each only
    #                                                          from the editor's Save; the replay is a POST of its own
    assert RS.count("postJSON(") == 3                        # Find my Yarbo, the identity replay and one period
    end = APP.index("const popover = ")
    editor = APP[APP.index("function settingsEditor(", end):]
    editor = editor[:editor.index("\n/* -----")]
    assert editor.count("spec.write(") == 1 and "confirmDialog({" in editor
    assert 'action: "Save to the robot"' in editor


def test_the_save_result_is_announced_in_the_card():
    editor = APP[APP.index("function settingsEditor("):]
    # a polite live region (liveRegion, web/app.js; its role and aria-live are tested in tests/test_live_regions.py)
    assert 'liveRegion({ class: "edresult" })' in editor


def test_the_snow_section_shows_only_with_the_snow_blower_on():
    assert "Shows while the snow blower is the head on the robot." in RS
    assert "snow: [\"Snow blower preferences\"" in RS and "(t) => t === SNOW_BLOWER" in RS
    assert "if (headAway(id, rset.head)) {" in RS


@pytest.mark.node                  # tests/conftest.py: skipped without node, fails in CI
def test_a_blinking_head_reading_keeps_the_snow_editor_its_changes_and_a_save_on_its_way():
    out = subprocess.run([shutil.which("node"), str(WEB.parent / "tests" / "robot_settings_head_flow.cjs")],
                         capture_output=True,
                         encoding="utf-8", timeout=60, check=True).stdout
    r = json.loads(out)
    assert r["blink"]["kept"] and r["blink"]["status"] == ["a", "1 change not saved"]
    assert "1 change waits for it to come back." in r["blink"]["text"]
    assert r["back"] == {"same": True, "made": 1, "edits": {"close_roller_battery": 14}, "shown": True}
    assert r["saving"]["kept"] and "A save is on its way" in r["saving"]["text"]
    assert "delete rset.eds" not in RS
    # the section links keep their data-key while the caption changes, so fill() gives focus back to the same link
    assert [k for k, _ in r["navKeys"]["before"]] == [k for k, _ in r["navKeys"]["after"]] == [
        "rs:snow", "rs:blower", "rs:trimmer", "rs:security", "rs:sound", "rs:charging", "rs:rtk"]
    assert r["navKeys"]["before"][0][1] != r["navKeys"]["after"][0][1]
    # Sound is green only when its on/off and volume are both known
    assert r["sound"]["known"] == ["g", "on · 60%"]
    assert r["sound"]["noVolume"][0] == r["sound"]["noSound"][0] == "m"
