"""Saving the snow blower's settings (app/snowsettings.py write, PUT /api/snow-settings/{kind}/{id}): the payload the
app's model builds from the read (a static read of app 3.20.2, docs/dev/map-writes.md), the app's ranges, the
read-back that puts the old values back, the gate inside the writer's lock and the robot backup before the send. The
fake robot keeps one record per feature and merges a save into it. Every value here is made up."""
import asyncio
import copy
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import auth, main, mapwrite as mw, mcp_server, robotbody, snowsettings as ss
from app.store import Store

PASS = {"roller_speed": 1600, "chute_0_angle": 0, "chute_180_angle": 170, "pitch_0_angle": 40, "pitch_45_angle": 12,
        "land_push_pod_place": 30, "rotate_push_pod_place": 15, "plan_speed": 0.5, "heavy_snow_mode": False}
AREA = {"id": 7, "gap": 0.45, "clean_times": 1, "contract_dis": 0.1, "edge_circles": 1, "edge_direction_mode": 0,
        "route_offset_enable": True, "first_clean_params": PASS,
        "double_clean_params": {**PASS, "roller_speed": 1300, "heavy_snow_mode": False}}
PATHWAY = {"id": 20, "roller_speed": 1400, "chute_0_angle": 0, "chute_180_angle": 170, "pitch_0_angle": 40,
           "pitch_45_angle": 12, "land_push_pod_place": 50, "rotate_push_pod_place": 15, "plan_speed": 0.4,
           "obs_avoid": True, "sensor_switch": 1}
WALK_PASS = {k: v for k, v in PASS.items() if k != "heavy_snow_mode"}
SIDEWALK = {"id": 30, "clean_times": 1, "first_clean_params": WALK_PASS,
            "double_clean_params": {**WALK_PASS, "roller_speed": 1300}, "patrol_level": 0, "patrol_turn_mode": 0,
            "patrol_custom_push_freq": 0, "patrol_ped_or_ani": 0, "custom_app_title": "", "single_alert_or_five_sec": 0,
            "detected_abnormal_push_options": 0, "turning_mode": 0, "tow_length": 0.6, "tow_width": 0.6}
MAP = {"areas": [{"id": 7, "name": "Drive", "labels": [1]}, {"id": 8, "name": "Lawn", "labels": [3]}],
       "pathways": [{"id": 20, "name": "Path"}],
       "sidewalks": [{"id": 30, "name": "Walk", "head_type": 1}, {"id": 31, "name": "Patrol", "head_type": 4}]}
RECORDS = {("areas", 7): AREA, ("pathways", 20): PATHWAY, ("sidewalks", 30): SIDEWALK}
KIND = {"save_area_params": "areas", "save_pathway_params": "pathways", "save_sidewalk_params": "sidewalks",
        "read_area_params": "areas", "read_pathway_params": "pathways", "read_sidewalk_params": "sidewalks"}


