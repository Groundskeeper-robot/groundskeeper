"""fillAround (web/app.js), the helper the robot settings editor redraws its card with: the live region it keeps is put
in once and never taken out and put back, so a screen reader does not lose what it was about to say. The real helper
runs on a small DOM (tests/mini_dom.cjs), not on a stand-in as in editor_sandbox.cjs."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "fill_around_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


def test_the_first_draw_puts_the_kept_node_between_the_two_groups(r):
    assert r["first"] == {"kids": ["p:head", "p:lead", "div:", "p:row 1"], "liveIn": True, "liveMoves": 1}


def test_redraws_replace_only_the_children_around_it_and_never_move_it(r):
    assert r["second"] == {"kids": ["p:head 2", "div:Saved.", "p:row A", "p:row B", "#text"], "liveMoves": 1,
                           "sameSaid": True}
    assert r["empty"] == {"kids": ["div:Saved."], "liveMoves": 1}
    assert r["single"] == {"kids": ["p:only before", "div:Saved."], "liveMoves": 1, "liveText": "Saved."}


def test_focus_on_a_redrawn_control_comes_back_by_its_data_key(r):
    assert r["focus"] == {"tag": "BUTTON", "key": "card:save", "text": "Save 2 changes", "isNew": True, "inBox": True,
                          "liveMoves": 1}


def test_focus_inside_the_kept_node_is_left_where_it_is(r):
    assert r["focusInLive"] == {"same": True, "liveMoves": 1}


def test_a_kept_node_taken_out_of_the_box_is_put_back(r):
    assert r["putBack"] == {"kids": ["p:back", "div:Dismiss"], "liveIn": True}
