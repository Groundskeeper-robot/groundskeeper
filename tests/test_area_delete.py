"""Deleting an area (app/areadelete.py, ADR 0021): refused while a plan or a link uses it, everything kept first, and
anything else the delete changed put back. The fake robot drops the area on del_clean_area and can be told to also
change another area, its settings or a plan (what the robot does on a delete is inferred, so the panel checks)."""
import asyncio
import copy
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import areadelete as ad, areasettings as aset, main, mapwrite as mw
from tests.test_area_settings import READ, SettingsRobot
from tests.test_area_writes import writer
from tests.test_mapstudio import REF, pts, sample_map

PLANS = [{"id": 1, "name": "Front", "areaIds": [1], "enable_self_order": True},
         {"id": 2, "name": "All", "areaIds": [1, 11], "enable_self_order": False}]


def a_map():
    m = sample_map()
    m["areas"].append({"id": 12, "name": "side", "ref": m["areas"][0]["ref"],
                       "range": pts((50, 0), (60, 0), (60, 10), (50, 10))})
    return m


class DeleteRobot(SettingsRobot):
    def __init__(self, raw=None, plans=PLANS, side=(), state=0, keep=False, **kw):
        super().__init__(raw or a_map(), **kw)
        self.params[11] = {**copy.deepcopy(READ), "id": 11, "gap": 0.35}
        self.plans = copy.deepcopy(plans)
        self.side, self.state, self.keep = set(side), state, keep
        self.drop_plan_saves = False                 # answers a plan save, keeps none
        self.unreadable = set()

    def _apply(self, cmd, payload):
        if cmd == ad.DELETE:
            aid = payload["id"]
            if self.state != 0:
                return {"state": self.state, "msg": "refused", "data": ""}
            if not self.keep:
                self.map["areas"] = [a for a in self.map["areas"] if a["id"] != aid]
                self.params.pop(aid, None)
            if "settings" in self.side:                      # another area's settings disturbed
                self.params[11]["gap"] = 0.5
            if "record" in self.side:                        # another area's record disturbed
                ms_area = next(a for a in self.map["areas"] if a["id"] == 11)
                ms_area["name"] = "renamed by the robot"
            if "plan" in self.side:                          # a plan that didn't use it dropped anyway
                self.plans = [p for p in self.plans if p["id"] != 2]
            if "zone" in self.side:                          # another kind of feature disturbed
                self.map["nogozones"] = []
            return {"state": 0, "msg": "deleted successfully.", "data": ""}
        if cmd == mw.PLAN_SAVE and self.drop_plan_saves:
            return {"state": 0, "msg": "The plan was saved successfully.", "data": ""}
        if cmd == mw.PLAN_SAVE:
            self.plans = [p for p in self.plans if p["id"] != payload["id"]] + [copy.deepcopy(payload)]
            return {"state": 0, "msg": "The plan was saved successfully.", "data": ""}
        return super()._apply(cmd, payload)

    async def read(self, aid):
        if aid in self.unreadable:
            raise TimeoutError("no reply")
        return await super().read(aid)

    async def read_plans(self):
        return copy.deepcopy(self.plans)


def delete(robot, tmp_path, aid=12, **kw):
    store, w = writer(robot, tmp_path)
    return store, asyncio.run(ad.delete_area(w, aid, robot.read_plans, robot.read, REF, **kw))


def test_an_area_nothing_uses_is_deleted_after_everything_is_kept(tmp_path):
    robot = DeleteRobot()
    store, r = delete(robot, tmp_path, name="side")
    assert r["ok"] and r["deleted"] == {"id": 12, "name": "side"} and r["put_back"] == [] and r["problems"] == [], r
    assert [c for c, _ in robot.sent] == [ad.DELETE, "upload_cloud_map_backup"]
    assert robot.sent[0][1] == {"id": 12}
    assert store.latest_version("prewrite")["area_records"]["12"]["name"] == "side"
    every = store.version(store.versions_like("area_params:all")[0]["id"])["json"]["settings"]
    assert set(every) == {"1", "11", "12"}                                   # every area's settings, before the send
    assert store.versions_like("area_deleted:12")
    assert ms_ids(robot.map) == [1, 11]


def ms_ids(m):
    return [a["id"] for a in m["areas"]]


def test_an_area_a_plan_uses_is_refused_before_anything_is_sent(tmp_path):
    robot = DeleteRobot()
    with pytest.raises(mw.WriteRefused, match="^the plans “Front”, “All” use it and pathway"):
        delete(robot, tmp_path, aid=1)
    assert robot.sent == []


