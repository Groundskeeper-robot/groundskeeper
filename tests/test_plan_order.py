"""Plan order (sort_plan; ADR 0033, #325) and the half-made new plan (audit Q9): every plan id in the new order, as
the app sends it, read back, a different order reported and nothing sent back; a new plan the robot lists in another
shape offered for removal, never removed on its own. Synthetic plans; a fake robot."""
import asyncio
import copy

import pytest

from app import auth, control
from app import mapwrite as mw
from tests.test_plans import AREAS, PLANS, PlanRobot, _writer

THREE = PLANS + [{"areaIds": [11], "enable_self_order": True, "id": 3, "name": "Front"}]


class SortRobot(PlanRobot):
    """sort_plan reorders by the ids it gets. state: its reply state; ignore: answers OK but keeps the order."""

    def __init__(self, plans=THREE, state=0, ignore=False):
        super().__init__(plans)
        self.state, self.ignore = state, ignore

    def publish(self, cmd, payload):
        if cmd != "sort_plan":
            return super().publish(cmd, payload)
        self.sent.append((cmd, copy.deepcopy(payload)))
        if self.state == 0 and not self.ignore:
            by = {p["id"]: p for p in self.plans}
            self.plans = [by[i] for i in payload["ids"]]
        for fut in self.pending.pop(cmd, []):
            fut.set_result({"state": self.state, "msg": "failed to sort plan" if self.state else "", "data": ""})


def sort(robot, tmp_path, ids, expect=(1, 2, 3), check=None):
    store, w = _writer(robot, tmp_path)
    return store, asyncio.run(mw.sort_plans(w, robot.read_plans, ids, list(expect) if expect else None, check=check))


def test_every_plan_id_goes_in_the_new_order_and_is_read_back(tmp_path):
    robot = SortRobot()
    store, r = sort(robot, tmp_path, [3, 1, 2])
    assert r["ok"] and robot.sent == [("sort_plan", {"ids": [3, 1, 2]})]
    assert [p["id"] for p in r["plans"]] == [3, 1, 2]
    assert store.versions(mw.PLANS_VERSION) and any(e["kind"] == "plan_sorted" for e in store.events(10))


def test_the_same_order_sends_nothing(tmp_path):
    robot = SortRobot()
    _, r = sort(robot, tmp_path, [1, 2, 3])
    assert r["ok"] and r["unchanged"] and robot.sent == []


@pytest.mark.parametrize("ids", [[3, 1], [3, 1, 2, 4], [1, 1, 2], [3, 1, "2"], "3,1,2", [True, 2, 3]])
def test_anything_but_every_plan_once_is_refused_before_it_goes(tmp_path, ids):
    robot = SortRobot()
    with pytest.raises(ValueError):
        sort(robot, tmp_path, ids)
    assert robot.sent == []


def test_a_list_that_changed_since_the_page_read_it_sends_nothing(tmp_path):
    robot = SortRobot()
    with pytest.raises(mw.WriteRefused, match="changed"):
        sort(robot, tmp_path, [3, 1, 2], expect=(2, 1, 3))
    assert robot.sent == []


def test_a_refusal_from_the_robot_changes_nothing(tmp_path):
    robot = SortRobot(state=-1)
    _, r = sort(robot, tmp_path, [3, 1, 2])
    assert not r["ok"] and "refused" in r["error"] and [p["id"] for p in r["plans"]] == [1, 2, 3]
    assert len(robot.sent) == 1


def test_another_order_read_back_is_reported_and_nothing_is_sent_back(tmp_path):
    robot = SortRobot(ignore=True)
    store, r = sort(robot, tmp_path, [3, 1, 2])
    assert not r["ok"] and "another order" in r["error"] and len(robot.sent) == 1
    assert [p["id"] for p in r["plans"]] == [1, 2, 3]


def test_the_gate_is_asked_under_the_lock(tmp_path):
    robot = SortRobot()
    with pytest.raises(mw.WriteRefused, match="switched off"):
        sort(robot, tmp_path, [3, 1, 2], check=lambda: "map writing is switched off")
    assert robot.sent == []


def test_it_is_a_map_write_marked_untested_and_closed_to_tokens():
    assert "sort_plan" in mw.WRITE_COMMANDS and "sort_plan" in control.UNPROVED
    assert "sort_plan" not in control.CATALOGUE
    assert ("PUT", "/api/plans-order") not in auth.TOKEN_WRITES


# -- a half-made new plan ---------------------------------------------------------------------------------------------
def test_a_new_plan_listed_in_another_shape_is_offered_never_removed(tmp_path):
    robot = PlanRobot(mangle=True)
    _, w = _writer(robot, tmp_path)
    r = asyncio.run(mw.write_plan(w, robot.read_plans, AREAS, {"name": "Half", "areaIds": [11, 34]}))
    assert not r["ok"] and r["half_made"]["id"] == 3 and r["half_made"]["areaIds"] == [11]
    assert [c for c, _ in robot.sent] == ["save_plan"]                      # nothing deleted by the panel itself
    assert any(p["id"] == 3 for p in robot.plans)


def test_a_new_plan_not_listed_at_all_is_no_half_made_plan(tmp_path):
    robot = PlanRobot(drop=True)
    _, w = _writer(robot, tmp_path)
    r = asyncio.run(mw.write_plan(w, robot.read_plans, AREAS, {"name": "Gone", "areaIds": [11]}))
    assert not r["ok"] and "half_made" not in r


# -- the route: PUT /api/plans-order ----------------------------------------------------------------------------------
@pytest.fixture
def order_route(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from app import main
    from app.store import Store
    monkeypatch.setenv("PANEL_AUTH", "off")
    calls, gate = [], {"why": None, "actor": "user"}

    async def fake_sort(writer, read_plans, ids, expect, check=None):
        calls.append((ids, expect))
        return {"ok": True}
    monkeypatch.setattr(main.mapwrite, "sort_plans", fake_sort)
    monkeypatch.setattr(main, "_pathway_write_block", lambda request: gate["why"])
    monkeypatch.setattr(main, "_actor", lambda request: gate["actor"])
    old = {k: getattr(main.app.state, k, None) for k in ("auth", "rec", "ops")}
    main.app.state.auth = auth.Auth(Store(str(tmp_path)))
    main.app.state.rec = SimpleNamespace(reload_plans=None)
    main.app.state.ops = SimpleNamespace(map_writer=None)
    yield SimpleNamespace(c=TestClient(main.app, base_url="http://panel.test"), calls=calls, gate=gate)
    for k, v in old.items():
        setattr(main.app.state, k, v)


def test_the_order_route_sorts_for_a_person(order_route):
    assert order_route.c.put("/api/plans-order", json={"ids": [2, 1], "expect": [1, 2]}).json() == {"ok": True}
    assert order_route.calls == [([2, 1], [1, 2])]


def test_the_order_route_refuses_the_gate_anyone_but_a_person_and_a_bad_expect(order_route):
    body = {"ids": [2, 1], "expect": [1, 2]}
    order_route.gate["why"] = "a plan is open"
    assert order_route.c.put("/api/plans-order", json=body).status_code == 409
    order_route.gate["why"] = None
    for actor in ("token", "mcp", "scheduler"):
        order_route.gate["actor"] = actor
        assert order_route.c.put("/api/plans-order", json=body).status_code == 403
    order_route.gate["actor"] = "user"
    for expect in ("1,2", [1, "2"], [True, 2]):
        assert order_route.c.put("/api/plans-order", json={**body, "expect": expect}).status_code == 400
    assert order_route.calls == []
