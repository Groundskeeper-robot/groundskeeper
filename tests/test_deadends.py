"""Dead ends (captured 2026-10-11): added, replaced and deleted like pathways with save_deadend /
del_deadend, their own settings carried over to a replacement and edited with save_deadend_params, every write read
back. The fake robot answers as the real one did: the saved dead end in the reply, its start linked to the area it
starts in, read_deadend_params id 0 (defaults) until the settings are saved."""
import asyncio
import copy

import pytest

from app import mapstudio as ms, mapwrite as mw
from app.store import Store
from app.commands import READ_ONLY_COMMANDS
from tests.test_mapstudio import REF, lonlat, sample_map

DEFAULTS = {"blade_height": 0, "blade_speed": 80, "en_blade": True, "en_trimmer": False, "id": 0,
            "land_push_pod_place": 50, "plan_speed": 0.5, "sensor_switch": 0}


class DeadEndRobot:
    def __init__(self, raw, fail=(), keep=None):
        self.map = copy.deepcopy(raw)
        self.next_id = 801
        self.sent, self.params, self.pending = [], {}, {}
        self.fail = set(fail)
        self.keep = keep or {}                        # field -> value the robot keeps whatever it is sent

    def expect(self, cmd):
        fut = asyncio.get_running_loop().create_future()
        self.pending.setdefault(cmd, []).append(fut)
        return fut

    def publish(self, cmd, payload):
        self.sent.append((cmd, copy.deepcopy(payload)))
        reply = self._apply(cmd, payload)
        for fut in self.pending.pop(cmd, []):
            fut.set_result(reply)

    def _apply(self, cmd, payload):
        if cmd in self.fail:
            self.fail.discard(cmd)
            return {"state": -1, "msg": "refused"}
        if cmd == "save_deadend":
            f = {**copy.deepcopy(payload), "id": self.next_id, "start_id": 1, "end_id": -1, "head_type": 0}
            self.next_id += 1
            self.map.setdefault("deadends", []).append(f)
            return {"state": 0, "msg": "", "data": f}
        if cmd == "del_deadend":
            self.map["deadends"] = [f for f in self.map["deadends"] if f["id"] != payload["id"]]
            self.params.pop(payload["id"], None)
            return {"state": 0, "msg": ""}
        if cmd == "save_deadend_params":
            got = {k: payload[k] for k in mw.DEADEND_READ_KEYS}
            self.params[payload["id"]] = {**got, **self.keep, "id": payload["id"]}
            return {"state": 0, "msg": "Deadend settings saved successfully.", "data": ""}
        return {"state": 0, "msg": "", "data": ""}

    async def read_map(self):
        return copy.deepcopy(self.map)

    async def read_params(self, pid):
        return None

    async def read_deadend(self, did):
        return copy.deepcopy(self.params.get(did, DEFAULTS))


def writer(robot, tmp_path):
    store = Store(str(tmp_path))
    return store, mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: "me@x",
                               read_deadend=robot.read_deadend)


def with_deadend():
    base = sample_map()
    base["deadends"] = [{"id": 70, "name": "spur", "ref": base["areas"][0]["ref"], "start_id": 1, "end_id": -1,
                         "connectids": [], "trimming_edges": [],
                         "range": [{"x": 10.0, "y": 10.0, "phi": 0.0}, {"x": 10.0, "y": 25.0, "phi": 1.57}]}]
    return base


def test_the_read_is_on_the_read_only_list_and_the_writes_are_map_writes():
    assert "read_deadend_params" in READ_ONLY_COMMANDS
    assert {"save_deadend", "del_deadend", "save_deadend_params"} <= mw.WRITE_COMMANDS
    assert not ({"save_deadend", "del_deadend", "save_deadend_params"} & READ_ONLY_COMMANDS)


def test_a_new_dead_end_is_sent_like_the_app_and_keeps_the_robots_defaults(tmp_path):
    base = sample_map()
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "deadends", "name": "to the shed",
                                    "coords": [lonlat(10, 10), lonlat(10, 18), lonlat(10, 26)]}, REF)
    robot = DeadEndRobot(base)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    cmds = [c for c, _ in robot.sent]
    assert cmds == ["save_deadend", "upload_cloud_map_backup"]           # no settings sent: the robot's defaults stay
    payload = robot.sent[0][1]
    assert sorted(payload) == ["connectids", "name", "range", "ref", "trimming_edges"]   # exactly the app's keys
    assert payload["name"] == "to the shed" and len(payload["range"]) == 3


