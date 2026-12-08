"""No-charging periods written from the panel (ADR 0029; #324): add, change, switch and delete, each as the Yarbo app
sends it, read back, and put back (a change or switch) or deleted (an add) when the robot lists something else. A
person only, behind the map-writing switch, on the charger, no plan open, a head the app offers the page for. All
synthetic: a fake robot stands in for the real one."""
import asyncio

import pytest

from app import auth, control, heads, mcp_server, nocharge, scheduler
from tests.test_phase2 import good_ctx, make_controller, run

DOCKED = dict(plan_active=False, on_charger=True, head_type=5, head_age_s=5.0)


@pytest.fixture(autouse=True)
def zone_set(monkeypatch):
    """The panel's time zone is set (as TZ), whatever the machine running the tests uses."""
    monkeypatch.setenv("TZ", "America/Chicago")


class Robot:
    """The robot's period list. refuse: commands it answers with state 1. ignore: commands it answers OK but doesn't
    act on. mangle: a save it keeps with its end an hour later. quiet: no answer to a read."""

    def __init__(self, periods=None):
        self.periods = [dict(p) for p in (periods if periods is not None else [
            {"id": 1, "start_time": "22:00:00", "end_time": "06:00:00", "enable": True, "timezone": "-5:00"}])]
        self.refuse, self.ignore, self.mangle, self.quiet, self.sent, self.reads = set(), set(), False, False, [], 0
        self.quiet_after_send = False
        self.drop_after_send = False      # the link drops: a read after the send raises
        self.renumber = 0                 # a save the robot keeps under its id plus this
        self.keep_offset = None           # a save the robot keeps at this offset instead
        self.no_charge_periods = None

    async def read_no_charge_periods(self, timeout=15, strict=False):
        self.reads += 1
        if self.drop_after_send and self.sent:
            raise ConnectionError("not connected")
        if self.quiet:
            return None if strict else self.no_charge_periods
        self.no_charge_periods = scheduler.no_charge_periods({"state": 0, "data": [dict(p) for p in self.periods]})
        return self.no_charge_periods

    def publish(self, cmd, payload):
        self.sent.append((cmd, dict(payload)))
        self.quiet = self.quiet or self.quiet_after_send
        if cmd in self.refuse or cmd in self.ignore:
            return
        pid = payload["id"]
        if cmd == "del_no_charge_period":
            self.periods = [p for p in self.periods if p["id"] != pid]
        elif cmd == "enable_no_charge_period":
            for p in self.periods:
                if p["id"] == pid:
                    p["enable"] = payload["enable"]
        else:
            p = dict(payload)
            if self.mangle:
                p["end_time"] = "23:59:00"
            p["id"] = pid = pid + self.renumber
            if self.keep_offset:
                p["timezone"] = self.keep_offset
            self.periods = [q for q in self.periods if q["id"] != pid] + [p]


def setup(tmp_path, robot=None, ctx=None, gate=None):
    robot = robot or Robot()
    store, cloud, c = make_controller(tmp_path, ctx=ctx or good_ctx(**DOCKED))
    cloud.publish = robot.publish
    c.device_gate = lambda: gate

    def expect(cmd):
        fut = asyncio.get_running_loop().create_future()
        fut.set_result({"topic": cmd, "state": 1 if cmd in robot.refuse else 0, "msg": "no" if cmd in robot.refuse
                        else "ok"})
        return fut
    c._expect = expect
    return robot, store, c


def save(robot, c, op, **body):
    return run(nocharge.save(robot, c, asyncio.Lock(), op, body, tries=2, every=0))


SHOWN = {"start": "22:00", "end": "06:00", "enabled": True, "utc_offset_min": -300}   # the default robot's


def events(store, kind):
    return [e for e in store.events(100) if e["kind"] == kind]


