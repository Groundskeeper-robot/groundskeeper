"""Sidewalk writes (#16) from Map Studio, as the app sends them [static read]: a create without an id, a rename or
reshape in place with the record's id and links, a delete by id. Only the snow blower's sidewalks (head_type 1).
Synthetic data only."""
import asyncio
import copy

import pytest

from app import commands, mapstudio as ms, mapwrite as mw
from tests.test_mapstudio import REF, lonlat, pts, sample_map
from tests.test_mapwrite import FakeRobot, writer

CREATE_KEYS = {"range", "ref", "name", "snowPiles", "trimming_edges", "head_type"}


def walk(wid=60, head=1, **over):
    m = sample_map()
    ref = m["pathways"][0]["ref"]
    return {"id": wid, "name": "front walk", "ref": copy.deepcopy(ref), "range": pts((2, 2), (8, 2), (14, 3)),
            "head_type": head, "connectids": [3], "snowPiles": [], "trimming_edges": [], "start_id": 3, "end_id": 0,
            "tow_length": 0.5, "tow_width": 1.1, **over}


def with_walks(*walks):
    m = sample_map()
    m["sidewalks"] = [copy.deepcopy(w) for w in walks]
    return m


class WalkRobot(FakeRobot):
    """Answers save_sidewalk / del_sidewalk as the third-party record shows (the saved record in the reply)."""

    def __init__(self, raw, fail=(), on_update=None, on_delete=None):
        super().__init__(raw, fail)
        self.on_update, self.on_delete = on_update, on_delete

    def _apply(self, cmd, payload):
        if cmd in self.fail:
            self.fail.discard(cmd)
            return {"state": -1, "msg": "refused"}
        walks = self.map.setdefault("sidewalks", [])
        if cmd == "save_sidewalk" and "id" not in payload:
            f = {**copy.deepcopy(payload), "id": self.next_id, "connectids": [], "start_id": 0, "end_id": 0,
                 "tow_length": 0.5, "tow_width": 1.1}
            self.next_id += 1
            walks.append(f)
            return {"state": 0, "msg": "", "data": f}
        if cmd == "save_sidewalk":
            f = next(x for x in walks if x["id"] == payload["id"])
            f.update(copy.deepcopy(payload))
            if self.on_update:
                self.on_update(f)
            return {"state": 0, "msg": "", "data": copy.deepcopy(f)}
        if cmd == "del_sidewalk":
            self.map["sidewalks"] = [x for x in walks if x["id"] != payload["id"]]
            if self.on_delete:
                self.on_delete(self.map)
            return {"state": 0, "msg": "", "data": ""}
        return super()._apply(cmd, payload)


def sent(robot):
    return [c for c, _ in robot.sent if c not in ("save_map_backup_and_get_all_map_backup_nameandid",
                                                  "upload_cloud_map_backup")]


# -- add -----------------------------------------------------------------------------------------------------------
def test_a_new_sidewalk_is_created_without_an_id_for_the_snow_blower(tmp_path):
    base = with_walks()
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "sidewalks", "name": "back walk",
                                    "coords": [lonlat(3, 20), lonlat(9, 20)]}, REF)
    (step,) = mw.plan(base, draft, REF)["steps"]
    assert step["cmd"] == "save_sidewalk" and set(step["payload"]) == CREATE_KEYS and step["payload"]["head_type"] == 1
    robot = WalkRobot(base)
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    assert sent(robot) == ["save_sidewalk"]
    assert [x["name"] for x in robot.map["sidewalks"]] == ["back walk"]


def test_a_new_sidewalk_next_to_a_patrol_line_is_still_a_sidewalk():
    base = with_walks(walk(head=4))
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "sidewalks", "coords": [lonlat(3, 20), lonlat(9, 20)]}, REF)
    new = next(f for f in draft["sidewalks"] if f["id"] != 60)
    assert new["head_type"] == 1


def test_a_sidewalk_the_robot_saves_under_another_head_is_undone(tmp_path):
    base = with_walks()
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "sidewalks", "coords": [lonlat(3, 20), lonlat(9, 20)]}, REF)
    robot = WalkRobot(base)
    orig = robot._apply

    def apply(cmd, payload):                 # the robot keeps the head type it is sent; this one doesn't
        out = orig(cmd, payload)
        if cmd == "save_sidewalk" and "id" not in payload:
            robot.map["sidewalks"][-1]["head_type"] = 99
        return out
    robot._apply = apply
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and any("head type 99" in p for p in r["problems"])
    assert robot.map["sidewalks"] == [] and ("del_sidewalk", {"id": 900}) in robot.sent