def test_a_dead_end_must_start_inside_an_area():
    base = sample_map()
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "deadends", "coords": [lonlat(10, 30), lonlat(10, 40)]}, REF)
    issues = ms.validate_draft(base, draft, REF)
    assert any(i["code"] == "deadend_start" and i["level"] == "error" for i in issues)
    ok, _ = ms.apply_edit(base, {"op": "add", "kind": "deadends", "coords": [lonlat(10, 10), lonlat(10, 30)]}, REF)
    assert not any(i["code"] == "deadend_start" for i in ms.validate_draft(base, ok, REF))


def test_a_reshaped_dead_end_is_replaced_and_keeps_its_settings(tmp_path):
    base = with_deadend()
    robot = DeadEndRobot(base)
    robot.params[70] = {**DEFAULTS, "id": 70, "plan_speed": 0.7, "blade_height": 3}
    draft, _ = ms.apply_edit(base, {"op": "shape", "kind": "deadends", "id": 70,
                                    "coords": [lonlat(10, 10), lonlat(12, 26)]}, REF)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    assert [c for c, _ in robot.sent] == ["save_deadend", "save_deadend_params", "del_deadend", "upload_cloud_map_backup"]
    new = robot.sent[1][1]
    assert new["id"] == 801 and new["plan_speed"] == 0.7 and new["blade_height"] == 3
    assert list(new) == ["blade_speed", "blade_height", "turn_type", "land_push_pod_place", "route_angle", "route_dis",
                         "en_blade", "plan_speed", "sensor_switch", "en_trimmer", "id"]       # the app's order


def test_a_dead_end_on_defaults_is_replaced_without_sending_settings(tmp_path):
    base = with_deadend()
    robot = DeadEndRobot(base)
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "deadends", "id": 70, "name": "spur 2"}, REF)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"], r
    assert "save_deadend_params" not in [c for c, _ in robot.sent]


def test_a_failed_delete_puts_the_new_one_back_out(tmp_path):
    base = with_deadend()
    robot = DeadEndRobot(base, fail={"del_deadend"})
    draft, _ = ms.apply_edit(base, {"op": "shape", "kind": "deadends", "id": 70,
                                    "coords": [lonlat(10, 10), lonlat(12, 26)]}, REF)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and r["rollback_ok"], r
    assert [f["id"] for f in robot.map["deadends"]] == [70]


def test_settings_are_edited_read_back_and_refused_out_of_range(tmp_path):
    robot = DeadEndRobot(with_deadend())
    _, w = writer(robot, tmp_path)
    r = asyncio.run(mw.write_deadend_params(w, 70, {"plan_speed": 0.6, "en_blade": False}))
    assert r["ok"], r
    assert robot.params[70]["plan_speed"] == 0.6 and robot.params[70]["en_blade"] is False
    for bad in ({"plan_speed": 0.9}, {"blade_height": 3}, {"en_trimmer": "yes"}, {"made_up": 1}):
        with pytest.raises(ValueError):
            asyncio.run(mw.write_deadend_params(w, 70, bad))


def test_a_setting_the_robot_does_not_keep_is_put_back(tmp_path):
    robot = DeadEndRobot(with_deadend(), keep={"en_trimmer": False})
    _, w = writer(robot, tmp_path)
    r = asyncio.run(mw.write_deadend_params(w, 70, {"en_trimmer": True}))
    assert not r["ok"] and "en_trimmer" in r["error"] and r["rollback_ok"]


# -- from the review ------------------------------------------------------------------------------------------------
def test_settings_for_a_dead_end_no_longer_on_the_map_are_refused(tmp_path):
    robot = DeadEndRobot(sample_map())                    # no dead end 70 on the robot (its id may now be an area's)
    _, w = writer(robot, tmp_path)
    with pytest.raises(mw.WriteRefused, match="not on the robot's map"):
        asyncio.run(mw.write_deadend_params(w, 70, {"plan_speed": 0.6}))
    assert not robot.sent


def test_a_read_back_that_answers_id_0_is_not_a_save(tmp_path):
    robot = DeadEndRobot(with_deadend())

    def ignore(cmd, payload, _orig=robot._apply):
        if cmd == "save_deadend_params":
            return {"state": 0, "msg": "", "data": ""}      # says yes, keeps nothing: reads stay id 0
        return _orig(cmd, payload)
    robot._apply = ignore
    _, w = writer(robot, tmp_path)
    r = asyncio.run(mw.write_deadend_params(w, 70, {"plan_speed": 0.5}))   # equal to the default value
    assert r.get("unchanged") or not r["ok"]
    r = asyncio.run(mw.write_deadend_params(w, 70, {"en_trimmer": True}))
    assert not r["ok"] and "id" in r["error"]