# -- what goes out ----------------------------------------------------------------------------------------------------
def test_an_add_takes_the_lowest_free_id_and_the_panels_offset_as_the_app_writes_it(tmp_path, monkeypatch):
    robot = Robot([{"id": 1, "start_time": "01:00:00", "end_time": "02:00:00", "enable": True, "timezone": "+0:00"},
                   {"id": 3, "start_time": "03:00:00", "end_time": "04:00:00", "enable": True, "timezone": "+0:00"}])
    robot, store, c = setup(tmp_path, robot)
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "+5:30")
    r = save(robot, c, "add", start="13:00", end="15:00", enable=False)
    assert r["ok"] is True
    assert robot.sent == [("save_no_charge_period", {"id": 2, "start_time": "13:00:00", "end_time": "15:00:00",
                                                     "enable": False, "timezone": "+5:30"})]
    assert events(store, "no_charge_written") and store.versions(nocharge.VERSION_KIND)       # kept before the send


@pytest.mark.parametrize("gmtoff, want", [(-5 * 3600, "-5:00"), (19800, "+5:30"), (0, "+0:00"), (-12600, "-3:30"),
                                          (14 * 3600, "+14:00")])
def test_the_offset_is_written_as_the_app_writes_it(monkeypatch, gmtoff, want):
    class LT:
        tm_gmtoff = gmtoff
    monkeypatch.setattr(nocharge.time, "localtime", lambda ts=None: LT)
    assert nocharge.panel_offset() == want


def test_a_change_keeps_the_switch_and_a_switch_sends_only_id_and_enable(tmp_path):
    robot, store, c = setup(tmp_path)
    assert save(robot, c, "change", id=1, start="21:00", end="05:00", expect=SHOWN)["ok"]
    cmd, args = robot.sent[-1]
    assert cmd == "save_no_charge_period" and args["enable"] is True and args["start_time"] == "21:00:00"
    assert save(robot, c, "switch", id=1, enable=False, expect={**SHOWN, "start": "21:00", "end": "05:00"})["ok"]
    assert robot.sent[-1] == ("enable_no_charge_period", {"id": 1, "enable": False})


def test_a_delete_sends_only_the_id(tmp_path):
    robot, store, c = setup(tmp_path)
    r = save(robot, c, "delete", id=1, expect=SHOWN)
    assert r["ok"] and robot.sent == [("del_no_charge_period", {"id": 1})] and r["periods"] == []


@pytest.mark.parametrize("op, body", [
    ("add", {"start": "25:00", "end": "06:00"}), ("add", {"start": "22:00", "end": "22:00"}),
    ("add", {"start": "22:00", "end": "06:00", "enable": 1}), ("change", {"id": "1", "start": "01:00", "end": "02:00"}),
    ("change", {"id": 1, "start": "1:00", "end": "2:00", "expect": SHOWN}),
    ("switch", {"id": 1, "enable": "yes", "expect": SHOWN}), ("move", {})])
def test_bad_input_is_refused_before_anything_goes(tmp_path, op, body):
    robot, store, c = setup(tmp_path)
    with pytest.raises(ValueError):
        save(robot, c, op, **body)
    assert robot.sent == []


def test_a_period_whose_time_zone_changed_since_the_page_read_it_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path)
    for op, body in (("change", {"id": 1, "start": "01:00", "end": "02:00"}), ("switch", {"id": 1, "enable": False}),
                     ("delete", {"id": 1})):
        with pytest.raises(nocharge.Refused):
            save(robot, c, op, **body, expect={**SHOWN, "utc_offset_min": -240})
    assert robot.sent == []


def test_every_outcome_event_and_the_control_log_say_untested(tmp_path):
    robot, store, c = setup(tmp_path)
    assert save(robot, c, "switch", id=1, enable=False, expect=SHOWN)["ok"]
    robot.refuse.add("del_no_charge_period")
    save(robot, c, "delete", id=1, expect={**SHOWN, "enabled": False})
    for kind in ("no_charge_written", "no_charge_failed"):
        assert all("untested on a robot" in e["detail"] for e in events(store, kind)) and events(store, kind)
    logged = store.control_log(10)
    assert logged and all(r["result"].get("untested") == "untested on a robot" for r in logged)