# -- change in place -------------------------------------------------------------------------------------------------
def test_a_rename_and_reshape_keep_the_id_and_the_links(tmp_path):
    base = with_walks(walk())
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "drive walk"}, REF)
    ring = [lonlat(p["x"], p["y"]) for p in base["sidewalks"][0]["range"]]
    ring[1] = lonlat(8, 3)
    draft, _ = ms.apply_edit(draft, {"op": "shape", "kind": "sidewalks", "id": 60, "coords": ring}, REF)
    (step,) = mw.plan(base, draft, REF)["steps"]
    assert step["op"] == "update" and step["cmd"] == "save_sidewalk"
    assert list(step["payload"]) == list(mw.WALK_KEYS)
    assert step["payload"]["id"] == 60 and step["payload"]["connectids"] == [3] and step["payload"]["head_type"] == 1
    robot = WalkRobot(base)
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    assert sent(robot) == ["save_sidewalk"]
    (f,) = robot.map["sidewalks"]
    assert f["id"] == 60 and f["name"] == "drive walk" and f["connectids"] == [3]


@pytest.mark.parametrize("head", [4, 99])
def test_patrol_lines_and_path_memory_stay_in_the_app(head):
    base = with_walks(walk(head=head))
    renamed, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "x"}, REF)
    deleted, _ = ms.apply_edit(base, {"op": "delete", "kind": "sidewalks", "id": 60}, REF)
    for draft in (renamed, deleted):
        p = mw.plan(base, draft, REF, plans=[])
        assert p["steps"] == [] and len(p["blocked"]) == 1


def test_an_edit_the_robot_saves_without_its_links_is_undone(tmp_path):
    base = with_walks(walk())
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "x"}, REF)
    robot = WalkRobot(base, on_update=lambda f: f.update(connectids=[]) if f["name"] == "x" else None)
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and any("connectids came back as []" in p for p in r["problems"])
    (f,) = robot.map["sidewalks"]
    assert f["name"] == "front walk" and f["connectids"] == [3] and r["rollback_ok"]


def test_a_new_line_marked_for_another_head_is_not_added():
    base = with_walks()
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "sidewalks", "coords": [lonlat(3, 20), lonlat(9, 20)]}, REF)
    draft["sidewalks"][0]["head_type"] = 4
    p = mw.plan(base, draft, REF)
    assert p["steps"] == [] and "only a snow blower sidewalk can be added" in p["blocked"][0]["why"]


def test_a_record_without_its_links_is_not_sent():
    w = walk()
    del w["connectids"]
    base = with_walks(w)
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "x"}, REF)
    p = mw.plan(base, draft, REF)
    assert p["steps"] == [] and "lacks some of its keys" in p["blocked"][0]["why"]


def test_a_sidewalk_changed_on_the_robot_since_it_was_read_is_refused(tmp_path):
    base = with_walks(walk())
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "x"}, REF)
    robot = WalkRobot(base)
    robot.map["sidewalks"][0]["snowPiles"] = [{"x": 1, "y": 1}]     # the app added a pile meanwhile
    store, w = writer(robot, tmp_path)
    with pytest.raises(mw.WriteRefused, match="changed on the robot"):
        asyncio.run(w.write(base, draft, REF))
    assert sent(robot) == []


def test_a_failed_update_puts_the_sidewalk_back(tmp_path):
    base = with_walks(walk())
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "x"}, REF)
    robot = WalkRobot(base, on_update=lambda f: f.update(head_type=4) if f["name"] == "x" else None)
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and any("head type 4" in p for p in r["problems"])
    saves = [p for c, p in robot.sent if c == "save_sidewalk"]
    assert len(saves) == 2 and saves[1] == mw.walk_payload(walk())          # the record as it was, same id
    (f,) = robot.map["sidewalks"]
    assert f["id"] == 60 and f["name"] == "front walk" and f["head_type"] == 1 and r["rollback_ok"]


# -- delete ----------------------------------------------------------------------------------------------------------
def deleted():
    base = with_walks(walk())
    draft, _ = ms.apply_edit(base, {"op": "delete", "kind": "sidewalks", "id": 60}, REF)
    return base, draft


def test_a_delete_needs_the_plans_and_none_of_them_naming_it():
    base, draft = deleted()
    assert "could not be checked" in mw.plan(base, draft, REF)["blocked"][0]["why"]
    p = mw.plan(base, draft, REF, plans=[{"id": 1, "name": "Snow", "areaIds": [2, 60]}])
    assert p["steps"] == [] and "“Snow” uses it" in p["blocked"][0]["why"]
    (step,) = mw.plan(base, draft, REF, plans=[{"id": 1, "name": "Snow", "areaIds": [2]}])["steps"]
    assert step["cmd"] == "del_sidewalk" and step["payload"] == {"id": 60} and step["big"]


def plans_now(plans):
    async def read():
        if isinstance(plans, Exception):
            raise plans
        return copy.deepcopy(plans)
    return read


def test_a_delete_asks_first_then_goes_by_id(tmp_path):
    base, draft = deleted()
    robot = WalkRobot(base)
    store, w = writer(robot, tmp_path)
    with pytest.raises(mw.WriteRefused, match="explicit OK"):
        asyncio.run(w.write(base, draft, REF, plans_seen=[], read_plans=plans_now([])))
    r = asyncio.run(w.write(base, draft, REF, allow_big=True, plans_seen=[], read_plans=plans_now([])))
    assert r["ok"] and r["verified"], r
    assert sent(robot) == ["del_sidewalk"] and robot.map["sidewalks"] == []


