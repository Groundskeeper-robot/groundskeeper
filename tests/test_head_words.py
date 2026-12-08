"""The panel's words follow the head (#134): a mower mows, the snow blower clears, and no head, another head or one
that is not known get words true of every job. A run's page speaks for the head the run was driven with; Live, the
state, the alerts and Health for the head on the robot. Mower-only tiles (blade motors, blade load) show for a mower
only. All synthetic."""
import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import control, scheduler, telemetry
from app.runs import ACTIVITY_LABELS, activity_label
from tests.test_poses import _recorder
from tests.test_runs import _alert_ops

ROOT = Path(__file__).resolve().parent.parent
needs_node = pytest.mark.node      # tests/conftest.py: skipped without node, fails in CI

MOWER, MOWER_PRO, LAWN_MINI, SNOW, NO_HEAD, SMART_COVER, UNKNOWN = 3, 5, 10, 1, 0, 4, 7
WORKING = {"StateMSG": {"on_going_planning": 1, "planning_paused": 0, "on_going_recharging": 0, "charging_status": 0,
                        "working_state": 1}, "WheelSpeedMSG": {"left": 0.4, "right": 0.4}}
PAUSED = {"StateMSG": {"on_going_planning": 0, "planning_paused": 1}, "WheelSpeedMSG": {"left": 0, "right": 0}}


def test_a_mower_mows_and_the_snow_blower_clears():
    for head in (MOWER, MOWER_PRO, LAWN_MINI):
        assert telemetry.head_words(head) == {"doing": "mowing", "done": "mowed", "run": "mow", "runs": "mows"}
    assert telemetry.head_words(SNOW) == {"doing": "clearing", "done": "cleared", "run": "snow run",
                                          "runs": "snow runs"}


@pytest.mark.parametrize("head", [NO_HEAD, 2, SMART_COVER, 11, 99, UNKNOWN, None, "1", 1.0, True])
def test_no_head_another_head_and_an_unknown_one_get_words_true_of_every_job(head):
    assert telemetry.head_kind(head) == "other"
    assert telemetry.head_words(head) == {"doing": "working", "done": "covered", "run": "run", "runs": "runs"}


def test_the_heads_are_grouped_the_same_for_the_words_and_the_run_rules():
    # One grouping: a mower added to one table and not the other would be worded as a mower and ruled as another head
    assert telemetry.MOWER_HEADS == scheduler.HEADS["mower"] and telemetry.SNOW_HEADS == scheduler.HEADS["snow"]
    assert telemetry.SNOW_HEADS == {control.SNOW_BLOWER}
    assert telemetry.MOWER_HEADS <= telemetry.HEAD_TYPES.keys() and telemetry.SNOW_HEADS <= telemetry.HEAD_TYPES.keys()


def test_only_the_plans_own_work_is_worded_by_the_head():
    assert activity_label("mowing", SNOW) == "clearing" and activity_label("mowing", MOWER_PRO) == "mowing"
    assert activity_label("mowing") == activity_label("mowing", NO_HEAD) == "working"
    for act, label in ACTIVITY_LABELS.items():
        if act != "mowing":
            assert activity_label(act, SNOW) == activity_label(act, MOWER_PRO) == label
    assert activity_label("something new", SNOW) == "something new"


@pytest.mark.parametrize("head,state", [(MOWER_PRO, "mowing"), (SNOW, "clearing"), (NO_HEAD, "working"),
                                        (UNKNOWN, "working"), (None, "working")])
def test_the_state_follows_the_head_on_the_robot_and_the_activity_key_does_not(tmp_path, head, state):
    r = _recorder(tmp_path)
    r._ingest({**WORKING, **({} if head is None else {"HeadMsg": {"head_type": head}})}, 1000.0, full=True)
    s = r.status()
    assert s["state"] == state
    assert s["activity"] == "mowing"            # the key the metrics, the API and the guards read: the same for all


def test_a_pause_with_the_snow_blower_is_logged_as_clearing_then_paused(tmp_path):
    r = _recorder(tmp_path)
    r._ingest({**WORKING, "HeadMsg": {"head_type": SNOW}}, 1000.0, full=True)
    r._ingest(PAUSED, 1010.0, full=False)
    assert [e["detail"] for e in r.store.events() if e["kind"] == "activity"] == ["clearing -> paused"]


@pytest.mark.parametrize("head,blades", [(MOWER_PRO, True), (SNOW, False), (NO_HEAD, False), (None, False)])
def test_the_rtk_wait_alert_names_the_blades_for_a_mower_only(tmp_path, head, blades):
    o = _alert_ops(tmp_path)
    o.rec.t.update(rtk_status=5, head_type=head)
    o.rec.tr.update(rtk_wait=True, stalled_s=200)
    asyncio.run(o._check_robot_alerts())
    title, body = o.notifier.msgs[0]
    assert title == "Yarbo is waiting for an RTK fix" and "no RTK fix for 3 min" in body
    assert ("blades stopped" in body) is blades