class SnowRobot:
    """Keeps one record per feature; a save is merged into it (keys the save leaves out stay). `ignore`: keys the robot
    keeps its old value for; `drop`: keys a save resets; `defaults`: features never saved (read answers id 0)."""

    def __init__(self, ignore=(), drop=(), defaults=(), fail=(), silent=(), read_fails_after_save=False,
                 fill_nulls=False, refuse=False, stale_reads=0, zero_after_save=False):
        self.records = {k: copy.deepcopy(v) for k, v in RECORDS.items()}
        self.ignore, self.drop, self.defaults = set(ignore), set(drop), set(defaults)
        self.fail, self.silent, self.read_fails_after_save = set(fail), set(silent), read_fails_after_save
        self.fill_nulls, self.refuse, self.stale_reads = fill_nulls, refuse, stale_reads  # nulls kept as defaults;
        self.zero_after_save, self.old = zero_after_save, {}     # state -1, nothing kept; reads that lag the save
        self.sent, self.pending, self.saved = [], {}, False

    def expect(self, cmd):
        fut = asyncio.get_running_loop().create_future()
        self.pending.setdefault(cmd, []).append(fut)
        return fut

    def publish(self, cmd, payload):
        self.sent.append((cmd, copy.deepcopy(payload)))
        if cmd in self.fail:
            raise ConnectionError("the cloud is not connected")
        reply = self._apply(cmd, payload)
        if cmd in self.silent:
            return
        for fut in self.pending.pop(cmd, []):
            fut.set_result(reply)

    def _apply(self, cmd, payload):
        if cmd not in ss.SAVES.values():
            return {"state": 0, "msg": "", "data": ""}
        self.saved = True
        key = (KIND[cmd], payload["id"])
        if self.refuse:
            return {"state": -1, "msg": "refused", "data": ""}
        old = self.records[key]
        self.old.setdefault(key, copy.deepcopy(old))
        rec = copy.deepcopy(old)

        def kept(pk, pv):
            return pv if pv is not None or not self.fill_nulls else ss.PASS_NULLABLE.get(pk)
        for k, v in payload.items():
            if k in ss.PASSES and isinstance(v, dict):
                rec[k] = {**rec.get(k, {}), **{pk: kept(pk, pv) for pk, pv in v.items()
                                               if f"{k}.{pk}" not in self.ignore and kept(pk, pv) is not None}}
                for pk in list(rec[k]):
                    if f"{k}.{pk}" in self.drop:
                        rec[k].pop(pk)
            elif k not in self.ignore and kept(k, v) is not None:
                rec[k] = kept(k, v)
        self.records[key] = rec
        self.defaults.discard(key)
        return {"state": 0, "msg": "Area settings saved successfully.", "data": ""}

    async def read(self, cmd, fid):
        key = (KIND[cmd], fid)
        if self.read_fails_after_save and self.saved:
            raise asyncio.TimeoutError()
        if key in self.defaults or (self.zero_after_save and self.saved):
            return {"state": 0, "msg": "", "data": {**copy.deepcopy(self.records[key]), "id": 0}}
        if self.stale_reads and key in self.old:
            self.stale_reads -= 1
            return {"state": 0, "msg": "", "data": copy.deepcopy(self.old[key])}
        return {"state": 0, "msg": "", "data": copy.deepcopy(self.records[key])}

    async def read_map(self):
        return copy.deepcopy(MAP)

    async def read_params(self, pid):
        return None

    async def read_areas(self):
        return {a["id"]: a for a in MAP["areas"]}

    def saves(self):
        return [(c, p) for c, p in self.sent if c in ss.SAVES.values()]


def writer(robot, tmp_path, backup=None):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: None,
                     robot.read_areas)
    if backup:
        w.before_write = backup
    return store, w


def save(robot, tmp_path, kind, fid, changes, **kw):
    store, w = writer(robot, tmp_path, kw.pop("backup", None))
    return store, asyncio.run(ss.write(w, kind, fid, changes, robot.read, **kw))


# -- what is sent ------------------------------------------------------------------------------------------------------
def test_an_area_save_is_the_apps_model_of_the_read(tmp_path):
    robot = SnowRobot()
    _, r = save(robot, tmp_path, "areas", 7, {"first_clean_params.roller_speed": 1800})
    assert r["ok"], r
    (cmd, p), = robot.saves()
    assert cmd == "save_area_params"
    assert set(p) == {"id", "gap", "clean_times", "contract_dis", "edge_circles", "edge_direction_mode",
                      "route_offset_enable", "first_clean_params", "double_clean_params"}
    assert p["id"] == 7 and p["first_clean_params"]["roller_speed"] == 1800
    for name in ss.PASSES:                       # the push-snow key the app's model doesn't know is left out
        assert set(p[name]) == {*ss.PASS_INTS, "plan_speed", "heavy_snow_mode"}
    assert p["double_clean_params"] == {k: v for k, v in AREA["double_clean_params"].items()
                                        if k != "rotate_push_pod_place"}


def test_a_pathway_save_is_flat_with_heavy_snow_mode_null_and_no_sensor_switch(tmp_path):
    robot = SnowRobot()
    _, r = save(robot, tmp_path, "pathways", 20, {"plan_speed": 0.6})
    assert r["ok"], r
    (cmd, p), = robot.saves()
    assert cmd == "save_pathway_params"
    assert p == {**{k: PATHWAY[k] for k in ss.PASS_INTS}, "plan_speed": 0.6, "heavy_snow_mode": None,
                 "obs_avoid": True, "id": 20}


def test_a_sidewalk_save_adds_gap_0_and_a_null_cleaning_mode_and_leaves_out_the_tow_keys(tmp_path):
    robot = SnowRobot()
    _, r = save(robot, tmp_path, "sidewalks", 30, {"first_clean_params.land_push_pod_place": 40})
    assert r["ok"], r
    (cmd, p), = robot.saves()
    assert cmd == "save_sidewalk_params"
    assert p["gap"] == 0.0 and isinstance(p["gap"], float) and "tow_length" not in p and "tow_width" not in p
    assert p["first_clean_params"]["heavy_snow_mode"] is None and p["first_clean_params"]["land_push_pod_place"] == 40
    assert {"patrol_level", "turning_mode", "custom_app_title"} <= set(p)


