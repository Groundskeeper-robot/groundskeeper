"""One robot backup of the map before each panel map write (#230): a rolling slot of the panel's own."""
import asyncio
import copy

import pytest

from app import backups as bk, mapwrite as mw
from app.backups import Backups
from app.store import Store
from tests.test_mapstudio import REF, sample_map
from tests.test_mapwrite import FakeRobot, a_draft


class SlotRobot:
    """The robot's backup list: ten manual slots, a backup takes the next id, rename and delete do what they say."""

    def __init__(self, owner=3, fail=(), silent=(), app_saves=False):
        self.backups = [{"id": 100 + i, "name": f"Manually Saved {i}", "timestamp": 1000 + i, "is_auto_backup": False}
                        for i in range(owner)]
        self.backups.append({"id": 50, "name": "Auto", "timestamp": 900, "is_auto_backup": True})
        self.next_id, self.clock = 200, 2000
        self.fail, self.silent, self.app_saves = set(fail), set(silent), app_saves
        self.sent, self.pending = [], {}

    def expect(self, cmd):
        fut = asyncio.get_running_loop().create_future()
        self.pending.setdefault(cmd, []).append(fut)
        return fut

    def publish(self, cmd, payload):
        self.sent.append((cmd, copy.deepcopy(payload)))
        reply = self._apply(cmd, payload)
        if cmd in self.silent:
            return                                       # applied, reply lost
        for fut in self.pending.pop(cmd, []):
            fut.set_result(reply)

    def _save(self, name="Manually Saved"):
        self.clock += 1
        self.backups.insert(0, {"id": self.next_id, "name": name, "timestamp": self.clock, "is_auto_backup": False})
        self.next_id += 1

    def _apply(self, cmd, payload):
        if cmd in self.fail:
            return {"state": -1, "msg": "refused", "data": ""}
        if cmd == bk.LIST:
            return {"state": 0, "msg": "", "data": copy.deepcopy(self.backups)}
        if cmd == mw.BACKUP_CMD:
            if sum(not b["is_auto_backup"] for b in self.backups) >= mw.MANUAL_BACKUPS:
                return {"state": -1, "msg": "backup limit reached", "data": ""}
            if self.app_saves:
                self._save("Saved in the app")
            self._save()
            return {"state": 0, "msg": "", "data": copy.deepcopy(self.backups)}
        if cmd == bk.RENAME:
            next(b for b in self.backups if b["id"] == payload["id"])["name"] = payload["name"]
            return {"state": 0, "msg": ""}
        if cmd == bk.DELETE:
            self.backups = [b for b in self.backups if b["id"] not in payload["ids"]]
            return {"state": 0, "msg": ""}
        return {"state": -1, "msg": f"unexpected {cmd}"}

    async def read_map(self):
        return sample_map()

    async def read_params(self, pid):
        return None

    def names(self):
        return [b["name"] for b in self.backups if not b["is_auto_backup"]]


def panel(robot, tmp_path):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: None)
    b = Backups(store, w, None, robot.read_map, None)
    w.before_write = b.before_write
    return store, w, b


def events(store, kind):
    return [e["detail"] for e in store.events(limit=50) if e["kind"] == kind]


def manual_ids(robot):
    return [b["id"] for b in robot.backups if not b["is_auto_backup"]]


def test_a_backup_is_made_and_named_for_the_write(tmp_path):
    robot = SlotRobot(owner=3)
    store, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("area 3"))
    assert r["backup"] == {"id": 200, "name": "Groundskeeper before area 3"}
    assert r["note"] == "robot backup “Groundskeeper before area 3” (id 200)"
    assert robot.names()[0] == "Groundskeeper before area 3" and manual_ids(robot) == [200, 100, 101, 102]
    assert store.setting(bk.OWN_KEY) == [{"id": 200, "timestamp": 2001}]
    assert events(store, "backup_before_write") == ["area 3: robot backup “Groundskeeper before area 3” (id 200)"]


def test_the_panel_keeps_one_rolling_slot(tmp_path):
    robot = SlotRobot(owner=3)
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("Map Studio send"))
    r = asyncio.run(b.before_write("pathway 7"))
    assert r["backup"]["id"] == 201
    assert manual_ids(robot) == [201, 100, 101, 102]                 # 200 replaced
    assert robot.sent[-1] == (bk.DELETE, {"ids": [200]})            # the old one goes after the new one is made


def test_with_no_free_slot_the_panels_last_backup_makes_room_first(tmp_path):
    robot = SlotRobot(owner=9)
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))                            # slot 10 is now the panel's
    r = asyncio.run(b.before_write("two"))
    assert r["backup"]["id"] == 201 and "deleted first to make room" in r["note"]
    cmds = [c for c, _ in robot.sent]
    assert cmds[-5:] == [bk.LIST, bk.DELETE, mw.BACKUP_CMD, bk.RENAME, bk.LIST]
    assert manual_ids(robot) == [201] + [100 + i for i in range(9)]  # the owner's nine exactly as they were