def test_on_off_as_numbers_reads_as_booleans(tmp_path):
    robot = DeadEndRobot(with_deadend())
    robot.params[70] = {**DEFAULTS, "id": 70, "en_blade": 1, "en_trimmer": 0}
    _, w = writer(robot, tmp_path)
    got, err = asyncio.run(mw._read_deadend(w, 70))
    assert err is None and got["en_blade"] is True and got["en_trimmer"] is False


def test_a_configured_read_missing_a_field_refuses_the_replacement(tmp_path):
    base = with_deadend()
    robot = DeadEndRobot(base)
    robot.params[70] = {"id": 70, "plan_speed": 0.7}      # configured, but incomplete
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "deadends", "id": 70, "name": "spur 2"}, REF)
    _, w = writer(robot, tmp_path)
    with pytest.raises(mw.WriteRefused, match="lack"):
        asyncio.run(w.write(base, draft, REF))
    assert not robot.sent


def test_a_dead_end_the_robot_does_not_link_to_its_area_is_undone(tmp_path):
    base = sample_map()
    robot = DeadEndRobot(base)
    orig = robot._apply

    def unlinked(cmd, payload):
        r = orig(cmd, payload)
        if cmd == "save_deadend":
            r["data"]["start_id"] = -1
            robot.map["deadends"][-1]["start_id"] = -1
        return r
    robot._apply = unlinked
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "deadends", "coords": [lonlat(10, 10), lonlat(10, 26)]}, REF)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and any("linked its start" in p for p in r.get("problems", [])) and r["rollback_ok"]
    assert robot.map["deadends"] == []


def test_the_recorder_drops_a_late_id_0_answer_after_a_timeout():
    from app import recorder as recmod

    class Rec:
        _pathway_lock = asyncio.Lock()
        _deadend_timeouts = []
        answers = []

        async def request(self, cmd, timeout=10, payload=None):
            a = self.answers.pop(0)
            if a == "timeout":
                raise asyncio.TimeoutError
            return {"state": 0, "data": a}

    r = Rec()
    r.answers = ["timeout"]
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(recmod.Recorder.read_deadend_params(r, 70))
    r.answers = [{**DEFAULTS}, {**DEFAULTS, "id": 70, "plan_speed": 0.7}]   # the late id-0, then the real answer
    got = asyncio.run(recmod.Recorder.read_deadend_params(r, 70))
    assert got["id"] == 70 and got["plan_speed"] == 0.7
    r.answers = [{**DEFAULTS}]                             # nothing outstanding any more: id 0 means defaults
    assert asyncio.run(recmod.Recorder.read_deadend_params(r, 71))["id"] == 0


# -- one write sequence (app/writeseq.py) ------------------------------------------------------------------------------
class PutBackDeadEndRobot(DeadEndRobot):
    """Keeps `keep` on its first settings save only; the put-back is applied with `then` laid over it, and its reply
    says state `back_state`."""
    def __init__(self, raw, keep=None, back_state=0, then=None):
        super().__init__(raw, keep=keep)
        self.back_state, self.then, self.n = back_state, then or {}, 0
        self.params[70] = {**DEFAULTS, "id": 70}

    def _apply(self, cmd, payload):
        if cmd != "save_deadend_params":
            return super()._apply(cmd, payload)
        self.n += 1
        if self.n > 1:
            self.keep = dict(self.then)
        reply = super()._apply(cmd, payload)
        return reply if self.n == 1 else {"state": self.back_state, "msg": "busy" if self.back_state else ""}


def _deadend_write(robot, tmp_path, changes):
    store, w = writer(robot, tmp_path)
    return store, asyncio.run(mw.write_deadend_params(w, 70, changes))


def _versions_at_send(w, store, cmd, kind):
    """What the version history held for `kind` as each `cmd` went out (the writer's publish, wrapped)."""
    seen, publish = [], w.publish

    def spy(c, payload, *a, **kw):
        if c == cmd:
            seen.append(store.latest_version(kind))
        return publish(c, payload, *a, **kw)
    w.publish = spy
    return seen


def test_a_dead_ends_settings_are_kept_as_a_version_before_the_send(tmp_path):
    robot = PutBackDeadEndRobot(with_deadend(), keep={"plan_speed": 0.5})
    robot.fail.add("save_deadend_params")                      # the save is refused: nothing changes on the robot
    store, w = writer(robot, tmp_path)
    seen = _versions_at_send(w, store, "save_deadend_params", "deadend_params:70")
    r = asyncio.run(mw.write_deadend_params(w, 70, {"plan_speed": 0.3}))
    assert not r["ok"] and seen == [{**DEFAULTS, "id": 70}]   # already kept when the save went out


