"""Map Studio's plan editor (web/studio.js planPickRule, planEditor) and the panel's confirm dialog (web/app.js
confirmDialog). A plan with a sidewalk is a snow plan: with a sidewalk picked, an area not for the snow blower is
switched off with a reason on screen, and the other way round; an area with no labels (or none read) stays allowed."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "plan_editor_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_nothing_picked_switches_nothing_off(r):
    assert r["nothing"]["off"] == [] and r["nothing"]["why"] == [] and r["nothing"]["send"] is False


def test_a_sidewalk_switches_off_the_areas_not_for_the_snow_blower(r):
    # Back lawn (lawn mower) goes off; Drive (snow), Side strip (no labels) and Patio (not read) stay allowed
    assert r["walk"]["off"] == ["plan:areas:11"] and r["walk"]["why"] == [r["rule"]] and r["walk"]["send"]
    assert r["snow"]["off"] == ["plan:areas:11"] and r["snow"]["send"]


def test_a_mow_area_switches_off_the_sidewalks(r):
    assert r["mow"]["off"] == ["plan:sidewalks:40"]
    assert r["mow"]["why"] == ["A plan with a sidewalk is a snow plan, and Back lawn is not for the snow blower."]


def test_a_mixed_plan_from_elsewhere_can_be_fixed_but_not_sent(r):
    assert r["both"]["off"] == [] and r["both"]["send"] is False
    assert r["both"]["why"] == ["A plan with a sidewalk is a snow plan: take out Back lawn or the sidewalks."]


def test_the_rows_show_their_heads_and_the_sidewalks_section_only_when_there_are_some(r):
    assert r["nothing"]["tags"] == ["Lawn mower", "Snow blower", "Snow blower"]       # areas 11, 12; sidewalk 40
    assert r["nothing"]["sidewalkHead"] == 1 and r["noWalks"]["sidewalkHead"] == 0
    assert r["walk"]["sendLabel"] == "Send to robot…"                                  # it opens the dialog


def test_the_confirm_dialog_is_labelled_modal_and_starts_on_cancel(r):
    d = r["dialog"]
    assert (d["role"], d["modal"], d["labelled"]) == ("dialog", "true", "dialog-title")
    assert d["title"] == "Send “Snow walk” to the robot?"
    assert d["buttons"] == [["Send to robot", "btn pri"], ["Cancel", "btn"]]         # the action first
    assert d["inert"] and d["focus"] == "Cancel"


def test_esc_closes_it_and_gives_focus_back(r):
    d = r["dialog"]
    assert d["esc"] is False and d["after"] == {"open": False, "inert": False, "focusBack": True, "keys": 0}


def test_the_action_confirms_a_danger_one_is_red_and_a_click_outside_cancels(r):
    d = r["dialog"]
    assert d["dangerClass"] == "btn danger" and d["action"] is True
    assert d["insideStaysOpen"] and d["outside"] is False
