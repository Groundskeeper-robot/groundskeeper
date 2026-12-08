"""How far the robot may drive without an RTK fix (#51, app/lowcfd.py): the whole record goes back with the change,
as the app saves it; only the three distances change; a value the robot didn't keep puts the old record back."""
import asyncio
import copy

import pytest

from app import lowcfd
from app import mapwrite as mw
from app.store import Store

CFD = {"use_global_low_cfd_dis": True, "enable_advanced_fusion": True, "path_max_low_cfd_dis": 10.0,
       "area_max_low_cfd_dis": 50.0, "draw_path_max_low_cfd_dis": 5.0,
       "area_low_cfd_configs": {"1": {"area": 120.5, "area_max_low_cfd_dis": 50.0, "path_max_low_cfd_dis": 10.0,
                                      "name": "Front"}}}


class CfdRobot:
    def __init__(self, rec, ignore=(), refuse=False):
        self.rec, self.ignore, self.refuse, self.sent, self.pending = copy.deepcopy(rec), set(ignore), refuse, [], {}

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
            self.ignore = set()                          # only the first save is mangled
        for fut in self.pending.pop(cmd, []):
            fut.set_result({"state": -1 if self.refuse else 0, "msg": "busy" if self.refuse else "", "data": ""})

    async def read(self):
        return copy.deepcopy(self.rec)


async def _none():
    return {}


def run(robot, tmp_path, changes, **kw):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    return store, asyncio.run(lowcfd.write(w, changes, robot.read, **kw))


def test_a_change_goes_out_as_the_whole_record_and_is_read_back(tmp_path):
    robot = CfdRobot(CFD)
    store, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30})
    assert r["ok"], r
    assert [c for c, _ in robot.sent] == [lowcfd.SAVE]
    sent = robot.sent[0][1]
    assert sent["area_max_low_cfd_dis"] == 30.0 and sent["path_max_low_cfd_dis"] == 10.0
    assert sent["area_low_cfd_configs"] == CFD["area_low_cfd_configs"]                     # the table goes back whole
    assert sent["enable_advanced_fusion"] is True and sent["use_global_low_cfd_dis"] is True
    assert any(e["kind"] == "low_cfd_written" for e in store.events(5))


def test_an_empty_per_area_table_is_left_out_as_the_app_does():
    out = lowcfd.payload({**CFD, "area_low_cfd_configs": {}}, {"path_max_low_cfd_dis": 12})
    assert "area_low_cfd_configs" not in out and out["path_max_low_cfd_dis"] == 12.0


@pytest.mark.parametrize("changes", [{"area_max_low_cfd_dis": 101}, {"area_max_low_cfd_dis": -1},
                                     {"path_max_low_cfd_dis": True}, {"enable_advanced_fusion": False},
                                     {"use_global_low_cfd_dis": False}, {"area_low_cfd_configs": {}}])
def test_only_the_three_distances_in_the_apps_range_change(changes, tmp_path):
    robot = CfdRobot(CFD)
    with pytest.raises(ValueError):
        run(robot, tmp_path, changes)
    assert robot.sent == []


@pytest.mark.parametrize("rec, why", [({k: v for k, v in CFD.items() if k != "path_max_low_cfd_dis"}, "lack"),
                                      ({**CFD, "new_switch": 1}, "does not know"),
                                      ({**CFD, "area_low_cfd_configs": [1]}, "table")])
def test_a_read_it_cannot_send_back_whole_is_refused(rec, why, tmp_path):
    robot = CfdRobot(rec)
    with pytest.raises(ValueError, match=why):
        run(robot, tmp_path, {"area_max_low_cfd_dis": 30})
    assert robot.sent == []


def test_a_value_the_robot_did_not_keep_puts_the_old_record_back(tmp_path):
    robot = CfdRobot(CFD, ignore={"area_max_low_cfd_dis"})
    store, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20})
    assert not r["ok"] and r["rollback_ok"] and "area_max_low_cfd_dis" in r["error"], r
    assert robot.rec["path_max_low_cfd_dis"] == 10.0                                       # the other change went back
    assert any(e["kind"] == "low_cfd_failed" for e in store.events(5))


def test_nothing_is_sent_when_nothing_changes_and_the_gate_is_asked_under_the_lock(tmp_path):
    robot = CfdRobot(CFD)
    _, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 50})
    assert r["unchanged"] and robot.sent == []
    with pytest.raises(mw.WriteRefused, match="charger"):
        run(robot, tmp_path, {"area_max_low_cfd_dis": 30}, check=lambda: "the robot must be on its charger")
    assert robot.sent == []


def test_the_save_is_a_write_command_and_the_read_a_read():
    from app import commands
    assert lowcfd.SAVE in mw.WRITE_COMMANDS and lowcfd.READ in commands.READ_ONLY_COMMANDS