def test_a_null_the_read_had_goes_out_as_the_apps_default():
    rec = {**AREA, "edge_circles": None, "first_clean_params": {**PASS, "heavy_snow_mode": None}}
    p = ss.save_payload("areas", rec, {}, 7)
    assert p["edge_circles"] == 0 and p["first_clean_params"]["heavy_snow_mode"] is False
    walk = {**SIDEWALK, "custom_app_title": None}
    assert "custom_app_title" not in ss.save_payload("sidewalks", walk, {}, 30)     # the model keeps a null: not sent


# -- the app's ranges --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,changes", [
    ("areas", {"first_clean_params.roller_speed": 1500}),          # on no table
    ("areas", {"first_clean_params.roller_speed": 1300}),          # the second pass's table only
    ("areas", {"first_clean_params.pitch_0_angle": 43}),
    ("areas", {"first_clean_params.pitch_45_angle": -1}),
    ("areas", {"first_clean_params.pitch_0_angle": 30.5}),
    ("areas", {"first_clean_params.pitch_45_angle": 41}),          # the lower end above the upper
    ("areas", {"first_clean_params.land_push_pod_place": 9}),
    ("areas", {"first_clean_params.land_push_pod_place": 65}),
    ("areas", {"first_clean_params.plan_speed": 0.35}),
    ("areas", {"first_clean_params.heavy_snow_mode": 1}),
    ("areas", {"first_clean_params.chute_180_angle": 160}),        # no control in the app
    ("areas", {"first_clean_params.obs_avoid": False}),
    ("areas", {"first_clean_params.rotate_push_pod_place": 10}),
    ("areas", {"gap": 0.5}),
    ("areas", {"clean_times": 3}),
    ("areas", {"clean_times": True}),
    ("areas", {"double_clean_params.roller_speed": 1600}),         # the second pass, with Work twice off
    ("areas", {"edge_circles": 2}),
    ("areas", {"route_offset_enable": 1}),
    ("pathways", {"roller_speed": 1300}),
    ("pathways", {"heavy_snow_mode": True}),                       # the pathway page has no Cleaning mode
    ("pathways", {"obs_avoid": False}),                            # matched to its switch only by inference
    ("pathways", {"sensor_switch": 0}),
    ("sidewalks", {"gap": 0.45}),                                  # the sidewalk's read has no gap
    ("sidewalks", {"first_clean_params.heavy_snow_mode": True}),   # nor a Cleaning mode
    ("sidewalks", {"turning_mode": 1}),                            # the option's value is not traced
])
def test_a_value_outside_the_apps_range_or_choices_is_refused_before_anything_is_sent(tmp_path, kind, changes):
    robot = SnowRobot()
    fid = {"areas": 7, "pathways": 20, "sidewalks": 30}[kind]
    with pytest.raises(ValueError):
        save(robot, tmp_path, kind, fid, changes)
    assert robot.sent == []


def test_the_apps_choices_and_ends_are_accepted():
    first = {"roller_speed": 1250, "pitch_0_angle": 42, "pitch_45_angle": 0, "land_push_pod_place": 64,
             "plan_speed": 0.7, "heavy_snow_mode": True}
    p = ss.save_payload("areas", AREA, {**{f"first_clean_params.{k}": v for k, v in first.items()},
                                        "gap": 0.3, "clean_times": 2}, 7)
    assert p["first_clean_params"]["pitch_0_angle"] == 42 and p["gap"] == 0.3 and p["clean_times"] == 2
    twice = {**AREA, "clean_times": 2}
    assert ss.save_payload("areas", twice, {"route_offset_enable": False}, 7)["route_offset_enable"] is False
    assert ss.save_payload("areas", twice, {"double_clean_params.roller_speed": 1900}, 7)["double_clean_params"][
        "roller_speed"] == 1900
    assert ss.save_payload("pathways", PATHWAY, {"land_push_pod_place": 10.0}, 20)["land_push_pod_place"] == 10


def test_offset_is_changed_only_with_work_twice_on():
    with pytest.raises(ValueError, match="cannot be changed"):
        ss.save_payload("areas", AREA, {"route_offset_enable": False}, 7)      # AREA: Work twice off


@pytest.mark.parametrize("key,stored", [("pitch_0_angle", 50), ("land_push_pod_place", 5)])
def test_a_stored_value_outside_the_known_range_stays_read_only(key, stored):
    rec = {**PATHWAY, key: stored}                          # a deflector set on the body the app calls Snow24
    assert ss.edit_spec("pathways", key, rec) is None
    with pytest.raises(ValueError, match="cannot be changed"):
        ss.save_payload("pathways", rec, {key: 20}, 20)
    p = ss.save_payload("pathways", rec, {"plan_speed": 0.6}, 20)
    assert p[key] == stored                                 # sent back as read