def test_an_area_a_pathway_links_to_is_refused(tmp_path):
    robot = DeleteRobot(plans=[])
    with pytest.raises(mw.WriteRefused, match="pathway .* links to it; delete or move that first"):
        delete(robot, tmp_path, aid=11)
    assert robot.sent == []


def test_links_are_read_from_connectids_first_then_the_ends():
    m = a_map()
    m["deadends"] = [{"id": 70, "name": "nook", "connectids": [12], "start_id": 0, "end_id": 0}]
    m["sidewalks"] = [{"id": 80, "name": "walk", "connectids": [], "start_id": 12, "end_id": -1}]
    assert [(x["kind"], x["id"]) for x in ad.links_to(m, 12)] == [("deadends", 70), ("sidewalks", 80)]


def test_plans_that_cannot_be_read_refuse(tmp_path):
    robot = DeleteRobot(plans=None)
    robot.plans = "not a list"
    with pytest.raises(mw.WriteRefused, match="plans could not be checked"):
        delete(robot, tmp_path)
    assert robot.sent == []


def test_a_name_the_page_did_not_see_refuses(tmp_path):
    robot = DeleteRobot()
    with pytest.raises(mw.WriteRefused, match="name on the robot changed"):
        delete(robot, tmp_path, name="the old side")
    assert robot.sent == []


def test_another_areas_settings_the_delete_changed_are_put_back(tmp_path):
    robot = DeleteRobot(side={"settings"})
    _, r = delete(robot, tmp_path)
    assert r["ok"] and r["put_back"] == [{"what": "the settings of area “back”", "ok": True}], r
    assert robot.params[11]["gap"] == 0.35


def test_another_areas_record_the_delete_changed_is_put_back(tmp_path):
    robot = DeleteRobot(side={"record"})
    _, r = delete(robot, tmp_path)
    assert r["ok"] and {"what": "area “back”", "ok": True} in r["put_back"], r
    assert next(a for a in robot.map["areas"] if a["id"] == 11)["name"] == "back"


def test_a_plan_the_delete_dropped_is_saved_again(tmp_path):
    robot = DeleteRobot(side={"plan"})
    _, r = delete(robot, tmp_path)
    assert r["ok"] and r["put_back"] == [{"what": "plan “All”", "ok": True}], r
    assert next(p for p in robot.plans if p["id"] == 2)["areaIds"] == [1, 11]


def test_any_other_feature_that_changed_is_reported(tmp_path):
    robot = DeleteRobot(side={"zone"})
    _, r = delete(robot, tmp_path)
    assert r["ok"] and r["problems"] == ["no-go zone “bed”: gone"], r


def test_a_paused_plan_refusal_is_named_and_nothing_is_put_back(tmp_path):
    robot = DeleteRobot(state=-3)
    store, r = delete(robot, tmp_path)
    assert not r["ok"] and "a plan is paused" in r["error"], r
    assert not store.versions_like("area_deleted:12") and ms_ids(robot.map) == [1, 11, 12]


def test_settings_kept_for_a_deleted_area_are_never_sent_to_its_id_again(tmp_path):
    robot = DeleteRobot()
    store, w = writer(robot, tmp_path)
    store.save_version("area_params:12", {"at": time.time(), "settings": {**READ, "id": 12}})
    vid = store.versions_like("area_params:12")[0]["id"]
    assert aset.kept_values(store, "area_params:12", vid)
    time.sleep(0.01)
    asyncio.run(ad.delete_area(w, 12, robot.read_plans, robot.read, REF))
    with pytest.raises(ValueError, match="deleted since"):
        aset.kept_values(store, "area_params:12", vid)


def test_the_route_needs_a_person_and_the_page_s_name(monkeypatch):
    called = []
    r = SimpleNamespace(map_raw=a_map(), plans=copy.deepcopy(PLANS), reload_plans=None, read_area_params=None,
                        reload_map=None, store=SimpleNamespace(setting=lambda k: None))
    req = SimpleNamespace()
    monkeypatch.setattr(main, "rec", lambda _: r)
    monkeypatch.setattr(main, "_pathway_write_block", lambda _: None)
    monkeypatch.setattr(main, "_person", lambda _: called.append("person"))
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.delete_area(req, 12, {}))
    assert e.value.status_code == 400 and called == ["person"]
    check = asyncio.run(main.area_delete_check(req, 1))
    assert check["plans"] == ["Front", "All"] and "use it" in check["blocked"]
    assert asyncio.run(main.area_delete_check(req, 12))["blocked"] is None


