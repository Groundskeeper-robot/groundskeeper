"""The snow blower's Work Preferences (#319, app/snowprefs.py, ADR 0022): the robot's global settings go back as the
app saves them, with only the six preference keys ever changed; a value the robot didn't keep puts the old record
back."""
import asyncio
import copy

import pytest

from app import demo_robot, snowprefs
from app import mapwrite as mw
from app.robotbody import ESSENTIAL_CORE, UNIVERSAL_BODY
from app.store import Store

REC = demo_robot.global_params()


class Robot:
    """Answers read_global_params and keeps what save_global_params sends: the keys sent replace, the rest stay."""

    def __init__(self, rec=REC, ignore=(), refuse=False, drop=()):
        self.rec, self.ignore, self.refuse, self.drop = copy.deepcopy(rec), set(ignore), refuse, set(drop)
        self.sent, self.pending = [], {}

    def expect(self, cmd):
        fut = asyncio.get_running_loop().create_future()
        self.pending.setdefault(cmd, []).append(fut)
        return fut

    def publish(self, cmd, payload):
        self.sent.append((cmd, copy.deepcopy(payload)))
        if not self.refuse:
            for k, v in payload.items():
                if k not in self.ignore:
                    self.rec[k] = copy.deepcopy(v)
            for k in self.drop:                          # a robot that resets a key the save leaves out
                self.rec[k] = 0
            self.ignore = self.drop = set()              # only the first save is mangled
        for fut in self.pending.pop(cmd, []):
            fut.set_result({"state": -1 if self.refuse else 0, "msg": "busy" if self.refuse else "", "data": ""})

    async def read(self):
        return {"state": 0, "msg": "", "data": copy.deepcopy(self.rec)}


async def _none():
    return {}


def run(robot, tmp_path, changes, **kw):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    return store, asyncio.run(snowprefs.write(w, changes, robot.read, **kw))


def test_the_save_is_the_read_less_the_keys_the_app_leaves_out(tmp_path):
    robot = Robot()
    store, r = run(robot, tmp_path, {"close_roller_battery": 14})
    assert r["ok"] and not r.get("unchanged"), r
    (cmd, sent), = robot.sent
    assert cmd == "save_global_params" and list(sent) == list(snowprefs.MODEL_KEYS)
    assert not set(sent) & snowprefs.LEFT_OUT
    assert sent["close_roller_battery"] == 14
    assert {k: v for k, v in sent.items() if k != "close_roller_battery"} == \
        {k: REC[k] for k in snowprefs.MODEL_KEYS if k != "close_roller_battery"}
    assert any(e["kind"] == "snow_prefs_written" for e in store.events(5))


def test_the_snow_schedule_switches_go_back_as_read(tmp_path):
    robot = Robot({**REC, "enable_weather_schedule": True, "enable_no_notice": False})
    run(robot, tmp_path, {"anti_freeze_ctl": True}, confirmed=True)
    sent = robot.sent[0][1]
    assert sent["enable_weather_schedule"] is True and sent["enable_no_notice"] is False


@pytest.mark.parametrize("key", ["enable_weather_schedule", "enable_no_notice", "recharge_battery", "max_vel",
                                 "plan_speed", "id", "enable_snowbot_bypass"])
def test_only_the_six_preferences_can_change(tmp_path, key):
    robot = Robot()
    with pytest.raises(ValueError, match="cannot be changed here"):
        run(robot, tmp_path, {key: True})
    assert robot.sent == []


@pytest.mark.parametrize("changes", [
    {"close_roller_battery": 9}, {"close_roller_battery": 16}, {"close_roller_battery": 12.5},
    {"close_roller_battery": True}, {"stable_roller_current": 42}, {"stable_roller_current": 60},
    {"docking_station_clean_times": 3}, {"docking_station_snow_throw_dir": 90},
    {"plan_roller_stop": 1}, {"anti_freeze_ctl": "on"}])
def test_a_value_outside_the_apps_range_is_refused(tmp_path, changes):
    robot = Robot()
    with pytest.raises(ValueError):
        run(robot, tmp_path, changes, confirmed=True, body=ESSENTIAL_CORE)
    assert robot.sent == []


def test_switching_anti_freeze_on_needs_the_confirmation(tmp_path):
    robot = Robot()
    with pytest.raises(ValueError, match="confirm"):
        run(robot, tmp_path, {"anti_freeze_ctl": True})
    assert robot.sent == []
    _, r = run(robot, tmp_path, {"anti_freeze_ctl": True}, confirmed=True)
    assert r["ok"] and robot.rec["anti_freeze_ctl"] is True
    _, r = run(robot, tmp_path, {"anti_freeze_ctl": False})          # switching it off needs none
    assert r["ok"] and robot.rec["anti_freeze_ctl"] is False