@pytest.mark.parametrize("rec,why", [
    ({**AREA, "first_clean_params": {k: v for k, v in PASS.items() if k != "roller_speed"}}, "lack"),
    ({**AREA, "first_clean_params": {**PASS, "plan_speed": None}}, "lack"),
    ({**AREA, "gap": None}, "lack"),
    ({**AREA, "clean_times": 0}, "lack"),
    ({**AREA, "path_max_low_cfd_dis": 10.0}, "does not know"),
    ({**AREA, "first_clean_params": {**PASS, "new_key": 1}}, "does not know"),
])
def test_a_read_the_panel_cant_save_back_whole_is_refused(rec, why):
    assert why in ss.save_problem("areas", rec)
    with pytest.raises(ValueError, match=why):
        ss.save_payload("areas", rec, {"gap": 0.3}, 7)


# -- read back, put back --------------------------------------------------------------------------------------------
def test_a_save_the_robot_keeps_is_read_back_and_logged(tmp_path):
    robot = SnowRobot()
    store, r = save(robot, tmp_path, "areas", 7, {"gap": 0.3, "first_clean_params.heavy_snow_mode": True})
    assert r["ok"] and r["after"]["gap"] == 0.3 and "robot_backup" in r
    assert [c for c, _ in robot.sent].count("save_area_params") == 1
    assert "save_clean_area" not in [c for c, _ in robot.sent]       # the app saves the area only when it changed it
    assert any(e["kind"] == "snow_settings_written" for e in store.events(limit=10))


def test_a_read_back_mismatch_puts_the_old_values_back(tmp_path):
    robot = SnowRobot(ignore={"first_clean_params.roller_speed"}, drop=set())
    store, r = save(robot, tmp_path, "areas", 7, {"first_clean_params.roller_speed": 1800, "gap": 0.3})
    assert not r["ok"] and r["rollback_ok"] is True and "first_clean_params.roller_speed" in r["error"]
    first, back = robot.saves()
    assert first[1]["gap"] == 0.3 and back[1] == ss.save_payload("areas", AREA, {}, 7)
    assert robot.records[("areas", 7)]["gap"] == 0.45
    assert any(e["kind"] == "snow_settings_failed" and "restored" in e["detail"] for e in store.events(limit=10))


def test_a_key_the_save_left_out_that_the_robot_then_lost_is_a_mismatch(tmp_path):
    robot = SnowRobot(drop={"first_clean_params.rotate_push_pod_place"})
    store, r = save(robot, tmp_path, "areas", 7, {"gap": 0.3})
    assert not r["ok"] and "first_clean_params.rotate_push_pod_place" in r["error"]
    assert r["rollback_ok"] is False                 # the app's save can't carry it back: the owner is told
    assert any("NOT restored" in e["detail"] for e in store.events(limit=10))


def test_a_save_that_cannot_be_read_back_is_unverified(tmp_path):
    robot = SnowRobot(read_fails_after_save=True)
    store, r = save(robot, tmp_path, "pathways", 20, {"plan_speed": 0.6})
    assert not r["ok"] and r["unverified"] and "robot_backup" in r
    assert any(e["kind"] == "snow_settings_unverified" for e in store.events(limit=10))


def test_a_null_the_robot_keeps_as_the_apps_default_is_not_a_mismatch(tmp_path):
    robot = SnowRobot(fill_nulls=True)                     # the pathway's heavy_snow_mode: sent null, kept as false
    store, r = save(robot, tmp_path, "pathways", 20, {"plan_speed": 0.6})
    assert r["ok"] and r["after"]["heavy_snow_mode"] is False and len(robot.saves()) == 1


@pytest.mark.parametrize("robot,word", [(SnowRobot(ignore={"gap"}), "did not apply it"),
                                        (SnowRobot(refuse=True), "no confirmation from the robot")])
def test_a_save_the_robot_did_not_apply_is_reported_and_nothing_is_put_back(tmp_path, robot, word):
    store, r = save(robot, tmp_path, "areas", 7, {"gap": 0.3})
    assert not r["ok"] and word in r["error"] and "robot_backup" in r and "rollback_ok" not in r
    assert len(robot.saves()) == 1                          # the old values are still there: no second write
    assert any(e["kind"] == "snow_settings_failed" and "not applied" in e["detail"] for e in store.events(limit=10))


def test_a_late_read_back_of_the_old_state_is_looked_at_again(tmp_path):
    robot = SnowRobot(stale_reads=1)
    store, r = save(robot, tmp_path, "areas", 7, {"gap": 0.3})
    assert r["ok"] and r["after"]["gap"] == 0.3 and len(robot.saves()) == 1


