"""Map drift (ADR 0027) and drives started in the Yarbo app (ADR 0028): read, named and guarded, never sent. All
synthetic."""
import asyncio
import time

import pytest

from app import control, runs, telemetry, why
from tests.test_phase2 import _ops
from tests.test_runs import _ops as guard_ops
from tests.test_runs import _tick

BIT = 1 << 53
NEVER = ("correct_map", "start_way_point", "resume_way_point", "set_follow_state", "hands_free_follow")


# -- map drift ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bds, drift", [(BIT, True), (BIT | 0b1011, True), (0, False), (BIT - 1, False),
                                        (BIT << 1, False), (str(BIT), True), ("12", False)])
def test_drift_is_bit_53_of_bds(bds, drift):
    assert telemetry.map_drift({"bds": bds}) is drift


@pytest.mark.parametrize("bds", [None, True, False, -1, 1.5, "x", [], {}])
def test_a_bds_that_is_no_whole_number_is_no_value_never_no_drift(bds):
    assert telemetry.map_drift({"bds": bds}) is None


def test_a_message_without_bds_says_nothing():
    assert telemetry.map_drift({"StateMSG": {"planning_paused": 0}}) is telemetry._NO_BDS
    assert telemetry.map_drift({"StateMSG": {"bds": BIT}}) is telemetry._NO_BDS      # top level only