# -- the pages (web/app.js), run in node against a stand-in for the DOM ----------------------------------------------
_flow: dict = {}


# Every head type the panel names, the groups' own, one it does not know, and values that are no head type at all.
TYPES = sorted(telemetry.HEAD_TYPES.keys() | telemetry.MOWER_HEADS | telemetry.SNOW_HEADS) + [UNKNOWN, None, "1", 1.5,
                                                                                               True]


def flow() -> dict:
    if not _flow:
        out = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "head_words_flow.cjs"), json.dumps(TYPES)],
                             capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
        _flow.update(json.loads(out))
    return _flow


MOWER_ONLY = ("mow", "blade", "Blade", "deck")
SNOW_ONLY = ("clearing", "cleared", "snow run")


@needs_node
def test_the_pages_and_the_server_choose_the_same_words():
    assert {int(t): kind for t, kind in flow()["headKindTable"].items()} == {
        **{t: "mower" for t in telemetry.MOWER_HEADS}, **{t: "snow" for t in telemetry.SNOW_HEADS}}
    assert len(flow()["words"]) == len(TYPES)
    for row in flow()["words"]:
        assert row["kind"] == telemetry.head_kind(row["type"]), row
        assert row["words"] == telemetry.head_words(row["type"]), row


@needs_node
def test_runs_of_one_head_share_its_words_and_a_mix_gets_the_neutral_ones():
    shared = flow()["shared"]
    assert shared["mows"]["runs"] == "mows" and shared["snow"]["runs"] == "snow runs"
    assert shared["both"] == shared["otherAndMow"] == shared["none"] == telemetry.HEAD_WORDS["other"]


@needs_node
def test_a_run_whose_head_was_never_heard_does_not_change_the_words_of_the_others():
    shared = flow()["shared"]
    assert shared["mowsAndNotHeard"] == telemetry.HEAD_WORDS["mower"]
    assert shared["notHeard"] == shared["single"] == telemetry.HEAD_WORDS["other"]       # alone, it is neutral
    page = flow()["overview"]["mowsAndNotHeard"]
    assert "Totals Mows" in page and "Time mowing" in page and "Time working" not in page


@needs_node
def test_the_overview_of_a_mowing_year_says_mows():
    page = flow()["overview"]["mows"]
    for words in ("3 mows in the last year", "Totals Mows", "Last mow", "Time mowing", "Area mowed", "summed over mows",
                  "in 2 mows"):
        assert words in page, words
    assert not any(w in page for w in SNOW_ONLY)


@needs_node
def test_the_overview_of_snow_runs_has_no_mower_wording():
    page = flow()["overview"]["snow"]
    for words in ("3 snow runs in the last year", "Totals Snow runs", "Last snow run", "Time clearing", "Area cleared",
                  "summed over snow runs", "in 2 snow runs"):
        assert words in page, words
    assert not any(w in page for w in MOWER_ONLY)


@needs_node
@pytest.mark.parametrize("which", ["both", "unknown"])
def test_the_overview_of_mixed_or_unknown_heads_is_neutral(which):
    page = flow()["overview"][which].replace("Mower Pro", "").replace("Snow Blower", "")    # the Head column
    for words in ("3 runs in the last year", "Totals Runs", "Last run", "Time working", "Area covered", "summed over runs"):
        assert words in page, words
    assert not any(w in page for w in MOWER_ONLY + SNOW_ONLY)


@needs_node
def test_a_snow_runs_page_says_clearing_and_shows_nothing_of_the_blades():
    run = flow()["run"]["snow"]
    for words in ("40 m² cleared there", "the clearing part of the track", "of the clearing track",
                  "0.60 m clearing width"):
        assert words in run["page"], words
    assert not any(w in run["page"] for w in MOWER_ONLY)
    assert "blade" not in run["colours"] and "rtk" in run["colours"]


@needs_node
def test_a_mows_page_says_mowing_and_keeps_the_blade_readings():
    run = flow()["run"]["mower"]
    for words in ("40 m² mowed there", "the mowing part of the track", "of the mowing track", "0.53 m mowing width",
                  "blade 2.4 A"):
        assert words in run["page"], words
    assert not any(w in run["page"] for w in SNOW_ONLY)
    assert "blade" in run["colours"]


@needs_node
@pytest.mark.parametrize("which", ["none", "unknown"])
def test_a_run_with_no_head_or_an_unknown_one_is_neutral(which):
    run = flow()["run"][which]
    for words in ("40 m² covered there", "the working part of the track", "0.53 m working width"):
        assert words in run["page"], words
    assert not any(w in run["page"] for w in MOWER_ONLY + SNOW_ONLY)
    assert "blade" not in run["colours"]