def test_a_read_back_with_id_0_is_a_mismatch_and_is_put_back(tmp_path):
    robot = SnowRobot(zero_after_save=True)
    store, r = save(robot, tmp_path, "areas", 7, {"gap": 0.3})
    assert not r["ok"] and "id" in r["error"].split("for ")[1].split(", ") and len(robot.saves()) == 2


def test_a_refusal_at_the_send_after_the_backup_still_carries_it(tmp_path):
    robot = SnowRobot()
    store, w = writer(robot, tmp_path, backup=lambda what: _made(what))
    asked = []                    # backup_first asks the gate first (it passes), the save's own send again (it doesn't)
    w.start_block = lambda cmd: asked.append(cmd) or (None if len(asked) == 1 else "the robot must be on its charger")
    r = asyncio.run(ss.write(w, "areas", 7, {"gap": 0.3}, robot.read))
    assert not r["ok"] and "charger" in r["error"] and r["robot_backup"]["note"] == "made" and robot.saves() == []
    assert any(e["kind"] == "snow_settings_failed" for e in store.events(limit=10))


async def _made(what):
    return {"backup": {"id": 5}, "note": "made"}


def test_a_second_pass_change_with_work_twice_turned_off_is_refused():
    twice = {**AREA, "clean_times": 2}
    with pytest.raises(ValueError, match="Work twice on"):
        ss.save_payload("areas", twice, {"clean_times": 1, "double_clean_params.roller_speed": 1900}, 7)


def test_a_save_that_cannot_be_sent_says_so(tmp_path):
    robot = SnowRobot(fail={"save_sidewalk_params"})
    store, r = save(robot, tmp_path, "sidewalks", 30, {"clean_times": 2})
    assert not r["ok"] and "not sent" in r["error"] and "robot_backup" in r


def test_a_save_whose_reply_is_lost_is_still_read_back(tmp_path):
    robot = SnowRobot(silent={"save_pathway_params"})
    _, w = writer(robot, tmp_path)
    mw.REPLY_TIMEOUT_S, keep = 0.01, mw.REPLY_TIMEOUT_S
    try:
        r = asyncio.run(ss.write(w, "pathways", 20, {"pitch_0_angle": 41}, robot.read))
    finally:
        mw.REPLY_TIMEOUT_S = keep
    assert r["ok"] and r["after"]["pitch_0_angle"] == 41


def test_an_unchanged_save_sends_nothing(tmp_path):
    robot = SnowRobot()

    async def backup(what):
        raise AssertionError("no backup for a save that changes nothing")
    _, r = save(robot, tmp_path, "areas", 7, {"gap": 0.45}, backup=backup)
    assert r["ok"] and r["unchanged"] and robot.sent == []


# -- refused before anything is sent ----------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,fid", [("areas", 7), ("pathways", 20), ("sidewalks", 30)])
def test_a_record_the_robot_never_saved_id_0_is_refused(tmp_path, kind, fid):
    robot = SnowRobot(defaults={(kind, fid)})
    with pytest.raises(mw.WriteRefused, match="id 0"):
        key = "plan_speed" if kind == "pathways" else "first_clean_params.plan_speed"
        save(robot, tmp_path, kind, fid, {key: 0.6})
    assert robot.sent == []


def test_the_gate_is_checked_inside_the_lock(tmp_path):
    robot = SnowRobot()
    _, w = writer(robot, tmp_path)
    held = []

    def gate():
        held.append(w.lock.locked())
        return None
    r = asyncio.run(ss.write(w, "areas", 7, {"gap": 0.3}, robot.read, check=gate))
    assert r["ok"] and held == [True]
    with pytest.raises(mw.WriteRefused, match="a plan is running"):
        asyncio.run(ss.write(w, "areas", 7, {"gap": 0.6}, robot.read, check=lambda: "a plan is running"))
    assert len(robot.saves()) == 1


@pytest.mark.parametrize("kind,fid,word", [("areas", 8, "not for the snow blower"), ("sidewalks", 31, "snow blower"),
                                          ("pathways", 99, "not on the robot's map")])
def test_a_feature_that_is_not_the_snow_blowers_on_a_fresh_map_is_refused(tmp_path, kind, fid, word):
    robot = SnowRobot()
    with pytest.raises(mw.WriteRefused, match=word):
        save(robot, tmp_path, kind, fid, {"gap": 0.3})
    assert robot.sent == []


# -- the robot backup ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,fid,changes", [("areas", 7, {"gap": 0.3}), ("pathways", 20, {"plan_speed": 0.6}),
                                              ("sidewalks", 30, {"clean_times": 2})])
