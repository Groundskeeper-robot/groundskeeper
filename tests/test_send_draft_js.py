"""Save to the robot (web/studio.js sendDraft): the apply request carries the draft stamp the person confirmed. An edit
queued behind a confirm dialog (a rename fired by a field losing focus when it opens) can replace the draft while the
dialog is up; the server must then refuse the stale stamp (409) instead of writing steps nobody saw."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "send_draft_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_a_draft_changed_while_the_first_dialog_is_open_is_sent_with_the_confirmed_stamp(r):
    # the old stamp, so the server answers 409 and the panel reloads; allow_big matches what was confirmed (nothing big)
    assert r["edited"] == {"dialogs": 1, "bases": ["stamp-1"], "allowBig": [False]}


def test_a_draft_changed_while_the_big_changes_dialog_is_open_is_sent_with_the_confirmed_stamp(r):
    assert r["editedSecond"] == {"dialogs": 2, "bases": ["stamp-1"], "allowBig": [True]}


def test_an_unchanged_draft_is_sent_with_its_stamp(r):
    assert r["steady"] == {"bases": ["stamp-1"], "allowBig": [True], "url": "/api/studio/draft/apply"}


def test_the_send_names_the_changes_the_dialog_showed(r):
    # the server refuses any step not among them (app/mapwrite.py write(confirmed=...))
    assert r["confirmed"] == {"steady": ["Add a no-go zone", "Grow an area by half"], "edited": ["Add a no-go zone"]}
