"""The robot's protections from the panel (ADR 0024; docs/dev/protocol.md → Device settings): Sentry Mode and the
child lock (a Yarbo Mini only) both ways after the danger confirm, person detection and the geo-fence alert on only.
Each saved as the app saves it, read back only from reports that came after the save, and the ones that took put back
on a refusal or a mismatch (never person detection off). A person only; never an assistant or an API token. All
synthetic: fake robots stand in for the real one."""
import asyncio
import copy
import time
from types import SimpleNamespace

import pytest

from app import auth, control, demo_robot, devicesettings, geofence, globalrecord, main, mcp_server
from app import mapwrite as mw
from app.store import Store
from tests.test_phase2 import good_ctx, make_controller, run
from tests.test_snow_prefs import Robot as RecordRobot, _none


class Robot:
    """The robot's protections and its state reports. refuse: commands it answers with state 1. keep_off: commands it
    answers OK but doesn't act on. quiet_after: it reports nothing more once it has had this many."""
    WIRE = {"set_sentry_mode": "sentry", "set_child_lock": "child_lock", "set_person_detect": "person_detect"}

    def __init__(self, sentry=False, child_lock=False, person_detect=0):
        self.values = {"sentry": sentry, "child_lock": child_lock, "person_detect": person_detect}
        self.refuse, self.keep_off, self.quiet_after, self.quiet = set(), set(), None, False
        self.device, self.sent = {}, []
        self.report()

    def report(self):
        now = time.time()
        for k, v in self.values.items():
            self.device[k] = (v, now)

    def device_setting(self, name, now=None):
        value, at = self.device.get(name, (None, None))
        return (None, None) if at is None else (value, (now or time.time()) - at)

    async def read(self):
        if not self.quiet:
            self.report()

    def publish(self, cmd, payload):
        self.sent.append((cmd, payload))
        if cmd not in self.refuse and cmd not in self.keep_off:
            self.values[self.WIRE[cmd]] = payload["state"]
        if self.quiet_after is not None and len(self.sent) >= self.quiet_after:
            self.quiet = True


def setup(tmp_path, robot=None, ctx=None, gate=None):
    robot = robot or Robot()
    store, cloud, c = make_controller(tmp_path, ctx=ctx or good_ctx(plan_active=False, mini=True))
    cloud.publish = robot.publish
    c.device_gate = lambda: gate

    def expect(cmd):
        fut = asyncio.get_running_loop().create_future()
        fut.set_result({"topic": cmd, "state": 1 if cmd in robot.refuse else 0, "msg": "no" if cmd in robot.refuse
                        else "ok"})
        return fut
    c._expect = expect
    return robot, store, c


def save(robot, c, changes, expect=None, mini=False, plan_open=None, confirmed=True):
    return run(devicesettings.save_switches(robot, c, asyncio.Lock(), changes, expect, robot.read, mini=mini,
                                            plan_busy=lambda: plan_open, confirmed=confirmed, readback_s=0.05,
                                            read_every_s=0.01))


@pytest.mark.parametrize("cmd", ["set_sentry_mode", "set_child_lock"])
@pytest.mark.parametrize("planning, ok", [(None, False), ("missing", False), ("1", False), (float("nan"), False),
                                          (True, False), (0.5, False), (0, True), (-12, True)])
def test_switching_on_needs_the_planning_flag_reported_as_a_whole_number(tmp_path, cmd, planning, ok):
    """No planning flag, or one that is not a whole number, is unknown and refuses on; 0 and the last plan's error
    code (negative) are idle."""
    ctx = good_ctx(plan_active=False, mini=True, planning=planning)
    if planning == "missing":
        del ctx["planning"]
    checks = control.check(cmd, {"state": True}, ctx, dict(control.GATE_DEFAULTS), "user")
    assert control.verdict(checks, False)[0] is ok
    row = next(c for c in checks if c["name"] == "No plan")
    assert row["detail"] == ("no plan" if ok else "unknown")