def test_the_backup_comes_before_the_send(tmp_path, kind, fid, changes):
    robot = SnowRobot()
    seen = []

    async def backup(what):
        seen.append((what, len(robot.saves())))
        return {"backup": None, "note": "no robot backup: test"}
    _, r = save(robot, tmp_path, kind, fid, changes, backup=backup)
    assert r["ok"] and seen == [(f"{ss.NOUN[kind]} {fid}", 0)] and len(robot.saves()) == 1
    assert r["robot_backup"]["note"] == "no robot backup: test"


@pytest.mark.parametrize("robot", [SnowRobot(), SnowRobot(ignore={"gap"}), SnowRobot(fail={"save_area_params"}),
                                   SnowRobot(read_fails_after_save=True)])
def test_robot_backup_is_on_every_result_after_the_backup(tmp_path, robot):
    async def backup(what):
        return {"backup": {"id": 5}, "note": "made"}
    _, r = save(robot, tmp_path, "areas", 7, {"gap": 0.3}, backup=backup)
    assert r["robot_backup"] == {"backup": {"id": 5}, "note": "made"}


# -- the routes --------------------------------------------------------------------------------------------------------
def test_the_saves_are_writes_and_documented():
    assert set(ss.SAVES.values()) <= mw.WRITE_COMMANDS
    assert not set(ss.SAVES.values()) & mw.BOOKKEEPING           # a save needs the robot docked and idle


def test_no_token_or_assistant_may_save():
    for kind in ss.SAVES:
        path = f"/api/snow-settings/{kind}/7"
        assert not auth.token_may("PUT", path)
        assert not mcp_server.allowed("PUT", path)


class RouteRec:
    def __init__(self, robot, sn=None, **gate):
        self.map_raw, self.robot, self.sn = MAP, robot, sn
        self.settings = {"map_write_enabled": gate.get("enabled", True)}
        self.store = SimpleNamespace(setting=lambda k, d=None: self.settings.get(k, d))
        self.snapshot_at, self.run_id = time.time() - 2, None
        self.plan_active = lambda: gate.get("active", False)
        self.t = {"charging": gate.get("charging", 2)}

    async def request_snow_params(self, cmd, fid):
        return await self.robot.read(cmd, fid)

    async def read_area_records(self):
        return await self.robot.read_areas()


def request(robot, tmp_path, sn=None, **gate):
    r = RouteRec(robot, sn, **gate)
    store, w = writer(robot, tmp_path)
    cloud = SimpleNamespace(state="connected")
    ops = SimpleNamespace(cloud=cloud, map_writer=w, controller=SimpleNamespace(start_settling=lambda: None))
    from app.link import RobotLink
    ops.link = RobotLink(r, cloud, r.store)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=r, ops=ops)))


def put(req, kind, fid, body):
    return asyncio.run(main.put_snow_settings(req, kind, fid, body))


def test_the_route_saves_with_the_gate_open(tmp_path):
    robot = SnowRobot()
    r = put(request(robot, tmp_path), "areas", 7, {"changes": {"gap": 0.3}})
    assert r["ok"] and robot.saves()[0][0] == "save_area_params"


@pytest.mark.parametrize("gate,word", [({"enabled": False}, "switched off"), ({"active": True}, "plan is running"),
                                       ({"charging": 0}, "charger")])
def test_the_route_is_gated_like_the_mow_settings_saves(tmp_path, gate, word):
    robot = SnowRobot()
    with pytest.raises(HTTPException) as e:
        put(request(robot, tmp_path, **gate), "areas", 7, {"changes": {"gap": 0.3}})
    assert e.value.status_code == 409 and word in e.value.detail and robot.sent == []


@pytest.mark.parametrize("kind,fid,body,code", [
    ("deadends", 1, {"changes": {"gap": 0.3}}, 404), ("areas", 99, {"changes": {"gap": 0.3}}, 404),
    ("areas", 8, {"changes": {"gap": 0.3}}, 400), ("sidewalks", 31, {"changes": {"gap": 0.3}}, 400),
    ("areas", 7, {"changes": {}}, 400), ("areas", 7, {"gap": 0.3}, 400),
    ("areas", 7, {"changes": {"gap": 0.5}}, 400),
])
def test_the_route_refuses_bad_requests_before_anything_is_sent(tmp_path, kind, fid, body, code):
    robot = SnowRobot()
    with pytest.raises(HTTPException) as e:
        put(request(robot, tmp_path), kind, fid, body)
    assert e.value.status_code == code and robot.sent == []