def test_the_throw_direction_values_follow_the_robots_body():
    def opts(rec, body):
        return next(f for f in snowprefs.fields(rec, body) if f["key"] == "docking_station_snow_throw_dir")
    assert opts(REC, UNIVERSAL_BODY)["options"] == [[0, "Left"], [90, "Front"], [180, "Right"]]
    assert opts(REC, ESSENTIAL_CORE)["options"] == [[10, "Left"], [105, "Front"], [200, "Right"]]
    assert opts(REC, None)["options"] == [[10, "Left"], [105, "Front"], [200, "Right"]]      # from the stored 105
    assert opts({**REC, "docking_station_snow_throw_dir": 90}, None)["options"][1] == [90, "Front"]
    unknown = opts({**REC, "docking_station_snow_throw_dir": 45}, None)
    assert unknown["options"] == [] and "body" in unknown["why"]


def test_rows_the_app_would_hide_are_read_only(tmp_path):
    rows = {f["key"]: f for f in snowprefs.fields({**REC, "stable_roller_current": 0.0,
                                                   "docking_station_clean_times": 0}, ESSENTIAL_CORE)}
    assert rows["stable_roller_current"]["why"] and rows["docking_station_snow_throw_dir"]["why"]
    assert rows["close_roller_battery"]["why"] is None
    robot = Robot({**REC, "docking_station_clean_times": 0})
    with pytest.raises(ValueError, match="dock clearing"):
        run(robot, tmp_path, {"docking_station_snow_throw_dir": 200}, body=ESSENTIAL_CORE)
    assert robot.sent == []


def test_the_intake_value_is_sent_in_the_type_the_robot_reports(tmp_path):
    robot = Robot()
    run(robot, tmp_path, {"stable_roller_current": 50})
    assert robot.sent[0][1]["stable_roller_current"] == 50.0
    assert isinstance(robot.sent[0][1]["stable_roller_current"], float)


@pytest.mark.parametrize("rec, why", [
    ({k: v for k, v in REC.items() if k != "trimmer_blade_speed"}, "lack"),
    ({**REC, "brand_new_setting": 1}, "does not know")])
def test_a_read_that_cannot_go_back_whole_is_not_saved(tmp_path, rec, why):
    robot = Robot(rec)
    assert why in snowprefs.read_problem(rec)
    with pytest.raises(ValueError, match=why):
        run(robot, tmp_path, {"close_roller_battery": 14})
    assert robot.sent == []


def test_enable_charging_retry_goes_back_when_the_robot_has_it(tmp_path):
    robot = Robot({**REC, "enable_charging_retry": None})
    _, r = run(robot, tmp_path, {"close_roller_battery": 14})
    assert r["ok"] and "enable_charging_retry" in robot.sent[0][1] and robot.sent[0][1]["enable_charging_retry"] is None


def test_nothing_is_sent_when_the_robot_already_has_the_value(tmp_path):
    robot = Robot()
    _, r = run(robot, tmp_path, {"close_roller_battery": REC["close_roller_battery"]})
    assert r["ok"] and r["unchanged"] and robot.sent == []


def test_a_value_the_robot_did_not_keep_puts_the_old_record_back(tmp_path):
    robot = Robot(ignore={"close_roller_battery"})
    store, r = run(robot, tmp_path, {"close_roller_battery": 14, "docking_station_clean_times": 2})
    assert not r["ok"] and r["rollback_ok"] and "close_roller_battery" in r["error"], r
    assert robot.rec["docking_station_clean_times"] == REC["docking_station_clean_times"]   # the other change went back
    assert [c for c, _ in robot.sent] == ["save_global_params"] * 2
    assert any(e["kind"] == "snow_prefs_failed" for e in store.events(5))


def test_a_left_out_key_the_robot_reset_is_a_mismatch_that_cannot_be_put_back(tmp_path):
    robot = Robot(drop={"max_vel"})
    store, r = run(robot, tmp_path, {"close_roller_battery": 14})
    assert not r["ok"] and r["rollback_ok"] is False and "max_vel" in r["error"], r
    assert any("NOT restored" in e["detail"] for e in store.events(5) if e["kind"] == "snow_prefs_failed")


def test_a_refusal_by_the_robot_changes_nothing(tmp_path):
    robot = Robot(refuse=True)
    store, r = run(robot, tmp_path, {"close_roller_battery": 14})
    assert not r["ok"] and robot.rec == REC
    assert len(robot.sent) == 1                              # nothing changed, so nothing is put back
    assert "rollback_ok" not in r and "refused" in r["error"] and "busy" in r["error"]
    assert not any("NOT restored" in e["detail"] for e in store.events(5))


def test_a_read_back_that_fails_is_unverified_and_nothing_is_sent_again(tmp_path):
    robot, reads = Robot(), []

    async def read():
        reads.append(1)
        if len(reads) > 1:
            raise TimeoutError("no reply")
        return await robot.read()
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    r = asyncio.run(snowprefs.write(w, {"close_roller_battery": 14}, read))
    assert not r["ok"] and r["unverified"] and "after" not in r and len(robot.sent) == 1
    assert any(e["kind"] == "snow_prefs_unverified" for e in store.events(5))