@pytest.mark.parametrize("planning, ok", [(None, False), ("missing", False), (0, True), (-12, True)])
def test_the_security_rows_read_the_planning_flag_as_the_controller_does(planning, ok):
    """The Security card's why (main._plan_busy) uses writegate's strict path: it agrees with control.check."""
    from app import writegate
    rec = SimpleNamespace(run_id=None, plan_active=lambda: False, t={"charging": 2})
    if planning != "missing":
        rec.t["planning"] = planning
    busy = writegate.plan_busy(rec, planning_flag=True, flag_known=True)
    assert (busy is None) is ok and (ok or busy == "the robot's planning flag is unknown")
    assert writegate.plan_busy(rec, planning_flag=True) is None        # the writer's hold reads it as before


# -- Sentry Mode both ways ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("was, now", [(False, True), (True, False)])
def test_sentry_goes_both_ways_and_is_read_back(tmp_path, was, now):
    robot, store, c = setup(tmp_path, Robot(sentry=was))
    r = save(robot, c, {"sentry": now}, {"sentry": was})
    assert r["ok"] and robot.sent == [("set_sentry_mode", {"state": now})]
    assert {f["key"]: f["value"] for f in r["fields"]}["sentry"] is now
    assert store.control_log()[0]["cmd"] == "set_sentry_mode" and store.events(1)[0]["kind"] == "protections_written"


@pytest.mark.parametrize("changes", [{"sentry": True}, {"child_lock": True}, {"person_detect": True}])
def test_every_switch_needs_the_pages_confirm(tmp_path, changes):
    """Danger for Sentry Mode and the child lock, plain for person detection: the server asks for confirm either way."""
    robot, store, c = setup(tmp_path)
    with pytest.raises(ValueError, match="confirm"):
        save(robot, c, changes, mini=True, confirmed=False)
    assert robot.sent == []


@pytest.mark.parametrize("busy", ["a plan is running", "the robot's plan state is unknown",
                                  "Start plan was sent 3 s ago and the robot does not show the plan running yet"])
def test_sentry_on_waits_for_no_plan_and_off_goes_any_time(tmp_path, busy):
    robot, store, c = setup(tmp_path)
    rows = {f["key"]: f for f in devicesettings.switch_fields(devicesettings.switches_now(robot), True, busy)}
    assert rows["sentry"]["why"] == f"{busy}: switch it on once the robot is idle" and rows["child_lock"]["why"]
    with pytest.raises(devicesettings.Refused, match="switch it on once the robot is idle"):
        save(robot, c, {"sentry": True}, plan_open=busy)
    assert robot.sent == []
    robot2, store2, c2 = setup(tmp_path / "b", Robot(sentry=True))
    assert save(robot2, c2, {"sentry": False}, plan_open=busy)["ok"]


@pytest.mark.parametrize("cmd", ["set_sentry_mode", "set_child_lock"])
def test_the_controller_refuses_switching_on_mid_plan(tmp_path, cmd):
    """The server's own check, not only the rows: a plan open (or not known) refuses on; off still goes."""
    for ctx, ok in [(good_ctx(running=True, plan_active=True, mini=True), False),
                    (good_ctx(plan_active=None, mini=True), False),
                    (good_ctx(plan_active=False, mini=True, start_settling="Start plan was sent 3 s ago"), False),
                    (good_ctx(plan_active=False, mini=True, planning=1), False),
                    (good_ctx(plan_active=False, mini=True, planning=0), True),
                    (good_ctx(plan_active=False, mini=True), True)]:
        checks = control.check(cmd, {"state": True}, ctx, dict(control.GATE_DEFAULTS), "user")
        assert control.verdict(checks, False)[0] is ok, ctx
    checks = control.check(cmd, {"state": False}, good_ctx(running=True, plan_active=True, mini=True),
                           dict(control.GATE_DEFAULTS), "user")
    assert control.verdict(checks, False)[0]