def test_an_id_0_record_is_a_409_with_what_to_do(tmp_path):
    robot = SnowRobot(defaults={("areas", 7)})
    with pytest.raises(HTTPException) as e:
        put(request(robot, tmp_path), "areas", 7, {"changes": {"gap": 0.3}})
    assert e.value.status_code == 409 and "Yarbo app" in e.value.detail and robot.sent == []


# -- what the Snow tab is told -----------------------------------------------------------------------------------------
def test_the_view_marks_the_rows_the_tab_may_change():
    rows = {r["key"]: r for r in ss.view("areas", 7, "Drive", {**AREA, "clean_times": 2})["fields"]}
    editable = {k for k, r in rows.items() if r.get("editable")}
    per_pass = ("roller_speed", "pitch_0_angle", "pitch_45_angle", "land_push_pod_place", "plan_speed",
                "heavy_snow_mode")
    assert editable == {f"{p}.{k}" for p in ss.PASSES for k in per_pass} | {"gap", "clean_times",
                                                                            "route_offset_enable"}
    assert [o[0] for o in rows["double_clean_params.roller_speed"]["options"]] == [1300, 1600, 1800, 1900]
    assert rows["first_clean_params.pitch_0_angle"]["note"].startswith("40 ·")
    path = {r["key"] for r in ss.view("pathways", 20, "Path", PATHWAY)["fields"] if r.get("editable")}
    assert path == {"roller_speed", "pitch_0_angle", "pitch_45_angle", "land_push_pod_place", "plan_speed"}
    walk = {r["key"] for r in ss.view("sidewalks", 30, "Walk", SIDEWALK)["fields"] if r.get("editable")}
    assert "gap" not in walk and "first_clean_params.heavy_snow_mode" not in walk and "clean_times" in walk


def test_the_view_says_why_a_save_is_off():
    assert "id 0" in ss.view("areas", 7, "Drive", {**AREA, "id": 0})["blocked"]
    assert ss.view("areas", 7, "Drive", AREA)["blocked"] is None
    off = "map writing is switched off"
    assert ss.view("areas", 7, "Drive", AREA, blocked=off)["blocked"] == off


# -- the robot's body (app/robotbody.py, from the serial) -------------------------------------------------------------
ESSENTIAL, UNIVERSAL = robotbody.ESSENTIAL_CORE, robotbody.UNIVERSAL_BODY
ESSENTIAL_SN = "YB000002DEMO01"                 # synthetic: the fifth to eighth characters are the model code
SPEED_KEY = "first_clean_params.roller_speed"


def speeds(kind, key, rec, body):
    return [o[0] for o in ss.edit_spec(kind, key, rec, body)["options"]]


def test_a_first_pass_offers_its_bodys_auger_table_when_the_body_is_known():
    key = "first_clean_params.roller_speed"
    assert speeds("areas", key, AREA, ESSENTIAL) == [1600, 1700, 1800, 1900]
    assert speeds("areas", key, AREA, UNIVERSAL) == [1250, 1400, 1600, 1800]
    assert speeds("areas", key, AREA, None) == [1250, 1400, 1600, 1700, 1800, 1900]
    spec = ss.edit_spec("areas", key, AREA, ESSENTIAL)
    assert spec["options"][0] == [1600, "1600 · Quiet"] and "EssentialCore, from its serial number" in spec["help"]
    assert "can't tell this robot's body" in ss.edit_spec("areas", key, AREA, None)["help"]
    assert "can't tell" not in spec["help"]


def test_a_second_pass_and_a_pathway_keep_their_tables_whatever_the_body():
    twice = {**AREA, "clean_times": 2}
    for body in (ESSENTIAL, UNIVERSAL, None):
        assert speeds("areas", "double_clean_params.roller_speed", twice, body) == [1300, 1600, 1800, 1900]
        assert speeds("pathways", "roller_speed", PATHWAY, body) == [1250, 1400, 1600, 1700, 1800, 1900]
    assert "pathway page uses is not known" in ss.edit_spec("pathways", "roller_speed", PATHWAY, ESSENTIAL)["help"]


def test_the_bodys_table_is_what_a_save_accepts():
    key = "first_clean_params.roller_speed"
    with pytest.raises(ValueError, match="Auger speed mode"):
        ss.save_payload("areas", AREA, {key: 1250}, 7, ESSENTIAL)
    assert ss.save_payload("areas", AREA, {key: 1700}, 7, ESSENTIAL)["first_clean_params"]["roller_speed"] == 1700
    with pytest.raises(ValueError, match="Auger speed mode"):
        ss.save_payload("areas", AREA, {key: 1700}, 7, UNIVERSAL)
    assert ss.save_payload("areas", AREA, {key: 1250}, 7)["first_clean_params"]["roller_speed"] == 1250


