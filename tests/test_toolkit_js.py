"""The toolkit's helpers in web/app.js (ADR 0020, docs/dev/ui-design.md → Components), run in node against a small
fake DOM: tabs move with the arrow keys and keep focus across the redraw, the secret field never shows a saved value
and asks before Delete, a field's label and help are tied to its control, and the day and date words."""
import json
import shutil
import subprocess
from functools import cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@cache
def flow() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "toolkit_flow.cjs"), str(ROOT / "web" / "app.js")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_tabs_are_a_tablist_with_one_tab_in_the_tab_order():
    r = flow()
    assert r["tablist"] == ["tablist", "Pages", [["tab", "true", "0"], ["tab", "false", "-1"], ["tab", "false", "-1"]]]
    assert r["count"] == ["2"]


def test_arrow_keys_home_and_end_pick_a_tab_and_focus_follows_it_across_the_redraw():
    r = flow()
    assert r["left"] == ["c", "tab-c"]                 # Left from the first wraps to the last
    assert r["wrap"] == ["a", "tab-a"]                 # Right from the last wraps to the first
    assert r["end"] == ["c", "tab-c", "true", "-1"]
    assert r["picks"] == ["c", "a", "c", "a"]          # Home picked a; Tab is the browser's, not ours


def test_the_secret_field_is_masked_once_saved_and_never_shows_the_value():
    r = flow()
    assert r["secretUnset"] == ["Not set", ["ha-edit"], None, "Add token…"]
    assert r["secretEditing"][1:] == [["ha-input", "ha-save", "ha-cancel"], None, "password", "off", "ha-input"]
    assert r["secretEmpty"][2] == "Paste the Home Assistant token first."
    mask, keys, err, saved, focused = r["secretSaved"]
    assert set(mask) == {"•"} and keys == ["ha-edit", "ha-delete"] and err is None
    assert focused == "ha-edit"                        # Replace… takes focus from the gone Save
    assert saved == ["abc123"]                         # trimmed; and the mask is not the value
    assert "abc123" not in json.dumps({k: v for k, v in r.items() if k.startswith("secret") and k != "secretSaved"})


def test_a_failed_replace_keeps_the_box_and_the_old_key_and_cancel_goes_back():
    r = flow()
    assert r["secretFailed"][:4] == [None, ["ha-input", "ha-save", "ha-cancel"], "The server refused it.",
                                 "The old one stays until this one is saved."]
    assert r["secretCancel"][1:] == [["ha-edit", "ha-delete"], None, "ha-edit"]


def test_delete_asks_first_and_a_key_from_the_environment_has_no_delete():
    r = flow()
    assert r["secretKept"][1] == 0                     # answered no: nothing deleted
    assert r["secretDeleted"] == ["Not set", 1, "ha-edit"]   # Add… takes focus from the gone Delete…
    assert r["secretNoDelete"] == [["Key-edit"], ["From KEY in the container."]]


def test_a_refused_secret_keeps_focus_and_an_unset_one_says_where_one_comes_from():
    r = flow()
    assert r["secretFailed"][-2:] == ["ha-input", "zzz"]     # refused: back in the box, the text still there
    assert r["secretDeleteFailed"] == ["Not deleted.", "kb-delete"]
    assert r["secretOpen"] == [["kc-input", "kc-save", "kc-cancel"], ["From KC in the environment, when set."]]
    assert r["secretHint"] == [["From KC in the environment, when set."], [False]]
    assert r["secretToggles"] == [False, True, False]
    assert r["secretRefusedOpen"] == [False, True]      # closed while onsave ran, open again after the refusal
    assert r["secretSavedClosed"] == [False, False]


def test_a_field_ties_its_label_help_and_error_to_the_control():
    r = flow()
    assert r["fieldOne"] == [True, True, "From the ground.", False]
    assert r["fieldError"] == ["true", True, "alert", 0]     # the error replaces the help
    assert r["fieldGroup"] == ["group", True, 1, 0]          # a stepper is a labelled group, with its ⓘ


def test_stepper_bar_fold_note_tag_and_stale():
    r = flow()
    assert r["stepper"] == ["3×", True, False, [3], "Less passes"]
    assert r["bar"] == ["level warn", "3", "75%", "width:75.0%"]
    assert r["fold"] == ["fold", False, "4", [True]]         # the initial toggle event is not a change
    assert r["foldKey"] == [["SUMMARY", "ready-checks"]]   # fold({ key }) keys its summary (test_focus_js relies on it)
    assert r["note"] == ["alert", None]
    assert r["tags"] == ["tag info", "tag head h1", "Snow Blower"]
    assert r["stale"] == ["SVG", "#TEXT"]


def test_day_and_date_words():
    r = flow()
    assert r["day"] == ["Today", "Yesterday", True, "—"]
    assert r["date"] == [True, "—"]