@needs_node
def test_a_run_recorded_without_its_head_keeps_the_blade_readings_it_has():
    run = flow()["run"]["notRecorded"]
    assert "blade 2.4 A" in run["page"] and "blade" in run["colours"]
    assert "mow" not in run["page"]                       # its words stay neutral: the head is not known


@needs_node
def test_good_to_mow_is_said_to_a_mower_only():
    lawn = flow()["lawn"]
    assert lawn["mower"] == "good to mow"
    assert lawn["snow"] == lawn["none"] == lawn["unknown"] == lawn["notHeard"] == lawn["noStatus"] == ""


@needs_node
def test_health_words_and_colours_each_heads_work():
    a = flow()["activity"]
    assert a["kinds"] == ["work-mower", "driving", "work-snow", "work-blower", "work-other", "charger"]
    # The server's work per head type, summed by kind of head: the Mower Pro and the Mower are both mowing.
    assert a["totals"] == {"work-mower": 600, "work-snow": 200, "work-blower": 100, "work-other": 150,
                           "driving": 100, "paused": 0, "charger": 900, "idle": 0}
    # Work is shaded behind the charts in the colour of the head that did it, as on the map.
    assert a["bands"] == [[0, 600, "hm"], [700, 900, "hs"], [900, 1000, "hb"], [1000, 1100, "s0"]]
    assert a["doing"] == "working"                                            # mowing and clearing in one range
    assert flow()["empty"] == {"spans": [], "totals": {"driving": 0, "paused": 0, "charger": 0, "idle": 0}, "bands": [],
                             "doing": "working"}


def test_health_shows_the_blade_tiles_for_a_mower_only():
    tiles = flow()["tiles"]
    assert tiles["mower"] == {"cls": "chart", "text": "Blade motors"}
    for which in ("snow", "none", "unknown", "notHeard"):
        assert tiles[which]["cls"] == "stateline empty", which      # the shared empty line, never a blank card
        assert "lade" not in tiles[which]["text"], which
    assert "snow blower" in tiles["snow"]["text"] and "auger and chute" in tiles["snow"]["text"]
    assert tiles["none"]["text"].startswith("No head on the robot")
    assert tiles["notHeard"]["text"] == "The robot has not said which head it has yet."


@needs_node
def test_a_run_opens_without_blade_load_when_it_had_no_blades():
    m = flow()["metrics"]
    assert m["blade"] == {"mower": "blade", "snow": "edge", "none": "edge", "notRecorded": "blade"}
    assert all(v == "edge" for k in ("rtk", "edge") for v in m[k].values())     # the map's own switch
    assert set(m["sats"].values()) == {"sats"}


@needs_node
def test_health_asks_for_the_blade_motors_with_a_mower_only():
    health = flow()["health"]
    blades = {"blade_temp_l", "blade_temp_r"}
    assert blades <= set(health["mower"]["asked"]) and "Head Mower Pro Blade motors CPU" in health["mower"]["drawn"]
    for which in ("snow", "none", "noStatus"):
        assert not blades & set(health[which]["asked"]), which
        assert "lade" not in health[which]["drawn"], which
    snow = health["snow"]
    drawn = " ".join(snow["drawn"].split())
    assert "Head Snow Blower Snow blower readings Auger motor meaning not known" in drawn          # #132, raw
    assert "snow_roller_motor 30" in snow["drawn"] and "Chute angle" in snow["drawn"]
    assert {"snow_roller_motor", "current_chute", "chute_angle"} <= set(snow["asked"])
    for which in ("mower", "none", "noStatus"):
        assert "snow_roller_motor" not in health[which]["asked"] and "Snow blower readings" not in health[which]["drawn"]
    assert "The robot has not said which head it has yet." in health["noStatus"]["drawn"]


@needs_node
def test_health_is_drawn_again_for_a_new_head_and_an_older_draw_is_dropped():
    swap = flow()["swap"]
    assert swap["changed"] and swap["draws"] == 1                 # the mower's draw, overtaken, drew nothing
    assert "Snow blower readings" in swap["drawn"] and "Blade motors" not in swap["drawn"]
    assert swap["firstHeard"]                                      # opened before any head was heard
    assert not swap["sameAgain"] and not swap["notOnHealth"]


@needs_node
def test_the_runs_filter_shows_plans_and_each_app_drive_apart():
    k = flow()["byKind"]
    assert k["all"] == [1, 2, 3, 4] and k["buttons"] == ["All", "Plans", "Waypoint drive", "Follow me"]
    assert k["Plans"] == {"shown": [1, 4], "pressed": ["Plans"]}
    assert k["Waypoint drive"] == {"shown": [2], "pressed": ["Waypoint drive"]}
    assert k["Follow me"] == {"shown": [3], "pressed": ["Follow me"]}
    assert k["All"] == {"shown": [1, 2, 3, 4], "pressed": ["All"]}
    assert k["noKinds"] == 0                                   # no app drive yet: no filter