def test_a_period_changed_since_the_page_read_it_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path)
    for op, body in (("switch", {"id": 1, "enable": False, "expect": {**SHOWN, "end": "07:00"}}),
                     ("delete", {"id": 1}), ("change", {"id": 9, "start": "01:00", "end": "02:00", "expect": SHOWN})):
        with pytest.raises(nocharge.Refused):
            save(robot, c, op, **body)
    assert robot.sent == []


def test_no_answer_before_the_write_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.quiet = True
    with pytest.raises(nocharge.Refused):
        save(robot, c, "add", start="01:00", end="02:00")
    assert robot.sent == []


def test_a_period_the_panel_cant_read_is_only_deleted(tmp_path):
    robot, store, c = setup(tmp_path, Robot([{"id": 4, "start_time": "x", "end_time": "06:00:00", "enable": True}]))
    shown = {"start": None, "end": "06:00", "enabled": True}
    with pytest.raises(nocharge.Refused):
        save(robot, c, "switch", id=4, enable=False, expect=shown)
    assert save(robot, c, "delete", id=4, expect=shown)["ok"]


# -- read back, put back -------------------------------------------------------------------------------------------
def test_a_change_that_reads_back_wrong_is_saved_back_with_its_own_offset(tmp_path, monkeypatch):
    robot, store, c = setup(tmp_path)
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "+1:00")
    robot.mangle = True
    r = save(robot, c, "change", id=1, start="21:00", end="05:00", expect=SHOWN)
    assert r["ok"] is False and "23:59" in r["error"]
    undo = robot.sent[-1]
    assert undo == ("save_no_charge_period", {"id": 1, "start_time": "22:00:00", "end_time": "06:00:00",
                                              "enable": True, "timezone": "-5:00"})
    # the robot mangles the put-back too: it is reported as not put back
    assert r["rollback_ok"] is False and "could not be put back" in events(store, "no_charge_failed")[0]["detail"]


def test_a_change_is_put_back_in_the_apps_offset_form_whatever_form_the_robot_listed(tmp_path):
    robot, store, c = setup(tmp_path, Robot([{"id": 1, "start_time": "22:00:00", "end_time": "06:00:00",
                                              "enable": True, "timezone": "-05:00"}]))
    robot.mangle = True
    save(robot, c, "change", id=1, start="21:00", end="05:00", expect=SHOWN)
    assert robot.sent[-1] == ("save_no_charge_period", {"id": 1, "start_time": "22:00:00", "end_time": "06:00:00",
                                                        "enable": True, "timezone": "-5:00"})


def test_a_change_of_a_period_whose_offset_cant_be_read_is_refused(tmp_path):
    robot, store, c = setup(tmp_path, Robot([{"id": 1, "start_time": "22:00:00", "end_time": "06:00:00",
                                              "enable": True, "timezone": "somewhere"}]))
    with pytest.raises(nocharge.Refused):
        save(robot, c, "change", id=1, start="21:00", end="05:00", expect=SHOWN)
    assert robot.sent == []


def test_a_save_kept_at_another_offset_is_not_taken_as_done(tmp_path, monkeypatch):
    robot, store, c = setup(tmp_path)
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "+1:00")
    robot.keep_offset = "+3:00"
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["ok"] is False and robot.sent[-1] == ("del_no_charge_period", {"id": 2})


def test_a_change_keeps_the_periods_own_offset_not_the_panels(tmp_path, monkeypatch):
    robot, store, c = setup(tmp_path, Robot([{"id": 1, "start_time": "22:00:00", "end_time": "06:00:00",
                                              "enable": True, "timezone": "-05:00"}]))
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "+0:00")
    assert save(robot, c, "change", id=1, start="21:00", end="05:00", expect=SHOWN)["ok"]
    assert robot.sent == [("save_no_charge_period", {"id": 1, "start_time": "21:00:00", "end_time": "05:00:00",
                                                     "enable": True, "timezone": "-5:00"})]