SNOW = [{"id": 1, "name": "Snow", "areaIds": [2, 60]}]


@pytest.mark.parametrize("seen, now", [
    ([], SNOW),                       # added to a plan since Map Studio looked: the fresh read holds it back
    (SNOW, []),                       # the view said a plan uses it: the fresh read can't add a delete not shown
    ([], ValueError("no reply")),     # the read failed
    ([], [{"id": 1, "name": "Snow", "areaIds": "2,60"}]),     # a reply the panel can't check
    ([], {"data": []}),
    (None, []),
])
def test_a_delete_goes_only_if_both_the_shown_and_a_fresh_read_of_the_plans_leave_it_out(tmp_path, seen, now):
    base, draft = deleted()
    robot = WalkRobot(base)
    store, w = writer(robot, tmp_path)
    with pytest.raises(mw.WriteRefused, match="Snow|could not be checked"):
        asyncio.run(w.write(base, draft, REF, allow_big=True, plans_seen=seen, read_plans=plans_now(now)))
    assert sent(robot) == []


def test_a_delete_not_among_the_confirmed_changes_is_refused(tmp_path):
    # Map Studio showed it blocked (a plan used it), the plan has gone since, and the OK given was for other changes:
    # nothing goes that the person did not see in the confirm dialog.
    base, draft = deleted()
    robot = WalkRobot(base)
    store, w = writer(robot, tmp_path)
    with pytest.raises(mw.WriteRefused, match="not in what you confirmed"):
        asyncio.run(w.write(base, draft, REF, allow_big=True, plans_seen=[], read_plans=plans_now([]),
                            confirmed=["Grow an area by half"]))
    assert sent(robot) == []
    label = mw.plan(base, draft, REF, [])["steps"][0]["label"]
    r = asyncio.run(w.write(base, draft, REF, allow_big=True, plans_seen=[], read_plans=plans_now([]),
                            confirmed=[label]))
    assert r["ok"] and sent(robot) == ["del_sidewalk"]


def test_a_sidewalk_delete_that_has_to_be_undone_says_it_is_not_as_it_was(tmp_path):
    base, draft = deleted()

    def also_move_a_zone(m):          # the read-back then finds something the draft did not touch: undo
        for p in m["nogozones"][0]["range"]:
            p["x"] += 2
    robot = WalkRobot(base, on_delete=also_move_a_zone)
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF, allow_big=True, plans_seen=[], read_plans=plans_now([])))
    assert not r["ok"] and r["rollback_ok"] is False
    assert any("new id, without its links" in x for x in r["after_rollback"])
    assert any("NOT fully undone" in n for n in r["rollback"])
    (back,) = robot.map["sidewalks"]
    assert back["id"] != 60 and back["name"] == "front walk" and back["head_type"] == 1


def test_the_delete_all_command_is_never_sent():
    assert "del_all_sidewalk" not in mw.WRITE_COMMANDS
    with pytest.raises(commands.ReadOnlyViolation):
        commands.check_command("del_all_sidewalk")


# -- #123: a pathway end the robot changes after an area write -------------------------------------------------------
@pytest.mark.parametrize("to", [0, -1])
def test_a_pathway_end_left_unlinked_after_an_area_write_is_reported(to):
    before = sample_map()
    after = copy.deepcopy(before)
    p = after["pathways"][0]
    p["start_id"] = to
    problems = mw.link_problems(before, after, before, REF)
    assert problems == [f"pathway “52” start link changed 1 → {to}"]      # unnamed: called by its id


def test_the_control_log_gets_no_sidewalk_location(tmp_path):
    base = with_walks(walk())
    draft, _ = ms.apply_edit(base, {"op": "rename", "kind": "sidewalks", "id": 60, "name": "x"}, REF)
    draft, _ = ms.apply_edit(draft, {"op": "add", "kind": "sidewalks", "coords": [lonlat(3, 20), lonlat(9, 20)]}, REF)
    robot = WalkRobot(base)
    store, w = writer(robot, tmp_path)
    assert asyncio.run(w.write(base, draft, REF))["ok"]
    logged = [row for row in store.db.execute("SELECT cmd, args FROM control_log").fetchall() if row[0] == "save_sidewalk"]
    assert len(logged) == 2 and not any("ref" in a or "range" in a or "latitude" in a for _, a in logged)


def test_a_sidewalk_made_without_a_reply_is_found_and_undone(tmp_path):
    base = with_walks()
    draft, _ = ms.apply_edit(base, {"op": "add", "kind": "sidewalks", "name": "late",
                                    "coords": [lonlat(3, 20), lonlat(9, 20)]}, REF)
    robot = WalkRobot(base)
    orig = robot._apply

    def apply(cmd, payload):            # it saves, but the reply says it failed
        out = orig(cmd, payload)
        return {"state": -1, "msg": "timeout"} if cmd == "save_sidewalk" else out
    robot._apply = apply
    store, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and ("del_sidewalk", {"id": 900}) in robot.sent and robot.map["sidewalks"] == []