def test_the_deflector_keeps_to_42_on_every_body_and_says_why():
    for body in (ESSENTIAL, UNIVERSAL, None):
        spec = ss.edit_spec("areas", "first_clean_params.pitch_0_angle", AREA, body)
        assert spec["max"] == 42 and "allows 55" in spec["help"] and "only inferred" in spec["help"]
        assert ss.edit_spec("pathways", "pitch_0_angle", {**PATHWAY, "pitch_0_angle": 50}, body) is None
    assert "50 − 40 = 10°" in ss.edit_spec("areas", "first_clean_params.pitch_0_angle", AREA, ESSENTIAL)["help"]
    with pytest.raises(ValueError, match="0 to 42"):
        ss.save_payload("areas", AREA, {"first_clean_params.pitch_0_angle": 43}, 7, ESSENTIAL)


def test_write_checks_the_change_against_the_body(tmp_path):
    robot = SnowRobot()
    with pytest.raises(ValueError, match="Auger speed mode"):
        save(robot, tmp_path, "areas", 7, {"first_clean_params.roller_speed": 1250}, body=ESSENTIAL)
    assert robot.sent == []


def test_the_route_saves_for_the_body_from_the_serial_and_never_returns_it(tmp_path):
    robot = SnowRobot()
    with pytest.raises(HTTPException) as e:
        put(request(robot, tmp_path, sn=ESSENTIAL_SN), "areas", 7, {"changes": {SPEED_KEY: 1250}})
    assert e.value.status_code == 400 and robot.saves() == []
    r = put(request(robot, tmp_path, sn=ESSENTIAL_SN), "areas", 7, {"changes": {SPEED_KEY: 1700}})
    assert r["ok"] and ESSENTIAL_SN not in str(r)
    assert put(request(SnowRobot(), tmp_path / "x"), "areas", 7,
               {"changes": {SPEED_KEY: 1250}})["ok"]      # no serial: either table


def test_the_view_carries_the_body_and_its_specs():
    v = ss.view("areas", 7, "Drive", AREA, ESSENTIAL)
    assert v["body"] == ESSENTIAL and v["blocked"] is None
    row = next(r for r in v["fields"] if r["key"] == "first_clean_params.roller_speed")
    assert [o[0] for o in row["options"]] == [1600, 1700, 1800, 1900] and row["note"] == "1600 · Quiet"


# -- one write sequence (app/writeseq.py): the put-back is judged by its read-back --------------------------------------
class PutBackSnowRobot(SnowRobot):
    """Ignores `ignore` on its first save only; the put-back is applied with `then` laid over the first pass, and its
    reply says state `back_state`."""
    def __init__(self, back_state=0, then=None, **kw):
        super().__init__(**kw)
        self.back_state, self.then, self.n = back_state, then or {}, 0

    def _apply(self, cmd, payload):
        if cmd not in ss.SAVES.values():
            return super()._apply(cmd, payload)
        self.n += 1
        if self.n == 1:
            return super()._apply(cmd, payload)
        self.ignore = set()
        super()._apply(cmd, payload)
        key = (KIND[cmd], payload["id"])
        self.records[key]["first_clean_params"].update(self.then)
        return {"state": self.back_state, "msg": "" if self.back_state == 0 else "busy", "data": ""}


def test_a_snow_put_back_whose_reply_failed_counts_as_done_when_it_reads_back(tmp_path):
    robot = PutBackSnowRobot(back_state=-1, ignore={"first_clean_params.roller_speed"})
    store, r = save(robot, tmp_path, "areas", 7, {"first_clean_params.roller_speed": 1700,
                                                   "first_clean_params.land_push_pod_place": 40})
    assert len(robot.saves()) == 2
    assert not r["ok"] and r["rollback_ok"] is True, r                # the read-back alone decides
    assert any("previous settings restored" in (e["detail"] or "") for e in store.events(5))


def test_after_a_snow_put_back_that_did_not_take_the_result_is_its_read_back(tmp_path):
    robot = PutBackSnowRobot(then={"pitch_0_angle": 35}, ignore={"first_clean_params.roller_speed"})
    _, r = save(robot, tmp_path, "areas", 7, {"first_clean_params.roller_speed": 1700,
                                               "first_clean_params.land_push_pod_place": 40})
    assert r["rollback_ok"] is False, r
    assert r["after"]["first_clean_params"]["pitch_0_angle"] == 35                       # the put-back's read-back
    assert r["after"]["first_clean_params"]["land_push_pod_place"] == 30
    assert r["rejected"]["first_clean_params"]["land_push_pod_place"] == 40              # the read that showed it