# -- the first proof (AGENTS.md, ADR 0014) ---------------------------------------------------------------------------
def test_every_new_command_is_marked_untested_until_it_comes_out_of_unproved(tmp_path, monkeypatch):
    """Each 4b command is in control.UNPROVED, and every row that sends it says so; taking one out takes its mark off.
    The global record's identity replay (ADR 0025) is the one other name there (tests/test_head_prefs.py)."""
    assert control.UNPROVED == control.DEVICE | control.PERIODS | {"enable_elec_fence", "global_params_replay", "sort_plan"}
    robot, store, c = setup(tmp_path)
    marks = lambda: {
        **{f["key"]: f["untested"] for f in devicesettings.switch_fields(devicesettings.switches_now(robot), True, None)},
        **{f["key"]: f["untested"] for f in devicesettings.fields(devicesettings.current(robot))},
        **{f["key"]: f["untested"] for f in geofence.fields({"enable_elec_fence": False})}}
    assert all(marks().values()) and len(marks()) == 7
    monkeypatch.setattr(control, "UNPROVED", control.UNPROVED - {"set_sentry_mode", "set_sound_param"})
    left = marks()
    assert not left["sentry"] and not left["volume"] and left["child_lock"] and left["enable_elec_fence"]


# -- the child lock, a Yarbo Mini only -------------------------------------------------------------------------------
@pytest.mark.parametrize("mini, why", [(False, "only on a Yarbo Mini"), (None, "can't tell this robot's model")])
def test_the_child_lock_is_read_only_off_a_mini(tmp_path, mini, why):
    robot, store, c = setup(tmp_path)
    rows = {f["key"]: f for f in devicesettings.switch_fields(devicesettings.switches_now(robot), mini, None)}
    assert why in rows["child_lock"]["why"] and rows["child_lock"]["untested"]
    with pytest.raises(devicesettings.Refused, match=why):
        save(robot, c, {"child_lock": True}, mini=mini)
    assert robot.sent == []


def test_the_child_lock_goes_both_ways_on_a_mini(tmp_path):
    robot, store, c = setup(tmp_path, ctx=good_ctx(mini=True, plan_active=False))
    assert save(robot, c, {"child_lock": True}, mini=True)["ok"]
    assert save(robot, c, {"child_lock": False}, mini=True)["ok"]
    assert robot.sent == [("set_child_lock", {"state": True}), ("set_child_lock", {"state": False})]


def test_the_controller_sends_the_child_lock_only_to_a_mini(tmp_path):
    for mini in (False, None):
        checks = control.check("set_child_lock", {"state": False}, good_ctx(mini=mini), dict(control.GATE_DEFAULTS),
                               "user")
        ok, reason = control.verdict(checks, False)
        assert not ok and "Yarbo Mini only" in reason


# -- person detection, on only ---------------------------------------------------------------------------------------
def test_person_detection_goes_on_only(tmp_path):
    robot, store, c = setup(tmp_path, Robot(person_detect=1))
    rows = {f["key"]: f for f in devicesettings.switch_fields(devicesettings.switches_now(robot), False, None)}
    assert rows["person_detect"]["value"] is True and "switch it off in the Yarbo app" in rows["person_detect"]["why"]
    with pytest.raises(devicesettings.Refused, match="switch it off in the Yarbo app"):
        save(robot, c, {"person_detect": False}, {"person_detect": True})
    robot2, store2, c2 = setup(tmp_path / "b")
    assert save(robot2, c2, {"person_detect": True})["ok"] and robot2.values["person_detect"] == 1


def test_a_person_detection_value_the_panel_does_not_know_is_unknown(tmp_path):
    robot, store, c = setup(tmp_path, Robot(person_detect=2))
    assert devicesettings.switches_now(robot)["person_detect"] is None
    with pytest.raises(devicesettings.Refused, match="has not reported it"):
        save(robot, c, {"person_detect": True})


# -- read back, put back -----------------------------------------------------------------------------------------
def test_a_refusal_after_one_took_puts_that_one_back_but_never_person_detection_off(tmp_path):
    robot = Robot()
    robot.refuse = {"set_child_lock"}
    robot, store, c = setup(tmp_path, robot)
    r = save(robot, c, {"sentry": True, "child_lock": True}, mini=True)
    assert not r["ok"] and r["rollback_ok"] is True and "no" in r["error"]
    assert robot.sent == [("set_sentry_mode", {"state": True}), ("set_child_lock", {"state": True}),
                          ("set_sentry_mode", {"state": False})]
    robot2 = Robot()
    robot2.keep_off = {"set_sentry_mode"}                           # answered OK, but Sentry stays off
    robot2, store2, c2 = setup(tmp_path / "b", robot2)
    r = save(robot2, c2, {"sentry": True, "person_detect": True})
    assert not r["ok"] and "kept sentry mode off" in r["error"]
    assert ("set_person_detect", {"state": 0}) not in robot2.sent and robot2.values["person_detect"] == 1
    # The put-back is partial and the result says so: person detection is named as left on.
    assert r["rollback_ok"] is True and r["kept_on"] == ["person_detect"]
    assert "person detection stays on" in store2.events(1)[0]["detail"]