def test_ten_backups_of_the_owner_are_never_touched(tmp_path):
    robot = SlotRobot(owner=10)
    store, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("Map Studio send"))
    assert r == {"backup": None, "note": "no robot backup: all 10 manual backup slots hold backups that are not "
                                         "the panel's"}
    assert [c for c, _ in robot.sent] == [bk.LIST]                 # nothing made, nothing deleted
    assert events(store, "backup_before_write_skipped") == [f"Map Studio send: {r['note']}"]


def test_a_backup_the_owner_renamed_is_theirs(tmp_path):
    robot = SlotRobot(owner=3)
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))
    robot.backups[0]["name"] = "Before the new bed"               # renamed in the app to keep it
    asyncio.run(b.before_write("two"))
    assert "Before the new bed" in robot.names()
    assert not any(c == bk.DELETE for c, _ in robot.sent)


def test_a_renamed_one_with_nine_of_the_owners_fills_the_slots(tmp_path):
    robot = SlotRobot(owner=9)
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))
    robot.backups[0]["name"] = "Keep this"
    before = copy.deepcopy(robot.backups)
    r = asyncio.run(b.before_write("two"))
    assert r["backup"] is None and "not the panel's" in r["note"]
    assert robot.backups == before and not any(c == bk.DELETE for c, _ in robot.sent)


def test_a_backup_whose_name_could_not_be_set_is_never_the_panels(tmp_path):
    robot = SlotRobot(owner=3, fail={bk.RENAME})
    _, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("one"))
    assert r["backup"] == {"id": 200, "name": "Manually Saved"} and "counts as one of yours" in r["note"]
    robot.fail.clear()
    asyncio.run(b.before_write("two"))
    assert 200 in manual_ids(robot) and not any(c == bk.DELETE for c, _ in robot.sent)


def test_a_rename_that_lands_late_is_cleaned_up_next_time(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "REPLY_TIMEOUT_S", 0.05)
    robot = SlotRobot(owner=3, silent={bk.RENAME})                # renamed, but the reply is lost
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))
    robot.silent.clear()
    r = asyncio.run(b.before_write("two"))
    assert r["backup"]["id"] == 201 and manual_ids(robot) == [201, 100, 101, 102]


def test_a_backup_saved_in_the_app_at_the_same_moment_is_left_alone(tmp_path):
    robot = SlotRobot(owner=3, app_saves=True)
    store, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("one"))
    assert r["backup"] is None and "cannot tell which is its own" in r["note"]
    assert [c for c, _ in robot.sent] == [bk.LIST, mw.BACKUP_CMD]  # nothing renamed or deleted
    assert store.setting(bk.OWN_KEY) is None


def test_a_failed_delete_is_said(tmp_path):
    robot = SlotRobot(owner=3)
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))
    robot.fail.add(bk.DELETE)
    r = asyncio.run(b.before_write("two"))
    assert r["backup"]["id"] == 201 and "previous backup could not be deleted" in r["note"]


def test_no_room_and_a_refused_delete_makes_no_backup(tmp_path):
    robot = SlotRobot(owner=9)
    store, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))
    robot.fail.add(bk.DELETE)
    r = asyncio.run(b.before_write("two"))
    assert r["backup"] is None and "could not be deleted to make one" in r["note"]
    assert [c for c, _ in robot.sent][-2:] == [bk.LIST, bk.DELETE]
    assert store.setting(bk.OWN_KEY) == [{"id": 200, "timestamp": 2001}]


def test_making_room_then_failing_says_the_last_one_is_gone(tmp_path):
    robot = SlotRobot(owner=9)
    _, _, b = panel(robot, tmp_path)
    asyncio.run(b.before_write("one"))
    robot.fail.add(mw.BACKUP_CMD)
    r = asyncio.run(b.before_write("two"))
    assert r["backup"] is None and "did not make one" in r["note"] and "deleted first to make room" in r["note"]


def test_a_refused_backup_skips_and_says_why(tmp_path):
    robot = SlotRobot(owner=3, fail={mw.BACKUP_CMD})
    store, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("one"))
    assert r["backup"] is None and "did not make one" in r["note"]
    assert store.setting(bk.OWN_KEY) is None


def test_a_backup_that_times_out_skips(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "REPLY_TIMEOUT_S", 0.05)
    robot = SlotRobot(owner=3, silent={mw.BACKUP_CMD})
    _, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("one"))
    assert r["backup"] is None and "no reply" in r["note"]


def test_an_unreadable_list_skips(tmp_path):
    robot = SlotRobot(owner=3, fail={bk.LIST})
    _, _, b = panel(robot, tmp_path)
    r = asyncio.run(b.before_write("one"))
    assert r["backup"] is None and r["note"].startswith("no robot backup")
    assert [c for c, _ in robot.sent] == [bk.LIST]