def test_an_add_is_refused_while_the_panel_runs_on_utc_with_no_tz(tmp_path, monkeypatch):
    robot, store, c = setup(tmp_path)
    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "+0:00")
    with pytest.raises(nocharge.Refused, match="TZ"):
        save(robot, c, "add", start="13:00", end="15:00")
    assert robot.sent == []
    monkeypatch.setenv("TZ", "UTC")                                  # really on UTC: said so, and allowed
    assert nocharge.zone_problem() is None
    monkeypatch.delenv("TZ")
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "-6:00")   # a mounted localtime: allowed
    assert nocharge.zone_problem() is None


def test_an_add_is_refused_while_a_listed_id_is_not_a_whole_number(tmp_path):
    robot, store, c = setup(tmp_path, Robot([{"id": "1", "start_time": "22:00:00", "end_time": "06:00:00",
                                              "enable": True, "timezone": "-5:00"}]))
    with pytest.raises(nocharge.Refused):
        save(robot, c, "add", start="13:00", end="15:00")
    assert robot.sent == []


def test_a_dropped_link_after_the_send_is_unverified_not_an_error(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.drop_after_send = True
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["unverified"] is True and len(robot.sent) == 1 and events(store, "no_charge_unverified")


def test_an_add_listed_under_another_id_is_reported_never_deleted(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.renumber = 5
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["ok"] is False and r["rollback_ok"] is False and "id 7" in r["error"] and len(robot.sent) == 1


def test_a_switch_the_robot_ignored_is_put_back_and_said_so(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.ignore = {"enable_no_charge_period"}
    r = save(robot, c, "switch", id=1, enable=False, expect=SHOWN)
    assert r["ok"] is False and r["rollback_ok"] is True
    assert robot.sent[-1] == ("enable_no_charge_period", {"id": 1, "enable": True})


def test_an_add_that_reads_back_wrong_is_deleted(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.mangle = True
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["ok"] is False and r["rollback_ok"] is True
    assert robot.sent[-1] == ("del_no_charge_period", {"id": 2}) and [p["id"] for p in r["periods"]] == [1]


def test_an_add_the_robot_never_listed_sends_nothing_more(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.ignore = {"save_no_charge_period"}
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["ok"] is False and len(robot.sent) == 1


def test_a_period_still_listed_after_a_delete_is_reported_never_sent_again(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.ignore = {"del_no_charge_period"}
    r = save(robot, c, "delete", id=1, expect=SHOWN)
    assert r["ok"] is False and "still listed" in r["error"] and len(robot.sent) == 1


def test_a_robot_refusal_changes_nothing_and_sends_nothing_more(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.refuse = {"save_no_charge_period"}
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["ok"] is False and len(robot.sent) == 1 and events(store, "no_charge_failed")


def test_no_answer_after_the_write_is_unverified(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.quiet_after_send = True
    r = save(robot, c, "add", start="13:00", end="15:00")
    assert r["unverified"] is True and r["rollback_ok"] is False and events(store, "no_charge_unverified")


# -- who and when ------------------------------------------------------------------------------------------------------
ARGS = {"save_no_charge_period": {"id": 2, "start_time": "13:00:00", "end_time": "15:00:00", "enable": True,
                                  "timezone": "-5:00"},
        "enable_no_charge_period": {"id": 1, "enable": False}, "del_no_charge_period": {"id": 1}}


def _verdict(cmd, actor="user", **ctx):
    checks = control.check(cmd, ARGS[cmd], good_ctx(**{**DOCKED, **ctx}), dict(control.GATE_DEFAULTS), actor)
    return control.verdict(checks, True)


@pytest.mark.parametrize("cmd", sorted(control.PERIODS))
def test_each_is_a_marked_untested_device_command_for_people_only(cmd):
    assert cmd in control.PERSON and cmd not in control.DEVICE and cmd in control.UNPROVED
    assert control.SAVED_AT[cmd] == "Charging" and cmd not in control.SAVED
    assert cmd not in mcp_server.COMMANDS
    assert _verdict(cmd)[0] is True
    for actor in ("scheduler", "guard", "mcp", "token"):
        assert "People only" in _verdict(cmd, actor)[1]


@pytest.mark.parametrize("cmd", sorted(control.PERIODS))
@pytest.mark.parametrize("over, word", [
    ({"on_charger": False}, "On its charger"), ({"on_charger": None}, "On its charger"),
    ({"plan_active": True}, "No plan"), ({"plan_active": None}, "No plan"), ({"running": True}, "No plan"),
    # the robot's own planning flag, as the writer's hold reads it: up, missing or not a whole number blocks
    ({"planning": 1}, "No plan"), ({"planning": 3}, "No plan"), ({"planning": None}, "No plan"),
    ({"planning": "0"}, "No plan"),
    ({"head_type": 1}, "head"), ({"head_type": 4}, "head"), ({"head_type": None}, "head"),
    ({"head_age_s": 9999}, "head"), ({"head_type": True}, "head")])
def test_the_charger_no_plan_and_the_head_are_needed_and_unknown_fails_closed(cmd, over, word):
    ok, reason = _verdict(cmd, **over)
    assert not ok and word in reason


@pytest.mark.parametrize("head", sorted(heads.ids(periods=True)))
def test_the_heads_the_app_offers_the_page_for(head):
    assert heads.ids(periods=True) == {3, 5, 10, 11}
    assert _verdict("del_no_charge_period", head_type=head)[0] is True


@pytest.mark.parametrize("cmd, args", [
    ("save_no_charge_period", {**ARGS["save_no_charge_period"], "extra": 1}),
    ("save_no_charge_period", {**ARGS["save_no_charge_period"], "start_time": "13:00"}),
    ("save_no_charge_period", {**ARGS["save_no_charge_period"], "timezone": "UTC"}),
    ("save_no_charge_period", {**ARGS["save_no_charge_period"], "end_time": "13:00:00"}),
    ("enable_no_charge_period", {"id": 1, "enable": 0}), ("del_no_charge_period", {"id": 0}),
    ("del_no_charge_period", {"id": True})])
def test_only_what_the_app_sends_is_built(cmd, args):
    assert control.period_args_problem(cmd, args)
    with pytest.raises(control.Refused):
        control.payload_for(cmd, args)


def test_control_send_refuses_them_outside_the_writer(tmp_path):
    robot, store, c = setup(tmp_path)
    r = run(c.send("del_no_charge_period", {"id": 1}))
    assert not r["sent"] and "Robot → Settings → Charging" in r["refused"] and robot.sent == []


def test_the_map_writing_switch_holds_them(tmp_path):
    robot, store, c = setup(tmp_path, gate="map writing is switched off")
    with pytest.raises(nocharge.Refused):
        save(robot, c, "add", start="13:00", end="15:00")
    assert robot.sent == []


def test_the_switch_turned_off_while_the_checks_were_gathered_still_stops_the_send(tmp_path, monkeypatch):
    robot, store, c = setup(tmp_path)
    monkeypatch.setattr(nocharge, "panel_offset", lambda ts=None: "-5:00")
    gate, gather = {"why": None}, c._context

    async def switched_off_meanwhile(args):
        out = await gather(args)
        gate["why"] = "map writing is switched off"        # PUT /api/settings/map_write_enabled takes no lock
        return out
    c.device_gate, c._context = (lambda: gate["why"]), switched_off_meanwhile
    with pytest.raises(nocharge.Refused):
        save(robot, c, "add", start="13:00", end="15:00")
    assert robot.sent == []


@pytest.mark.parametrize("planning", [0, -3])
def test_a_planning_flag_down_or_the_last_plans_error_code_is_idle(planning):
    assert _verdict("del_no_charge_period", planning=planning)[0] is True
    assert control.period_problem(good_ctx(**{**DOCKED, "planning": planning})) is None


def test_the_page_reason_reads_as_the_check(tmp_path):
    assert control.period_problem(good_ctx(**DOCKED)) is None
    assert "plan under way" in control.period_problem(good_ctx(**{**DOCKED, "planning": 1}))
    assert "not known" in control.period_problem(good_ctx(**{**DOCKED, "planning": None}))
    assert "charger" in control.period_problem(good_ctx(**{**DOCKED, "on_charger": False}))
    assert "Snow Blower" in control.period_problem(good_ctx(**{**DOCKED, "head_type": 1}))


def test_the_write_route_is_closed_to_api_tokens():
    assert ("POST", "/api/robot/charging") not in auth.TOKEN_WRITES


# -- the route: POST /api/robot/charging --------------------------------------------------------------------------------
@pytest.fixture
def route(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from app import main
    from app.store import Store
    monkeypatch.setenv("PANEL_AUTH", "off")
    calls, gate = [], {"why": None, "actor": "user"}

    async def fake_save(rec, controller, lock, op, body, *a, **k):
        calls.append((op, body))
        return {"ok": True}
    monkeypatch.setattr(nocharge, "save", fake_save)
    monkeypatch.setattr(main, "_period_block", lambda request: gate["why"])
    monkeypatch.setattr(main, "_actor", lambda request: gate["actor"])
    old = {k: getattr(main.app.state, k, None) for k in ("auth", "rec", "ops")}
    main.app.state.auth = auth.Auth(Store(str(tmp_path)))
    main.app.state.rec = SimpleNamespace()
    writer = SimpleNamespace(lock=asyncio.Lock())
    main.app.state.ops = SimpleNamespace(controller=None, device_lock=asyncio.Lock(), map_writer=writer)

    async def fake_save(rec, controller, lock, op, body, *a, **k):
        calls.append((op, body, writer.lock.locked()))
        return {"ok": True}
    monkeypatch.setattr(nocharge, "save", fake_save)
    yield SimpleNamespace(c=TestClient(main.app, base_url="http://panel.test"), calls=calls, gate=gate, writer=writer)
    for k, v in old.items():
        setattr(main.app.state, k, v)


ADD = {"op": "add", "start": "13:00", "end": "15:00", "enable": False, "confirm": True}


def test_the_route_saves_for_a_person_after_the_confirm(route):
    assert route.c.post("/api/robot/charging", json=ADD).json() == {"ok": True}
    assert route.calls == [("add", ADD, True)]          # under the writer's lock: no start goes out mid-save


def test_the_route_refuses_while_another_write_holds_the_writer(route):
    async def held():
        async with route.writer.lock:
            return await asyncio.to_thread(route.c.post, "/api/robot/charging", json=ADD)
    r = asyncio.run(held())
    assert r.status_code == 409 and "another write" in r.json()["detail"] and route.calls == []


def test_the_route_refuses_the_gate_anyone_but_a_person_and_no_confirm(route):
    route.gate["why"] = "map writing is off"
    assert route.c.post("/api/robot/charging", json=ADD).status_code == 409
    route.gate["why"] = None
    for actor in ("token", "mcp", "scheduler"):
        route.gate["actor"] = actor
        assert route.c.post("/api/robot/charging", json=ADD).status_code == 403
    route.gate["actor"] = "user"
    for confirm in (None, False, 1, "true"):
        assert route.c.post("/api/robot/charging", json={**ADD, "confirm": confirm}).status_code == 400
    assert route.calls == []