def test_a_read_back_the_recorder_could_not_read_is_unverified_not_put_back(tmp_path):
    """A report stored as None after the save says nothing: not a mismatch, and never called put back."""
    robot = Robot()

    def garbled(cmd, payload):                          # takes it, then reports a value the panel can't read
        Robot.publish(robot, cmd, payload)
        robot.values["sentry"] = None
    robot.publish = garbled
    robot, store, c = setup(tmp_path, robot)
    r = save(robot, c, {"sentry": True})
    assert not r["ok"] and r["unverified"] and r["rollback_ok"] is False and r["fields"] is None
    assert robot.sent == [("set_sentry_mode", {"state": True})]
    assert store.events(1)[0]["kind"] == "protections_unverified"


def test_nothing_reported_after_the_save_is_unverified_and_nothing_is_called_put_back(tmp_path):
    robot = Robot()
    robot.quiet_after = 1
    robot, store, c = setup(tmp_path, robot)
    r = save(robot, c, {"sentry": True})
    assert not r["ok"] and r["unverified"] and r["rollback_ok"] is False and len(robot.sent) == 1
    event = store.events(1)[0]
    assert event["kind"] == "protections_unverified" and "put back" not in event["detail"]


def test_the_robot_changed_since_the_page_read_it_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path, Robot(sentry=True))
    with pytest.raises(devicesettings.Refused, match="changed since the page read them"):
        save(robot, c, {"sentry": False}, {"sentry": False})
    assert robot.sent == []


# -- who ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("cmd, args", [("set_sentry_mode", {"state": True}), ("set_child_lock", {"state": False}),
                                       ("set_person_detect", {"state": 1})])
@pytest.mark.parametrize("actor", ["scheduler", "guard", "mcp", "token"])
def test_only_a_person_sends_them(tmp_path, cmd, args, actor):
    checks = control.check(cmd, args, good_ctx(mini=True, plan_active=False), dict(control.GATE_DEFAULTS), actor)
    ok, reason = control.verdict(checks, True)
    assert not ok and "People only" in reason
    assert cmd not in mcp_server.COMMANDS


@pytest.mark.parametrize("cmd, args", [("set_sentry_mode", {"state": True}), ("set_person_detect", {"state": 1})])
def test_control_send_refuses_them_outside_the_save(tmp_path, cmd, args):
    robot, store, c = setup(tmp_path, ctx=good_ctx(plan_active=False))
    r = run(c.send(cmd, args))
    assert not r["sent"] and "Robot → Settings → Security" in r["refused"] and robot.sent == []


def test_the_routes_are_closed_to_api_tokens():
    for route in (("PUT", "/api/robot/security"), ("PUT", "/api/robot/geo-fence")):
        assert route not in auth.TOKEN_WRITES


# -- the geo-fence alert ----------------------------------------------------------------------------------------------
REC = demo_robot.global_params()


def fence_write(robot, tmp_path, changes, **kw):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    return store, asyncio.run(geofence.write(w, changes, robot.read, **kw))


def test_the_geo_fence_alert_switches_on_as_the_app_saves_it(tmp_path):
    robot = RecordRobot({**REC, "enable_elec_fence": False})
    store, r = fence_write(robot, tmp_path, {"enable_elec_fence": True}, expect={"enable_elec_fence": False})
    assert r["ok"] and robot.rec["enable_elec_fence"] is True
    (cmd, sent), = robot.sent
    assert cmd == globalrecord.SAVE and sent["enable_elec_fence"] is True
    assert {k: v for k, v in sent.items() if k != "enable_elec_fence"} == \
        {k: REC[k] for k in globalrecord.MODEL_KEYS if k != "enable_elec_fence"}
    assert any(e["kind"] == "geo_fence_written" for e in store.events(5))


