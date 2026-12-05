"""ADR 0017: a plan or settings write needs the robot on its charger, as a Map Studio write, a restore and a Wi-Fi
change already did. The routes' gate (`main._pathway_write_block`) with synthetic state; the writer's own check
(`Ops.write_hold`) is in tests/test_phase2.py."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import main
from tests.test_plans import PLANS, PlanRobot, _writer

DOCKED = {"charging": 2}
OFF_THE_CHARGER = [{"charging": 0},        # idle, out in the yard
                   {},                     # no charging state reported yet
                   {"charging": None}]
MAP = {"areas": [{"id": 11, "name": "Back lawn", "labels": [3]}],
       "pathways": [{"id": 52, "name": "Side path"}], "deadends": [{"id": 60, "name": "Shed corner"}]}
# Every route that writes a plan or a feature's settings.
WRITES = {
    "a new plan": lambda req: main.create_plan(req, {"name": "Front", "areaIds": [11]}),
    "a changed plan": lambda req: main.update_plan(req, 1, {"name": "Mow All", "areaIds": [11]}),
    "a deleted plan": lambda req: main.remove_plan(req, 2),
    "an area's settings": lambda req: main.put_area_settings(req, 11, {"changes": {"edge_circles": 3}}),
    "a pathway's settings": lambda req: main.put_pathway_settings(req, 52, {"changes": {"plan_speed": 0.6}}),
    "a dead end's settings": lambda req: main.put_deadend_settings(req, 60, {"changes": {"plan_speed": 0.6}}),
}


class Rec:
    """What the plan and settings routes read from the recorder. Idle, with fresh data; `t` is the robot's state."""

    def __init__(self, store, robot, t):
        self.store, self.robot, self.t = store, robot, t
        self.snapshot_at, self.run_id = time.time(), None
        self.map_raw, self.plans = MAP, PLANS

    def plan_active(self):
        return False

    async def reload_plans(self):
        return await self.robot.read_plans()


def _request(tmp_path, t):
    """A request whose every other write gate is open: map writing on, the link up, no start settling."""
    robot = PlanRobot()
    store, writer = _writer(robot, tmp_path)
    store.set_setting("map_write_enabled", True)
    ops = SimpleNamespace(link=SimpleNamespace(why_no_writes=lambda: None), map_writer=writer,
                          controller=SimpleNamespace(start_settling=lambda: None),
                          scheduler=SimpleNamespace(windows=lambda: []))
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=Rec(store, robot, t), ops=ops, store=store)))
    return req, robot


def test_a_docked_idle_robot_passes_the_gate_and_takes_the_write(tmp_path):
    req, robot = _request(tmp_path, DOCKED)
    assert main._pathway_write_block(req) is None
    assert asyncio.run(main.plans(req))["blocked"] is None
    assert asyncio.run(WRITES["a new plan"](req))["ok"]
    assert [cmd for cmd, _ in robot.sent] == ["save_plan"]


@pytest.mark.parametrize("t", OFF_THE_CHARGER, ids=["idle in the yard", "no state", "state null"])
def test_an_idle_robot_off_its_charger_or_of_unknown_state_is_refused(tmp_path, t):
    req, _ = _request(tmp_path, t)
    assert main._pathway_write_block(req) == "the robot must be on its charger"
    assert asyncio.run(main.plans(req))["blocked"] == "the robot must be on its charger"       # the editor says why


@pytest.mark.parametrize("t", OFF_THE_CHARGER, ids=["idle in the yard", "no state", "state null"])
@pytest.mark.parametrize("write", WRITES)
def test_every_plan_and_settings_write_refuses_a_robot_off_its_charger(tmp_path, write, t):
    req, robot = _request(tmp_path, t)
    with pytest.raises(HTTPException) as e:
        asyncio.run(WRITES[write](req))
    assert e.value.status_code == 409 and e.value.detail == "the robot must be on its charger"
    assert robot.sent == []


def test_a_robot_that_leaves_its_charger_before_the_write_holds_the_lock_gets_nothing(tmp_path):
    req, robot = _request(tmp_path, DOCKED)

    def leaves():       # the last thing the route's gate asks: it passes, and the robot is off by the write's own ask
        req.app.state.rec.t = {"charging": 0}
    req.app.state.ops.controller.start_settling = leaves
    with pytest.raises(HTTPException) as e:
        asyncio.run(WRITES["a new plan"](req))
    assert e.value.status_code == 409 and e.value.detail == "the robot must be on its charger"
    assert robot.sent == []


def test_a_mowing_robot_is_told_about_the_plan_not_the_charger(tmp_path):
    req, _ = _request(tmp_path, {"charging": 0})
    req.app.state.rec.plan_active = lambda: True
    assert "a plan is running" in main._pathway_write_block(req)


def test_a_backup_sent_first_does_not_clear_a_write_in_the_same_hold(tmp_path):
    """The writer asks once per hold of its lock. Bookkeeping is asked less (it may go off the charger), so it must
    not answer for a write sent after it."""
    from app import mapwrite as mw
    from tests import test_mapwrite as tm
    from tests.test_mapstudio import sample_map
    robot = tm.FakeRobot(sample_map())
    _, w = tm.writer(robot, tmp_path)
    w.start_block = lambda cmd: None if cmd in mw.BOOKKEEPING else "the robot must be on its charger; nothing was sent"

    async def backup_then_write():
        async with w.lock:
            await w._send(mw.BACKUP_CMD, {})
            await w._send("del_nogozone", {"id": 45})
    with pytest.raises(mw.WriteRefused, match="charger"):
        asyncio.run(backup_then_write())
    assert [cmd for cmd, _ in robot.sent] == [mw.BACKUP_CMD]
