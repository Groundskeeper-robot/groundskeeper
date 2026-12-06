"""Restart the robot (#55): restart_container, the app's Restart Yarbo System (docs/dev/protocol.md → System). People
only, on the charger, no plan; while the robot is silent afterwards starts are held; when it is back the panel looks at
its charging. shutdown stays refused. Synthetic data only."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from app import control
from app.commands import ReadOnlyViolation, check_command
from app.ops import RESTART_CHARGE_CHECK_S, Ops
from app.store import Store
from tests.test_phase2 import good_ctx, make_controller, run
from tests.test_runs import FakeNotifier

R = control.RESTART


def docked(**over):
    return good_ctx(**{"on_charger": True, "plan_active": False, "restarting": False, "firmware_update": None, **over})


def failed(checks):
    return {c["name"] for c in checks if c["ok"] is not True}


def test_a_person_restarts_a_docked_idle_robot_with_an_empty_payload(tmp_path):
    reply = {"topic": R, "state": 0, "msg": "Container restarted successfully.", "data": ""}
    store, cloud, c = make_controller(tmp_path, docked(), enabled=True, reply=reply)
    r = run(c.send(R))
    assert r["sent"] and r["confirmed"] is True and r["confirm"] == "the robot replied OK"
    assert cloud.sent == [(R, {})]
    assert c.restart_at is not None and time.time() - c.restart_at < 5


@pytest.mark.parametrize("actor", ["mcp", "token", "scheduler", "guard"])
def test_only_a_person_may_restart_it(actor):
    assert failed(control.check(R, {}, docked(), control.GATE_DEFAULTS, actor)) == {"People only"}


@pytest.mark.parametrize("over, name", [
    ({"on_charger": False}, "On its charger"), ({"on_charger": None}, "On its charger"),
    ({"plan_active": True}, "No plan"), ({"plan_active": None}, "No plan"), ({"running": True}, "No plan"),
    ({"writing": True}, "No write to the robot in progress"), ({"writing": None}, "No write to the robot in progress"),
    ({"firmware_update": {"progress": 40}}, "No firmware update in progress"),
    ({"restarting": True}, "Not already restarting"),
])
def test_each_interlock_refuses_and_unknown_fails_closed(tmp_path, over, name):
    assert failed(control.check(R, {}, docked(**over), control.GATE_DEFAULTS, "user")) == {name}
    store, cloud, c = make_controller(tmp_path, docked(**over), enabled=True)
    r = run(c.send(R))
    assert not r["sent"] and cloud.sent == [] and c.restart_at is None


def test_a_refused_restart_cannot_be_overridden(tmp_path):
    store, cloud, c = make_controller(tmp_path, docked(on_charger=False), enabled=True)
    assert not run(c.send(R, override=True))["sent"] and cloud.sent == []


def test_shutdown_stays_refused():
    assert "shutdown" not in control.CATALOGUE
    with pytest.raises(ReadOnlyViolation):
        check_command("shutdown")


@pytest.mark.parametrize("cmd, actor", [("start_plan", "user"), ("start_plan", "scheduler"), ("resume", "user"),
                                        ("resume", "guard")])
def test_starts_wait_while_the_robot_restarts(cmd, actor):
    checks = control.check(cmd, {"plan_id": 1}, good_ctx(restarting=True), control.GATE_DEFAULTS, actor)
    row = next(c for c in checks if c["name"] == "Not restarting")
    assert row["ok"] is False and row["hard"] is True
    assert "Not restarting" not in {c["name"] for c in control.check(cmd, {"plan_id": 1}, good_ctx(),
                                                                       control.GATE_DEFAULTS, actor)}


def test_the_restart_lasts_until_the_robot_is_heard_again():
    at = 1000.0
    assert control.restarting(at, at + 1, at + 5)                                   # its own reply, then silence
    assert control.restarting(at, at + 1, at + 100)
    assert not control.restarting(at, at + control.RESTART_QUIET_S + 80, at + 101)  # heard again
    assert not control.restarting(at, None, at + control.RESTART_MAX_S)             # over either way
    assert not control.restarting(None, at, at)


# -- after the restart: Ops ------------------------------------------------------------------------------------------
def _ops(tmp_path, restart_at):
    o = Ops.__new__(Ops)
    o.store, o.notifier = Store(str(tmp_path)), FakeNotifier()
    o.rec = SimpleNamespace(t={"charging": 1}, update_at=restart_at + 1, heartbeat_at=restart_at + 1)
    o.cfg = SimpleNamespace(panel_url="")
    o.controller = SimpleNamespace(restart_at=restart_at)
    o._restart = {"at": None, "back_at": None, "charge_checked": False, "silent_said": False}
    return o


def _sent(o):
    return [m[0] for m in o.notifier.msgs]


def test_back_from_a_restart_and_charging_says_only_that_it_is_back(tmp_path):
    at = time.time() - 300
    o = _ops(tmp_path, at)
    o.rec.update_at = o.rec.heartbeat_at = at + 100                 # heard again 100 s after
    asyncio.run(o._check_restart())
    assert o._restart["back_at"] == at + 100
    assert any("reporting again, 100 s after" in e["detail"] for e in o.store.events())
    o._restart["back_at"] = time.time() - RESTART_CHARGE_CHECK_S - 1
    asyncio.run(o._check_restart())
    assert o._restart["charge_checked"] and _sent(o) == []
    assert o.restart_status()["back_at"] is not None


def test_back_from_a_restart_without_charging_is_said_once(tmp_path):
    at = time.time() - 400
    o = _ops(tmp_path, at)
    o.rec.update_at = at + 100
    o.rec.t = {"charging": 0}
    asyncio.run(o._check_restart())
    o._restart["back_at"] = time.time() - RESTART_CHARGE_CHECK_S - 1
    asyncio.run(o._check_restart())
    asyncio.run(o._check_restart())
    assert _sent(o) == ["Yarbo isn't charging after its restart"]


def test_no_word_after_a_restart_is_said_once(tmp_path):
    at = time.time() - control.RESTART_MAX_S - 1
    o = _ops(tmp_path, at)
    asyncio.run(o._check_restart())
    asyncio.run(o._check_restart())
    assert _sent(o) == ["No word from Yarbo after its restart"] and o._restart["back_at"] is None