def test_the_recorder_keeps_the_last_bds_and_logs_drift_once(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    r = o.rec
    assert r.status()["robot"]["map_drift"] == {"drift": None, "age_s": None}
    now = time.time()
    r._ingest({"bds": 0, "BatteryMSG": {"capacity": 80}}, now - 30, full=True)
    r._ingest({"BatteryMSG": {"capacity": 79}}, now - 20, full=False)          # no bds: the last one stands
    assert r.status()["robot"]["map_drift"]["drift"] is False
    r._ingest({"bds": BIT}, now - 10, full=False)
    r._ingest({"bds": BIT}, now - 5, full=False)
    md = r.status()["robot"]["map_drift"]
    assert md["drift"] is True and 4 <= md["age_s"] <= 6
    events = [e for e in r.store.events(100) if e["kind"] == "map_drift"]
    assert len(events) == 1
    r._ingest({"bds": "garbage"}, now, full=False)
    assert r.status()["robot"]["map_drift"]["drift"] is None


def test_the_first_bds_after_a_restart_with_drift_set_is_not_news(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    o.rec._ingest({"bds": BIT}, time.time(), full=False)
    assert not [e for e in o.rec.store.events(100) if e["kind"] == "map_drift"]


# -- waypoint drives and Follow Me ----------------------------------------------------------------------------------
WAYPOINT = {"planning": 0, "planning_paused": 0, "recharging": 0, "charging": 0, "mul_points": 1,
            "speed_l": 0.4, "speed_r": 0.4}


def test_the_fields_come_from_statemsg_and_a_bool_reads_as_1_or_0():
    t = telemetry.extract({"StateMSG": {"on_mul_points": 1, "robot_follow_state": True}})
    assert (t["mul_points"], t["follow"]) == (1, 1)
    t = telemetry.extract({"StateMSG": {"on_mul_points": 0, "robot_follow_state": False}})
    assert (t["mul_points"], t["follow"]) == (0, 0)
    assert telemetry.extract({})["mul_points"] is None


def test_a_waypoint_drive_is_its_own_activity_even_standing_still():
    assert runs.activity(WAYPOINT) == "waypoint"
    assert runs.activity({**WAYPOINT, "speed_l": 0, "speed_r": 0}) == "waypoint"
    assert runs.activity({**WAYPOINT, "planning": 3}) == "transit"           # a plan under way wins: still guarded
    assert runs.activity({**WAYPOINT, "mul_points": 0}) == "moving"
    assert runs.activity_label("waypoint") == "waypoint drive (from the app)"
    assert "waypoint" in runs.PROGRESSING                                     # the stuck alert watches it too


def test_a_waypoint_flag_left_over_on_the_dock_or_in_a_plan_is_not_a_drive():
    docked = {**WAYPOINT, "charging": 1, "speed_l": 0, "speed_r": 0}
    assert runs.activity(docked) == "docked" and runs.app_drive(docked) is None
    for planning, act in ((1, "mowing"), (3, "transit"), (2, "planning")):
        t = {**WAYPOINT, "planning": planning}
        assert runs.activity(t) == act and runs.app_drive(t) is None, planning     # a mow is never tagged a drive
    assert runs.app_drive({**WAYPOINT, "mul_points": 0, "follow": 1, "planning": 1}) is None
    assert runs.app_drive(WAYPOINT) == "waypoint"


def test_pause_13_is_a_paused_waypoint_drive_and_is_named():
    t = {"planning": 0, "planning_paused": 13, "recharging": 0, "charging": 0}
    assert runs.activity(t) == "paused"
    assert runs.app_drive(t) == "waypoint"
    assert telemetry.PAUSE_REASONS[13] == "waypoint navigation"
    w = why.from_pause(13)
    assert w["code"] == "waypoint" and "waypoint navigation" in w["title"] and w["severity"] == "info"


@pytest.mark.parametrize("planning, act", [(1, "mowing"), (3, "transit")])
def test_a_pause_13_left_over_does_not_stop_a_plan_the_wheels_are_driving(planning, act):
    t = {"planning": planning, "planning_paused": 13, "recharging": 0, "charging": 0, "speed_l": 0.2, "speed_r": 0.2}
    assert runs.activity(t) == act                  # as every reason code but 1: wheels driving the plan win
    assert runs.activity({**t, "speed_l": 0, "speed_r": 0}) == "paused"


def test_follow_me_is_named_but_its_activity_is_unchanged():
    t = {"planning": 0, "planning_paused": 0, "recharging": 0, "charging": 0, "follow": 1, "speed_l": .3, "speed_r": .3}
    assert runs.app_drive(t) == "follow"
    assert runs.activity(t) == "moving"            # ADR 0028: Follow Me keeps the guard coverage it had
    assert runs.app_drive({**t, "follow": 0}) is None


def test_a_run_is_named_by_the_first_app_drive_seen(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    r = o.rec
    now = time.time()
    snap = {"StateMSG": {"on_going_planning": 0, "planning_paused": 0, "on_going_recharging": 0,
                         "charging_status": 0, "on_mul_points": 1, "robot_follow_state": False},
            "WheelSpeedMSG": {"left": 0.4, "right": 0.4}, "CombinedOdom": {"x": 1.0, "y": 2.0, "phi": 0}}
    r._ingest(snap, now - 10, full=True)
    assert r.run_id is not None and r.activity == "waypoint"
    assert r.status()["app_drive"] == "waypoint"
    snap["StateMSG"].update(on_mul_points=0, robot_follow_state=True)
    r._ingest(snap, now - 5, full=True)
    assert r.store.run(r.run_id)["kind"] == "waypoint"                        # the first kind sticks
    assert r.status()["app_drive"] == "follow"


def test_a_plans_run_has_no_kind(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    r = o.rec
    snap = {"StateMSG": {"on_going_planning": 1, "planning_paused": 0, "on_going_recharging": 0, "charging_status": 0},
            "WheelSpeedMSG": {"left": 0.4, "right": 0.4}, "CombinedOdom": {"x": 1.0, "y": 2.0, "phi": 0}}
    r._ingest(snap, time.time(), full=True)
    assert r.run_id is not None and r.store.run(r.run_id)["kind"] is None


def test_the_guards_act_on_a_waypoint_drive_with_no_plan(tmp_path, monkeypatch):
    o, clock = guard_ops(tmp_path, monkeypatch, {"guard_person": "pause"})
    o.rec.set(WAYPOINT, "waypoint")
    o.rec.in_plan = False                       # the robot's plan flags say nothing about a waypoint drive
    o.yard["person"] = True
    _tick(o, clock, n=3)
    assert o.controller.sent and o.controller.sent[0] == "pause"


def test_the_guards_act_on_a_waypoint_drive_before_it_moves_and_opens_a_run(tmp_path, monkeypatch):
    o, clock = guard_ops(tmp_path, monkeypatch, {"guard_person": "pause"})
    o.rec.set({**WAYPOINT, "speed_l": 0, "speed_r": 0}, "waypoint")
    o.rec.run_id, o.rec.in_plan = None, False      # no movement yet, so no run; no plan flags either
    o.yard["person"] = True
    _tick(o, clock, n=3)
    assert o.controller.sent and o.controller.sent[0] == "pause"


def test_a_guard_sends_nothing_once_the_drive_ended_while_it_asked_the_cameras(tmp_path, monkeypatch):
    o, clock = guard_ops(tmp_path, monkeypatch, {"guard_person": "dock"})
    o.rec.set(WAYPOINT, "waypoint")
    o.rec.run_id, o.rec.in_plan = None, False
    o.yard["person"] = True
    asked = o.yard_status

    async def ends_meanwhile(minutes, labels):
        out = await asked(minutes, labels)
        o.rec.set({**WAYPOINT, "mul_points": 0, "speed_l": 0, "speed_r": 0}, "idle")      # the drive is over
        return out
    o.yard_status = ends_meanwhile
    _tick(o, clock, n=3)
    assert not o.controller.sent                 # no dock sent to an idle robot


def test_the_guards_still_leave_a_hand_driven_robot_alone(tmp_path, monkeypatch):
    o, clock = guard_ops(tmp_path, monkeypatch, {"guard_person": "pause"})
    o.rec.set({**WAYPOINT, "mul_points": 0}, "moving")
    o.rec.in_plan = False
    o.yard["person"] = True
    _tick(o, clock, n=3)
    assert not o.controller.sent


def _snap(planning=0, mul=0, follow=False, speed=0.4, charging=0):
    return {"StateMSG": {"on_going_planning": planning, "planning_paused": 0, "on_going_recharging": 0,
                         "charging_status": charging, "on_mul_points": mul, "robot_follow_state": follow},
            "WheelSpeedMSG": {"left": speed, "right": speed}, "CombinedOdom": {"x": 1.0, "y": 2.0, "phi": 0}}


def test_a_plan_started_soon_after_a_waypoint_drive_is_a_run_of_its_own(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    r, now = o.rec, time.time()
    r._ingest(_snap(mul=1), now - 60, full=True)
    drive = r.run_id
    assert drive is not None and r.store.run(drive)["kind"] == "waypoint"
    r._ingest(_snap(mul=0, speed=0), now - 40, full=True)                   # the drive stops, within the idle time
    r._ingest(_snap(planning=1), now - 20, full=True)                       # and a plan starts
    assert r.run_id not in (None, drive) and r.store.run(r.run_id)["kind"] is None
    assert r.store.run(drive)["ended"] is not None


def test_a_waypoint_drive_soon_after_a_mow_never_tags_the_mow(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    r, now = o.rec, time.time()
    r._ingest(_snap(planning=1), now - 60, full=True)
    mow = r.run_id
    r._ingest(_snap(planning=0, speed=0), now - 40, full=True)              # the plan ends off the dock
    r._ingest(_snap(mul=1), now - 20, full=True)                            # a waypoint drive starts
    assert r.store.run(mow)["kind"] is None and r.store.run(mow)["ended"] is not None
    assert r.run_id not in (None, mow) and r.store.run(r.run_id)["kind"] == "waypoint"


def test_a_start_is_refused_while_a_waypoint_drive_runs(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    o.rec.activity = "waypoint"
    ctx = asyncio.run(o.context({}))
    assert ctx["running"] is True


@pytest.mark.parametrize("cmd", NEVER)
def test_the_panel_never_sends_the_drift_correction_or_an_app_drive(cmd):
    assert cmd not in control.CATALOGUE
    assert cmd not in control.DEVICE