@pytest.mark.parametrize("changes", [{"enable_elec_fence": False}, {"enable_elec_fence": 1},
                                     {"recharge_battery": 30}, {"enable_elec_fence": True, "recharge_battery": 30}])
def test_the_geo_fence_alert_goes_on_only_and_nothing_else(tmp_path, changes):
    robot = RecordRobot({**REC, "enable_elec_fence": False})
    with pytest.raises(ValueError):
        fence_write(robot, tmp_path, changes)
    assert robot.sent == []


def test_a_geo_fence_alert_the_robot_did_not_keep_is_put_back(tmp_path):
    robot = RecordRobot({**REC, "enable_elec_fence": False}, ignore={"enable_elec_fence"}, drop={"recharge_battery"})
    store, r = fence_write(robot, tmp_path, {"enable_elec_fence": True})
    assert not r["ok"] and r["rollback_ok"] is True and robot.rec["recharge_battery"] == REC["recharge_battery"]


def test_the_geo_fence_row_says_when_it_is_on_or_not_known():
    on, = geofence.fields({"enable_elec_fence": True})
    assert on["value"] is True and "switch it off in the Yarbo app" in on["why"]
    odd, = geofence.fields({"enable_elec_fence": 1})
    assert odd["value"] is None and "doesn't know" in odd["why"]
    off, = geofence.fields({"enable_elec_fence": False})
    assert off["value"] is False and off["why"] is None


# -- the routes -----------------------------------------------------------------------------------------------------
def _request(tmp_path, monkeypatch, who=None, docked=True):
    from tests.test_phase2 import FakeCloud, _ops
    o = _ops(tmp_path, monkeypatch)
    o.link.cloud = FakeCloud()
    o.store.set_setting("map_write_enabled", True)
    o.rec.can_read = lambda: True
    o.rec._ingest({"StateMSG": {"sentry_mode_status": False, "child_lock_status": False, "person_detect_status": 0}},
                  time.time(), full=True)
    record = {**REC, "enable_elec_fence": False}
    periods = [{"id": 1, "start_time": "22:00:00", "end_time": "06:00:00", "enable": True, "timezone": "+10:00"}]

    async def request(cmd, timeout=15, payload=None, replies=()):
        if cmd == "get_device_msg":
            return {"state": 0}
        if cmd == "read_global_params":
            return {"state": 0, "data": copy.deepcopy(record)}
        if cmd == "read_no_charge_period":
            return {"state": 0, "data": periods}
        raise AssertionError(cmd)

    o.rec.request = request
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=o.rec, ops=o)),
                           state=SimpleNamespace(who=who)), o


def test_the_security_section_lists_the_protections_and_the_geo_fence(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch)
    got = asyncio.run(main.robot_security(req))
    assert [f["key"] for f in got["fields"]] == ["sentry", "child_lock", "person_detect"]
    assert got["blocked"] is None and got["fields"][0]["value"] is False
    fence = asyncio.run(main.robot_geo_fence(req))
    assert fence["fields"][0]["value"] is False and fence["blocked"]            # not docked: read-only


def test_the_save_routes_refuse_a_token_and_a_closed_gate_before_anything_goes(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch, who="token")
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(main.put_robot_security(req, {"changes": {"sentry": True}, "confirm": True}))
    assert e.value.status_code == 403 and o.link.cloud.sent == []
    req.state.who = None
    o.store.set_setting("map_write_enabled", False)
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(main.put_robot_security(req, {"changes": {"sentry": True}, "confirm": True}))
    assert e.value.status_code == 409 and o.link.cloud.sent == []
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(main.put_robot_geo_fence(req, {"changes": {"enable_elec_fence": True}}))
    assert e.value.status_code == 409 and o.link.cloud.sent == []


def test_the_charging_section_reads_the_periods(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch)
    got = asyncio.run(main.robot_charging(req))
    assert got["answered"] is True and got["periods"][0]["start"] == "22:00" and got["periods"][0]["next_day"]