def test_a_dead_end_put_back_whose_reply_failed_counts_as_done_when_it_reads_back(tmp_path):
    robot = PutBackDeadEndRobot(with_deadend(), keep={"en_trimmer": False}, back_state=-1)
    store, r = _deadend_write(robot, tmp_path, {"plan_speed": 0.3, "en_trimmer": True})
    assert [c for c, _ in robot.sent].count("save_deadend_params") == 2
    assert not r["ok"] and r["rollback_ok"] is True, r                # the read-back alone decides


def test_after_a_dead_end_put_back_that_did_not_take_the_result_is_its_read_back(tmp_path):
    robot = PutBackDeadEndRobot(with_deadend(), keep={"en_trimmer": False}, then={"plan_speed": 0.6})
    _, r = _deadend_write(robot, tmp_path, {"plan_speed": 0.3, "en_trimmer": True})
    assert r["rollback_ok"] is False, r
    assert r["after"]["plan_speed"] == 0.6 and r["rejected"]["plan_speed"] == 0.3


class RoutedDeadEndRobot(PutBackDeadEndRobot):
    """Publishes by route: the put-back fails on the write's route and goes through when sent without one. `stale`:
    the first read after the first save still answers the old settings (a late reply)."""
    def __init__(self, raw, stale=False, **kw):
        super().__init__(raw, **kw)
        self.stale, self.old = stale, None

    def publish(self, cmd, payload, route=None):
        if cmd == "save_deadend_params" and self.n >= 1 and route is not None:
            raise ConnectionError("the write's route is gone")
        if cmd == "save_deadend_params" and self.n == 0:
            self.old = copy.deepcopy(self.params[70])
        super().publish(cmd, payload)
        return "cloud"

    async def read_deadend(self, did):
        if self.stale and self.old is not None:
            self.stale = False
            return copy.deepcopy(self.old)
        return await super().read_deadend(did)


def test_dead_end_settings_the_robot_did_not_take_are_reported_not_applied_and_nothing_goes_back(tmp_path):
    robot = PutBackDeadEndRobot(with_deadend())
    robot.fail.add("save_deadend_params")                      # refused: the robot keeps its settings
    _, r = _deadend_write(robot, tmp_path, {"plan_speed": 0.3})
    assert [c for c, _ in robot.sent].count("save_deadend_params") == 1
    assert not r["ok"] and "did not apply" in r["error"] and "rollback_ok" not in r, r


def test_a_dead_end_read_back_still_showing_the_old_settings_is_read_once_more(tmp_path):
    robot = RoutedDeadEndRobot(with_deadend(), stale=True)
    _, r = _deadend_write(robot, tmp_path, {"plan_speed": 0.3})
    assert r["ok"] and r["after"]["plan_speed"] == 0.3, r
    assert [c for c, _ in robot.sent].count("save_deadend_params") == 1


def test_a_dead_end_put_back_takes_another_route_when_the_writes_is_gone(tmp_path):
    robot = RoutedDeadEndRobot(with_deadend(), keep={"en_trimmer": False})
    _, r = _deadend_write(robot, tmp_path, {"plan_speed": 0.3, "en_trimmer": True})
    assert r["rollback_ok"] is True and r["after"]["plan_speed"] == 0.5, r


def test_a_dead_end_save_refused_after_the_backup_says_so_with_the_backup(tmp_path):
    robot = PutBackDeadEndRobot(with_deadend())
    store, w = writer(robot, tmp_path)
    asks = iter([None, "the robot must be on its charger"])     # the backup's ask passes; the send's does not

    async def backup(what):
        return {"backup": {"id": 3, "name": "before the save"}, "note": None}
    w.before_write, w.start_block = backup, lambda cmd: next(asks)
    r = asyncio.run(mw.write_deadend_params(w, 70, {"plan_speed": 0.3}))
    assert not r["ok"] and "charger" in r["error"] and r["robot_backup"]["backup"]["id"] == 3, r
    assert not any(c == "save_deadend_params" for c, _ in robot.sent)


def test_a_dead_end_put_back_that_reads_back_as_the_defaults_is_not_restored(tmp_path):
    class DefaultsAfterPutBack(PutBackDeadEndRobot):
        async def read_deadend(self, did):
            got = await super().read_deadend(did)
            return {**got, "id": 0} if self.n > 1 else got           # the values as before, but id 0: not its own
    robot = DefaultsAfterPutBack(with_deadend(), keep={"en_trimmer": False})
    _, r = _deadend_write(robot, tmp_path, {"plan_speed": 0.3, "en_trimmer": True})
    assert r["rollback_ok"] is False, r