def test_the_write_gate_is_asked_before_any_backup(tmp_path):
    robot = SlotRobot(owner=3)
    _, w, _ = panel(robot, tmp_path)
    w.start_block = lambda cmd: "a plan is running"
    with pytest.raises(mw.WriteRefused, match="plan is running"):
        asyncio.run(w.backup_first("one", mw.AREA_SAVE))
    assert robot.sent == []


def test_a_backup_that_raises_never_stops_the_write(tmp_path):
    robot = SlotRobot(owner=3)
    store, w, _ = panel(robot, tmp_path)

    async def boom(what):
        raise RuntimeError("listing broke")
    w.before_write = boom
    r = asyncio.run(w.backup_first("one", mw.AREA_SAVE))
    assert r == {"backup": None, "note": "no robot backup (listing broke)"}
    assert events(store, "backup_before_write_skipped") == ["one: no robot backup (listing broke)"]


def test_no_backup_hook_means_none(tmp_path):
    robot = SlotRobot(owner=3)
    _, w, _ = panel(robot, tmp_path)
    w.before_write = None
    assert asyncio.run(w.backup_first("one", mw.AREA_SAVE)) is None


def test_a_map_studio_send_backs_up_first_and_says_so(tmp_path):
    base, draft = a_draft()
    robot = FakeRobot(base)
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: None)
    seen = []

    async def before(what):
        seen.append((what, len(robot.sent)))
        return {"backup": {"id": 7, "name": "Groundskeeper before Map Studio send"}, "note": "made"}
    w.before_write = before
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and seen == [("Map Studio send", 0)]           # before anything was sent
    assert r["robot_backup"]["backup"]["id"] == 7


def test_an_area_settings_save_backs_up_first(tmp_path):
    from tests.test_area_settings import SettingsRobot, aset
    robot = SettingsRobot(sample_map())
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: None,
                     robot.read_areas)
    seen = []

    async def before(what):
        seen.append((what, len(robot.sent)))
        return {"backup": None, "note": "no robot backup: test"}
    w.before_write = before
    r = asyncio.run(aset.write(w, 1, {"edge_circles": 3}, robot.read, REF))
    assert r["ok"] and seen == [("area 1", 0)]
    assert r["robot_backup"]["note"] == "no robot backup: test"


def test_an_unchanged_save_makes_no_backup(tmp_path):
    from tests.test_area_settings import SettingsRobot, aset
    robot = SettingsRobot(sample_map())
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: None,
                     robot.read_areas)

    async def before(what):
        raise AssertionError("no backup for a save that changes nothing")
    w.before_write = before
    r = asyncio.run(aset.write(w, 1, {"edge_circles": 4}, robot.read, REF))
    assert r["ok"] and r.get("unchanged")


def test_the_write_gate_is_asked_again_at_the_real_send(tmp_path):
    robot = SlotRobot(owner=3)
    _, w, _ = panel(robot, tmp_path)
    asked = []

    def gate(cmd):
        asked.append(cmd)
        return "a start is settling" if cmd == mw.AREA_SAVE else None
    w.start_block = gate
    asyncio.run(w.backup_first("one", "x"))                       # passes, and the backup's sends are bookkeeping
    assert not w.cleared
    with pytest.raises(mw.WriteRefused, match="settling"):
        asyncio.run(w._send(mw.AREA_SAVE, {}))
    assert asked[0] == "x" and asked[-1] == mw.AREA_SAVE


def test_a_dead_end_save_backs_up_first_and_says_so(tmp_path):
    from tests.test_deadends import DeadEndRobot, with_deadend, writer as deadend_writer
    robot = DeadEndRobot(with_deadend())
    _, w = deadend_writer(robot, tmp_path)
    seen = []

    async def before(what):
        seen.append((what, [c for c, _ in robot.sent if c != "read_deadend_params"]))
        return {"backup": None, "note": "no robot backup: test"}
    w.before_write = before
    r = asyncio.run(mw.write_deadend_params(w, 70, {"plan_speed": 0.6}))
    assert r["ok"] and seen == [("dead end 70", [])] and r["robot_backup"]["note"] == "no robot backup: test"


def test_a_pathway_save_carries_the_backup_whatever_the_outcome(tmp_path):
    base, _ = a_draft()
    robot = FakeRobot(base)
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params, lambda: None)

    async def before(what):
        assert robot.sent == [] and what == "pathway 52"
        return {"backup": None, "note": "no robot backup: test"}
    w.before_write = before
    r = asyncio.run(mw.write_pathway_params(w, 52, {"plan_speed": 0.6}))
    assert r["robot_backup"]["note"] == "no robot backup: test"
