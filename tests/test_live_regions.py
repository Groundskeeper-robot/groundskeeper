"""Live regions (#315, docs/dev/ui-design.md → Accessibility): one helper says what changed (announce, liveRegion in
web/app.js), only when it is new; the status stream says a run starting or ending, a guard pausing or docking the
robot, an error and a run waiting for a yes (statusAnnouncements, web/ops.js); and no page writes aria-live itself."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


@pytest.fixture(scope="module")
def r() -> dict:
    out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "live_regions_flow.cjs")],
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    return json.loads(out)


@pytest.mark.node
def test_a_live_region_is_polite_unless_urgent(r):
    assert r["polite"] == {"tag": "DIV", "class": "edresult", "role": "status", "aria-live": "polite"}
    assert r["urgent"] == {"tag": "DIV", "role": "alert", "aria-live": "assertive"}
    assert r["output"]["tag"] == "OUTPUT" and r["output"]["aria-live"] == "polite"


@pytest.mark.node
def test_announce_fills_the_pages_region_a_moment_after_making_it(r):
    region = {"class": "srlive", "role": "status", "aria-live": "polite"}
    assert r["madeEmpty"] == [{**region, "text": ""}]
    assert r["madeFilled"] == [{**region, "text": "A run started."}]


@pytest.mark.node
def test_announce_says_only_what_is_new(r):
    assert r["repeat"] == "" and r["nothing"] == ""
    assert r["next"] == {"text": "The run ended.", "same": True, "timers": 0}
    assert [x["role"] for x in r["both"]] == ["status", "alert"]
    assert r["both"][1]["text"] == "Rain guard paused the robot."


@pytest.mark.node
def test_the_same_text_is_said_again_after_a_quiet_spell_or_a_different_text(r):
    armed = "Armed: tap Stop again."
    assert r["redrawQuiet"] == armed                                  # the first time, still there
    assert r["stillQuiet"] == {"text": armed, "said": armed}           # redrawn within 5 s: not forgotten
    assert r["forgot"] == {"text": "", "said": ""}
    assert r["again"] == armed and r["afterOther"] == armed


def test_live_updates_say_each_status_change_once():
    # The status stream announces from the previous and the new status before it keeps the new one; a second call
    # after that compared the new status with itself and could never say anything.
    src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert src.count("statusAnnouncements(state.status, s)") == 1


@pytest.mark.node
def test_a_run_starting_or_ending_is_said_once(r):
    assert r["first"] == [] and r["same"] == [] and r["stillOn"] == []
    assert r["started"] == ["A run started."] and r["nextRun"] == ["A run started."]
    assert r["ended"] == ["The run ended."]


@pytest.mark.node
def test_a_guard_that_acts_is_said_at_once_and_seeing_alone_is_not(r):
    assert r["guardPaused"] == ["!Rain guard paused the robot: rain 2.0 mm/h."]
    assert r["guardDocked"] == ["!Rain guard sent the robot to its dock: rain 2.0 mm/h."]
    assert r["guardStill"] == [] and r["guardSeeing"] == []


@pytest.mark.node
def test_an_error_and_a_waiting_run_are_said(r):
    assert r["error"] == ["!The robot reports an error (code 31)."] and r["errorStill"] == []
    assert r["waiting"] == ["A run is waiting for you to start it: Front lawn."]


def _code(text: str) -> str:
    return re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)


@pytest.mark.parametrize("p", sorted(WEB.glob("*.js")), ids=lambda p: p.name)
def test_no_page_writes_a_live_region_by_hand(p):
    """A region rebuilt by a redraw says nothing, or everything again: pages use announce() or liveRegion()."""
    code = _code(p.read_text(encoding="utf-8"))
    if p.name == "app.js":                          # the helpers themselves, and the parts made only in app.js
        code = code.replace(code[code.index("function liveRegion("):code.index("const popover = ")], "")
        hits = re.findall(r'"aria-live"', code)
    else:
        hits = re.findall(r'"aria-live"|\brole:\s*"(?:status|alert)"', code)
    assert not hits, f"web/{p.name}: {len(hits)} live region(s) by hand; use announce() or liveRegion() (app.js)"


def test_the_page_itself_has_no_live_region_but_the_toast():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "aria-live" not in html
    assert re.findall(r'role="(?:status|alert)"', html) == ['role="status"'] and 'id="toast"' in html