def test_a_page_that_showed_other_values_is_refused(tmp_path):
    robot = Robot()
    with pytest.raises(mw.WriteRefused, match="changed since"):
        run(robot, tmp_path, {"close_roller_battery": 14}, expect={"close_roller_battery": 10})
    assert robot.sent == []


def test_the_gate_is_asked_again_under_the_lock(tmp_path):
    robot = Robot()
    with pytest.raises(mw.WriteRefused, match="on its charger"):
        run(robot, tmp_path, {"close_roller_battery": 14}, check=lambda: "the robot must be on its charger")
    assert robot.sent == []


def test_the_control_log_keeps_the_six_keys_not_the_whole_record(tmp_path):
    robot = Robot()
    store, _ = run(robot, tmp_path, {"close_roller_battery": 14})
    row = next(r for r in store.control_log(5) if r["cmd"] == "save_global_params")
    assert "close_roller_battery" in row["args"] and "recharge_battery" not in row["args"]


# -- the routes ---------------------------------------------------------------------------------------------------
def _request(tmp_path, head=1, t=None, head_age=5.0):
    """A request whose settings gate is open (docked, idle, map writing on) with `head` on the robot."""
    import time
    from types import SimpleNamespace
    robot = Robot()
    store = Store(str(tmp_path))
    store.set_setting("map_write_enabled", True)
    writer = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")

    async def request(cmd, timeout=15, payload=None):
        assert (cmd, payload) == ("read_global_params", {"id": 1})
        return await robot.read()
    rec = SimpleNamespace(store=store, t={"charging": 2} if t is None else t, snapshot_at=time.time(), run_id=None,
                          plan_active=lambda: False, can_read=lambda: True, request=request, sn="YB0000DEMO0001",
                          head_type=head, head_at=time.time() - head_age)
    ops = SimpleNamespace(link=SimpleNamespace(why_no_writes=lambda: None), map_writer=writer,
                          controller=SimpleNamespace(start_settling=lambda: None))
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec, ops=ops, store=store))), robot


def test_the_page_gets_six_rows_and_no_block_with_the_snow_blower_docked(tmp_path):
    from app import main
    req, _ = _request(tmp_path)
    d = asyncio.run(main.snow_preferences(req))
    assert [f["key"] for f in d["fields"]] == list(snowprefs.KEYS) and d["blocked"] is None
    assert "YB0000DEMO0001" not in str(d)


def test_a_save_through_the_route_reaches_the_robot(tmp_path):
    from app import main
    req, robot = _request(tmp_path)
    r = asyncio.run(main.put_snow_preferences(req, {"changes": {"plan_roller_stop": True},
                                                    "expect": {"plan_roller_stop": False}}))
    assert r["ok"] and robot.rec["plan_roller_stop"] is True


def test_a_save_answers_with_the_rows_as_they_are_now(tmp_path):
    """Dock clearing passes decides whether the throw direction can be changed: the answer carries that."""
    from app import main
    req, _ = _request(tmp_path)

    def throw_why(passes):
        r = asyncio.run(main.put_snow_preferences(req, {"changes": {"docking_station_clean_times": passes}}))
        assert r["ok"], r
        rows = {f["key"]: f for f in r["fields"]}
        assert rows["docking_station_clean_times"]["value"] == passes
        return rows["docking_station_snow_throw_dir"]["why"]
    assert throw_why(0) and throw_why(1) is None and throw_why(0)


@pytest.mark.parametrize("head, age", [(5, 5.0), (None, 5.0), (0, 5.0), (1, 99999.0)],
                         ids=["a mower", "no head heard", "no head on", "a stale snow blower report"])
def test_the_save_needs_the_snow_blower_on_the_robot(tmp_path, head, age):
    from fastapi import HTTPException
    from app import main
    req, robot = _request(tmp_path, head=head, head_age=age)
    assert asyncio.run(main.snow_preferences(req))["blocked"] == "the snow blower must be on the robot"
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_snow_preferences(req, {"changes": {"close_roller_battery": 14}}))
    assert e.value.status_code == 409 and robot.sent == []


def test_the_save_needs_the_robot_on_its_charger(tmp_path):
    from fastapi import HTTPException
    from app import main
    req, robot = _request(tmp_path, t={"charging": 0})
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_snow_preferences(req, {"changes": {"close_roller_battery": 14}}))
    assert e.value.detail == "the robot must be on its charger" and robot.sent == []


def test_anti_freeze_on_through_the_route_needs_confirm_true(tmp_path):
    from fastapi import HTTPException
    from app import main
    req, robot = _request(tmp_path)
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_snow_preferences(req, {"changes": {"anti_freeze_ctl": True}, "confirm": "yes"}))
    assert e.value.status_code == 400 and robot.sent == []
    assert asyncio.run(main.put_snow_preferences(req, {"changes": {"anti_freeze_ctl": True}, "confirm": True}))["ok"]