# -- the routes (app/main.py): read fresh from the robot, gated like the settings saves --------------------------------
class CfdRec:
    def __init__(self, tmp_path, reply, writes=True, charging=2):
        import time
        self.store = Store(str(tmp_path / "t.db"))
        self.store.set_setting("map_write_enabled", writes)
        self.snapshot_at, self.run_id, self.t, self.reply, self.cfd = time.time(), None, {"charging": charging}, reply, None

    def can_read(self):
        return True

    def plan_active(self):
        return False

    async def request(self, cmd, **kw):
        assert cmd == lowcfd.READ
        return copy.deepcopy(self.reply)


def _request(rec):
    from types import SimpleNamespace
    ops = SimpleNamespace(link=SimpleNamespace(why_no_writes=lambda: None),
                          controller=SimpleNamespace(start_settling=lambda: None), map_writer=None)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec, ops=ops, store=rec.store)))


def test_the_card_reads_the_robot_now_and_says_why_saving_is_off(tmp_path):
    from app import main
    rec = CfdRec(tmp_path, {"state": 0, "msg": "", "data": CFD}, writes=False)
    d = asyncio.run(main.low_cfd(_request(rec)))
    assert d["settings"] == CFD and d["areas"] == 1 and "switched off" in d["blocked"]
    assert rec.cfd == CFD                                                   # Map Studio's per-area view sees it too
    assert [f["key"] for f in d["fields"] if f["editable"]] == ["area_max_low_cfd_dis", "path_max_low_cfd_dis",
                                                               "draw_path_max_low_cfd_dis"]


def test_a_save_off_the_charger_is_refused_before_anything_is_read(tmp_path):
    from fastapi import HTTPException
    from app import main
    rec = CfdRec(tmp_path, {"state": 0, "msg": "", "data": CFD}, charging=0)
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_low_cfd(_request(rec), {"changes": {"area_max_low_cfd_dis": 30}}))
    assert e.value.status_code == 409 and "charger" in e.value.detail


# -- review fixes ----------------------------------------------------------------------------------------------------
class TableDropRobot(CfdRobot):
    """Keeps the distances of its first save but empties its per-area table."""
    def publish(self, cmd, payload):
        first = not any(c == cmd for c, _ in self.sent)
        super().publish(cmd, payload)
        if first:
            self.rec["area_low_cfd_configs"] = {}


def test_a_per_area_table_the_robot_did_not_keep_puts_the_old_record_back(tmp_path):
    robot = TableDropRobot(CFD)
    store, r = run(robot, tmp_path, {"draw_path_max_low_cfd_dis": 6})
    assert not r["ok"] and "area_low_cfd_configs" in r["error"] and r["rollback_ok"], r
    assert robot.rec["area_low_cfd_configs"] == CFD["area_low_cfd_configs"] and robot.rec["draw_path_max_low_cfd_dis"] == 5.0


def test_the_table_compares_by_value_and_an_empty_one_matches_none():
    assert lowcfd.differs(CFD, copy.deepcopy(CFD)) == []
    assert lowcfd.differs({**CFD, "area_low_cfd_configs": {}}, {k: v for k, v in CFD.items() if k != "area_low_cfd_configs"}) == []
    odd = copy.deepcopy(CFD)
    odd["area_low_cfd_configs"]["1"]["path_max_low_cfd_dis"] = 12.0
    assert lowcfd.differs(odd, CFD) == ["area_low_cfd_configs"]


def test_after_a_good_rollback_the_result_is_the_restored_record(tmp_path):
    robot = CfdRobot(CFD, ignore={"area_max_low_cfd_dis"})
    _, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20})
    assert r["rollback_ok"] and r["after"]["path_max_low_cfd_dis"] == 10.0          # what the card shows now
    assert r["rejected"]["path_max_low_cfd_dis"] == 20.0


def test_a_save_is_refused_when_the_robot_changed_since_the_page_read(tmp_path):
    robot = CfdRobot({**CFD, "area_max_low_cfd_dis": 10.0})                        # set to 10 in the app meanwhile
    with pytest.raises(mw.WriteRefused, match="changed since"):
        run(robot, tmp_path, {"area_max_low_cfd_dis": 20}, expect={"area_max_low_cfd_dis": 30})
    assert robot.sent == []
    _, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 20}, expect={"area_max_low_cfd_dis": 10})
    assert r["ok"]


# -- one write sequence (app/writeseq.py): the put-back is judged by its read-back -------------------------------------
class PutBackRobot(CfdRobot):
    """Mangles its first save (ignores `ignore`); the put-back is applied, then `then` is laid over it, and its reply
    says state `back_state`."""
    def __init__(self, rec, ignore=(), back_state=0, then=None):
        super().__init__(rec, ignore)
        self.back_state, self.then = back_state, then or {}

    def publish(self, cmd, payload):
        if not self.sent:
            return super().publish(cmd, payload)
        self.sent.append((cmd, copy.deepcopy(payload)))
        self.rec.update(copy.deepcopy(payload))
        self.rec.update(self.then)
        for fut in self.pending.pop(cmd, []):
            fut.set_result({"state": self.back_state, "msg": "" if self.back_state == 0 else "busy", "data": ""})