# -- Sentry Mode on, held until the robot reports it ------------------------------------------------------------------
def _held_ops(tmp_path, monkeypatch, reply_state=0, fail=False):
    """A real Ops whose last Sentry report says off, and a controller that sends Sentry Mode as the save does."""
    from tests.test_phase2 import FakeCloud, _ops
    o = _ops(tmp_path, monkeypatch)
    o.link.cloud = FakeCloud()
    if fail:
        def boom(cmd, payload):
            raise RuntimeError("no route")
        o.link.cloud.publish = boom
    o.rec._ingest({"StateMSG": {"sentry_mode_status": False}}, time.time() - 1, full=True)
    ctl = o.controller
    ctl.device_gate = lambda: None
    real = ctl._context

    async def idle(args):                       # the send's own checks: idle, so Sentry on may go
        return good_ctx(plan_active=False)

    def expect(cmd):
        fut = asyncio.get_running_loop().create_future()
        fut.set_result({"topic": cmd, "state": reply_state, "msg": "ok" if reply_state == 0 else "no"})
        return fut
    ctl._context, ctl._expect = idle, expect
    return o, real


def _sentry_on(o):
    token = control.IN_DEVICE_SAVE.set(True)
    try:
        return run(o.controller.send("set_sentry_mode", {"state": True}, actor="user"))
    finally:
        control.IN_DEVICE_SAVE.reset(token)


def _start_sentry(o, actor):
    checks = control.check("start_plan", {"plan_id": 1}, run(o.context({})), dict(control.GATE_DEFAULTS), actor)
    return next(c for c in checks if c["name"] == "Sentry Mode off")


def test_sentry_on_sent_and_not_yet_reported_refuses_every_start(tmp_path, monkeypatch):
    o, _ = _held_ops(tmp_path, monkeypatch)
    assert _sentry_on(o)["sent"] and o.controller.sentry_on_at is not None
    for actor in ("scheduler", "user"):         # the last report still says off; the send says on
        c = _start_sentry(o, actor)
        assert c["ok"] is False and c["hard"] is True and c["detail"] == control.SENTRY_ON, actor
    o.rec._ingest({"StateMSG": {"sentry_mode_status": False}}, time.time() + 0.05, full=True)    # reported after it
    time.sleep(0.1)                             # past that report's stamp (Windows' clock steps 15.6 ms)
    assert _start_sentry(o, "scheduler")["ok"] is True and o.controller.sentry_on_at is None


@pytest.mark.parametrize("bad", [None, "on", 1])
def test_a_report_that_is_not_true_or_false_does_not_end_the_hold(tmp_path, monkeypatch, bad):
    """The recorder stores an unreadable Sentry report as None, with its time: that says nothing about the robot."""
    o, _ = _held_ops(tmp_path, monkeypatch)
    assert _sentry_on(o)["sent"]
    o.rec._ingest({"StateMSG": {"sentry_mode_status": bad}}, time.time() + 0.05, full=True)
    time.sleep(0.1)
    assert o.rec.device["sentry"][0] is None                # stored, as an unknown value
    c = _start_sentry(o, "scheduler")
    assert c["ok"] is False and c["detail"] == control.SENTRY_ON and o.controller.sentry_on_at is not None


def test_a_robot_refusal_or_a_send_that_never_went_ends_the_hold(tmp_path, monkeypatch):
    o, _ = _held_ops(tmp_path, monkeypatch, reply_state=1)
    r = _sentry_on(o)
    assert r["sent"] and r.get("confirmed") is False and o.controller.sentry_on_at is None
    assert _start_sentry(o, "scheduler")["ok"] is True
    o2, _ = _held_ops(tmp_path / "b", monkeypatch, fail=True)
    assert not _sentry_on(o2)["sent"] and o2.controller.sentry_on_at is None


def test_the_hold_ends_after_the_online_limit_and_the_unknown_rule_takes_over(tmp_path, monkeypatch):
    o, _ = _held_ops(tmp_path, monkeypatch)
    o.rec._ingest({"StateMSG": {"sentry_mode_status": False}}, time.time() - control.ONLINE_S - 5, full=True)
    o.controller.sentry_on_at = time.time() - control.ONLINE_S - 1          # sent, and nothing heard since
    c = _start_sentry(o, "scheduler")
    assert c["ok"] is None and c["hard"] is True and o.controller.sentry_on_at is None