def test_a_refusal_names_the_plans_and_the_links_together():
    why = ad.refusal(a_map(), PLANS, 1)
    assert why == "the plans “Front”, “All” use it and pathway “52” links to it; take it out of them and delete or move that first"


def test_an_area_a_no_go_zone_belongs_to_is_refused(tmp_path):
    m = a_map()
    m["nogozones"][0]["area_id"] = 12
    assert ad.refusal(m, [], 12) == "no-go zone “bed” belongs to it; delete that zone first"
    robot = DeleteRobot(raw=m)
    with pytest.raises(mw.WriteRefused, match="belongs to it"):
        delete(robot, tmp_path)
    assert robot.sent == []


def test_three_reasons_are_listed_with_commas():
    m = a_map()
    m["nogozones"][0]["area_id"] = 1
    assert ad.refusal(m, PLANS[:1], 1) == ("the plan “Front” uses it, pathway “52” links to it and no-go zone “bed” "
                                           "belongs to it; take it out of the plan, delete or move that and delete "
                                           "that zone first")


def test_a_delete_the_robot_has_not_done_yet_still_marks_the_id(tmp_path):
    robot = DeleteRobot(keep=True)          # answered, but still listed: it may go a moment later
    store, r = delete(robot, tmp_path)
    assert not r["ok"] and "still lists it" in r["error"], r
    assert store.versions_like("area_deleted:12")


def test_a_map_that_cannot_be_read_back_still_puts_back_the_rest(tmp_path, monkeypatch):
    robot = DeleteRobot(side={"settings"})
    store, w = writer(robot, tmp_path)

    async def no_map():
        return None
    monkeypatch.setattr(w, "_read_back", no_map)
    r = asyncio.run(ad.delete_area(w, 12, robot.read_plans, robot.read, REF))
    assert r["unverified"] and r["put_back"] == [{"what": "the settings of area “back”", "ok": True}], r
    assert robot.params[11]["gap"] == 0.35 and store.versions_like("area_deleted:12")


def test_an_open_draft_blocks_the_delete(monkeypatch):
    r = SimpleNamespace(map_raw=a_map(), plans=[], store=SimpleNamespace(setting=lambda k: {"map": {}}))
    monkeypatch.setattr(main, "rec", lambda _: r)
    monkeypatch.setattr(main, "_pathway_write_block", lambda _: None)
    assert "draft is open" in asyncio.run(main.area_delete_check(SimpleNamespace(), 12))["blocked"]


def test_only_a_missing_area_is_a_404(tmp_path, monkeypatch):
    robot = DeleteRobot()
    with pytest.raises(ad.NoSuchArea):
        delete(robot, tmp_path, aid=99)
    monkeypatch.setattr(ad, "_check_and_put_back", lambda *a, **k: (_ for _ in ()).throw(ValueError("odd data")))
    with pytest.raises(ValueError) as e:
        delete(robot, tmp_path)
    assert not isinstance(e.value, ad.NoSuchArea)


def test_an_area_whose_settings_cannot_be_read_refuses(tmp_path):
    robot = DeleteRobot()
    robot.unreadable = {11}
    with pytest.raises(mw.WriteRefused, match="mow settings of area 11 could not be read first"):
        delete(robot, tmp_path)
    assert robot.sent == []


def test_a_record_and_settings_both_changed_go_back_as_they_were(tmp_path):
    robot = DeleteRobot(side={"record", "settings"})
    _, r = delete(robot, tmp_path)
    assert r["ok"] and all(p["ok"] for p in r["put_back"]), r
    assert next(a for a in robot.map["areas"] if a["id"] == 11)["name"] == "back"   # not the changed record again
    assert robot.params[11]["gap"] == 0.35


def test_a_plan_save_the_robot_acknowledged_but_did_not_keep_is_not_put_back(tmp_path):
    robot = DeleteRobot(side={"plan"})
    robot.drop_plan_saves = True
    _, r = delete(robot, tmp_path)
    assert not r["ok"] and r["put_back"] == [{"what": "plan “All”", "ok": False}], r
    assert "could not be put back" in r["error"]


@pytest.mark.parametrize("reply, ok", [({"state": 0, "data": {"data": None}}, False), ({"state": 0, "data": {}}, False),
                                       ({"state": 1, "data": {"data": []}}, False), ({"data": {"data": []}}, False),
                                       ({"state": 0, "data": {"data": []}}, True)])
def test_the_delete_reads_plans_strictly(reply, ok):
    async def request(cmd):
        return reply
    read = main._strict_plans(SimpleNamespace(request=request))
    if ok:
        assert asyncio.run(read()) == []
    else:
        with pytest.raises(ValueError):
            asyncio.run(read())