def test_a_put_back_whose_reply_failed_counts_as_done_when_it_reads_back(tmp_path):
    robot = PutBackRobot(CFD, ignore={"area_max_low_cfd_dis"}, back_state=-1)
    store, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20})
    assert [c for c, _ in robot.sent] == [lowcfd.SAVE, lowcfd.SAVE]
    assert not r["ok"] and r["rollback_ok"] is True, r                # the read-back alone decides
    assert any("previous limits restored" in (e["detail"] or "") for e in store.events(5))


def test_after_a_put_back_that_did_not_take_the_result_is_its_read_back(tmp_path):
    robot = PutBackRobot(CFD, ignore={"area_max_low_cfd_dis"}, then={"draw_path_max_low_cfd_dis": 7.0})
    _, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20})
    assert r["rollback_ok"] is False, r
    assert r["after"]["draw_path_max_low_cfd_dis"] == 7.0 and r["after"]["path_max_low_cfd_dis"] == 10.0  # last read
    assert r["rejected"]["path_max_low_cfd_dis"] == 20.0                                 # the read that showed it


def _versions_at_send(w, store, cmd, kind):
    """What the version history held for `kind` as each `cmd` went out (the writer's publish, wrapped)."""
    seen, publish = [], w.publish

    def spy(c, payload, *a, **kw):
        if c == cmd:
            seen.append(store.latest_version(kind))
        return publish(c, payload, *a, **kw)
    w.publish = spy
    return seen


def test_the_limits_are_kept_as_a_version_before_the_send(tmp_path):
    robot = CfdRobot(CFD, refuse=True)
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    seen = _versions_at_send(w, store, lowcfd.SAVE, "cfd")
    r = asyncio.run(lowcfd.write(w, {"area_max_low_cfd_dis": 30}, robot.read))
    assert not r["ok"] and seen == [CFD]                     # already kept when the save went out


def test_limits_the_robot_did_not_take_are_reported_not_applied_and_nothing_goes_back(tmp_path):
    robot = CfdRobot(CFD, refuse=True)                    # refuses the save: the robot keeps its limits
    store, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30})
    assert [c for c, _ in robot.sent] == [lowcfd.SAVE]                    # no put-back of what it already has
    assert not r["ok"] and "did not apply" in r["error"] and "rollback_ok" not in r, r
    assert r["after"] == CFD


class ShakyPutBackRobot(PutBackRobot):
    """The put-back's reply fails; the reads after it answer `reads` in turn (a record, or None for the robot's own)."""
    def __init__(self, rec, reads, **kw):
        super().__init__(rec, back_state=-1, **kw)
        self.reads = list(reads)

    async def read(self):
        if len(self.sent) > 1 and self.reads:
            got = self.reads.pop(0)
            if got is not None:
                return copy.deepcopy(got)
        return await super().read()


def test_a_put_back_with_no_good_reply_needs_two_good_reads(tmp_path):
    robot = ShakyPutBackRobot(CFD, [None, {**CFD, "path_max_low_cfd_dis": 20.0}], ignore={"area_max_low_cfd_dis"})
    _, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20})
    assert r["rollback_ok"] is False and r["after"]["path_max_low_cfd_dis"] == 20.0, r    # stale-good, then not
    robot = ShakyPutBackRobot(CFD, [None, None], ignore={"area_max_low_cfd_dis"})
    _, r = run(robot, tmp_path / "b", {"area_max_low_cfd_dis": 30, "path_max_low_cfd_dis": 20})
    assert r["rollback_ok"] is True, r                                                    # good twice


def test_a_failed_second_look_leaves_the_save_unverified_not_not_applied(tmp_path):
    class OldThenNoRead(CfdRobot):
        """Answers the first read after the save with the old limits; the second read fails."""
        reads_after = 0

        async def read(self):
            if self.sent:
                self.reads_after += 1
                if self.reads_after == 1:
                    return copy.deepcopy(CFD)
                raise TimeoutError("no reply in 15 s")
            return await super().read()
    robot = OldThenNoRead(CFD)
    store, r = run(robot, tmp_path, {"area_max_low_cfd_dis": 30})
    assert r["unverified"] and "no reply in 15 s" in r["error"] and "did not apply" not in r["error"], r
    assert [c for c, _ in robot.sent] == [lowcfd.SAVE]                   # nothing sent back
    assert not any("not applied" in (e["detail"] or "") for e in store.events(5))