def test_sentry_off_holds_nothing(tmp_path, monkeypatch):
    o, _ = _held_ops(tmp_path, monkeypatch)
    o.controller.sentry_on_at = time.time()
    token = control.IN_DEVICE_SAVE.set(True)
    try:
        assert run(o.controller.send("set_sentry_mode", {"state": False}, actor="user"))["sent"]
    finally:
        control.IN_DEVICE_SAVE.reset(token)
    assert o.controller.sentry_on_at is None


# -- the security route end to end --------------------------------------------------------------------------------
MINI_SN = "YB001701X0000001"          # made up: a Yarbo Mini's model code, nothing else real


def _route_ops(tmp_path, monkeypatch, planning=0):
    """The route through Ops.context(): the robot reports what it was last sent each time it is asked."""
    req, o = _request(tmp_path, monkeypatch)
    o.rec.sn = MINI_SN
    values = {"sentry_mode_status": False, "child_lock_status": False, "person_detect_status": 0}
    wire = {"set_sentry_mode": "sentry_mode_status", "set_child_lock": "child_lock_status",
            "set_person_detect": "person_detect_status"}
    state = {"on_going_planning": planning, "planning_paused": 0}

    def publish(cmd, payload):
        o.link.cloud.sent.append((cmd, payload))
        values[wire[cmd]] = payload["state"]
    o.link.cloud.publish = publish
    o.rec._ingest({"StateMSG": {**values, **state}}, time.time(), full=True)
    old = o.rec.request

    async def request(cmd, timeout=15, payload=None, replies=()):
        if cmd == "get_device_msg":
            o.rec._ingest({"StateMSG": {**values, **state}}, time.time(), full=True)
            return {"state": 0}
        return await old(cmd, timeout, payload, replies)
    o.rec.request = request

    def expect(cmd):
        fut = asyncio.get_running_loop().create_future()
        fut.set_result({"topic": cmd, "state": 0, "msg": "ok"})
        return fut
    o.controller._expect = expect
    return req, o


def _put(route, req, body):
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(route(req, body))
    return e.value.status_code


def test_the_security_route_sends_through_the_controller_and_reads_it_back(tmp_path, monkeypatch):
    req, o = _route_ops(tmp_path, monkeypatch)
    got = asyncio.run(main.put_robot_security(req, {"changes": {"sentry": True, "child_lock": True},
                                                    "expect": {"sentry": False, "child_lock": False},
                                                    "confirm": True}))
    assert got["ok"], got
    assert o.link.cloud.sent == [("set_sentry_mode", {"state": True}), ("set_child_lock", {"state": True})]
    assert [c["cmd"] for c in o.store.control_log()][:2] == ["set_child_lock", "set_sentry_mode"]


def test_the_security_route_refuses_sentry_on_mid_plan_and_any_switch_without_confirm(tmp_path, monkeypatch):
    req, o = _route_ops(tmp_path, monkeypatch, planning=1)
    assert _put(main.put_robot_security, req, {"changes": {"sentry": True}, "confirm": True}) == 409
    rows = {f["key"]: f for f in asyncio.run(main.robot_security(req))["fields"]}
    assert "switch it on once the robot is idle" in rows["sentry"]["why"]
    assert _put(main.put_robot_security, req, {"changes": {"person_detect": True}}) == 400
    assert o.link.cloud.sent == []


def test_the_geo_fence_route_refuses_a_token_and_wants_the_confirm(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch, who="token")
    monkeypatch.setattr(main, "_geo_fence_block", lambda request: None)        # docked, the gate open
    body = {"changes": {"enable_elec_fence": True}, "expect": {"enable_elec_fence": False}}
    assert _put(main.put_robot_geo_fence, req, {**body, "confirm": True}) == 403
    req.state.who = None
    assert _put(main.put_robot_geo_fence, req, body) == 400
    assert o.link.cloud.sent == []
