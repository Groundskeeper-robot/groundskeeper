"""One start per press: a confirmed pending start is claimed before it is sent, and no start or resume goes while one
this panel just sent has not shown in the robot's state yet (control.check "No start just sent")."""
import asyncio
from types import SimpleNamespace

import pytest

from app import control, scheduler
from app.ops import Ops
from tests.fakelink import FakeLink
from tests.test_phase2 import good_ctx, make_controller, run


def pending_ops(tmp_path, ctx=None):
    store, cloud, c = make_controller(tmp_path, ctx=ctx, enabled=True)
    c._state = lambda: {"planning": 0, "planning_paused": 0}       # the robot has not shown the plan yet

    async def slow_context(args):          # the checks take a moment (Frigate, Home Assistant): a second press lands
        await asyncio.sleep(0.02)
        return ctx or good_ctx()           # ...and the context says nothing of the start the first press sent
    c._context = slow_context
    s = scheduler.Scheduler(store)
    store.set_setting("schedule_pending", {"window_id": "w1", "date": "2026-10-06", "plan_id": 1, "plan": "Mow All",
                                           "created": 9e12})
    return SimpleNamespace(scheduler=s, controller=c, store=store, confirming=None), cloud


def test_two_confirms_at_once_send_exactly_one_start(tmp_path):
    ops, cloud = pending_ops(tmp_path)

    async def both():
        return await asyncio.gather(Ops.confirm_pending(ops), Ops.confirm_pending(ops))
    a, b = run(both())
    assert [cmd for cmd, _ in cloud.sent] == ["start_plan"]
    sent, refused = (a, b) if a.get("sent") else (b, a)
    assert sent["sent"] and refused.get("ok") is False and "already being started" in refused["error"]
    assert ops.scheduler.pending() is None and ops.confirming is None


def test_a_confirm_after_the_first_finds_nothing_waiting(tmp_path):
    ops, cloud = pending_ops(tmp_path)
    assert run(Ops.confirm_pending(ops))["sent"]
    again = run(Ops.confirm_pending(ops))
    assert again == {"ok": False, "error": "nothing is waiting for confirmation"}
    assert len(cloud.sent) == 1


def test_a_refused_confirm_keeps_its_claim_and_never_sends(tmp_path):
    """The claim is not handed back: the window is logged as failed and nothing goes out, then or later."""
    ops, cloud = pending_ops(tmp_path, ctx=good_ctx(battery=5))
    r = run(Ops.confirm_pending(ops))
    assert not r["sent"] and cloud.sent == []
    assert ops.scheduler.pending() is None
    assert ops.store.schedule_outcome("w1", "2026-10-06") == "failed"
    assert run(Ops.confirm_pending(ops))["error"] == "nothing is waiting for confirmation" and cloud.sent == []


@pytest.mark.parametrize("first", [("start_plan", {"plan_id": 1}), ("resume", {})])
@pytest.mark.parametrize("second", [("start_plan", {"plan_id": 1}), ("resume", {})])
@pytest.mark.parametrize("actor", ["user", "scheduler", "guard", "mcp", "token"])
def test_no_start_or_resume_while_one_is_settling(tmp_path, first, second, actor):
    store, cloud, c = make_controller(tmp_path, enabled=True)
    c._state = lambda: {"planning": 0, "planning_paused": 0}
    assert run(c.send(*first, wait=False))["sent"]
    r = run(c.send(*second, actor=actor, wait=False))
    assert not r["sent"] and len(cloud.sent) == 1
    held = [x for x in r["checks"] if x["name"] == "No start just sent"]
    assert held and held[0]["ok"] is False and held[0]["hard"] and "try again in a moment" in held[0]["detail"]
    assert any(w["code"] == "start_settling" for w in r["why"])
    # Not even with the override a person may use for a soft check.
    assert not run(c.send(*second, actor="user", override=True, wait=False))["sent"] and len(cloud.sent) == 1


@pytest.mark.parametrize("cmd", ["stop", "pause", "cmd_recharge"])
def test_stop_pause_and_dock_still_go_while_a_start_is_settling(tmp_path, cmd):
    store, cloud, c = make_controller(tmp_path, ctx=good_ctx(running=True), enabled=True)
    c._state = lambda: {"planning": 0, "planning_paused": 0}
    c.start_out = {"cmd": "start_plan", "at": control.time.time()}
    assert c.start_showing()
    r = run(c.send(cmd, wait=False))
    assert r["sent"] and cloud.sent == [(cmd, r["payload"])]


def test_a_start_goes_once_the_robot_shows_the_last_one_and_the_run_has_ended(tmp_path):
    state = {"planning": 0, "planning_paused": 0}
    store, cloud, c = make_controller(tmp_path, enabled=True)
    c._state = lambda: state
    assert run(c.send("start_plan", {"plan_id": 1}, wait=False))["sent"]
    state.update(planning=1)                       # shown: the hold ends and the plan checks take over
    assert run(c.send("start_plan", {"plan_id": 1}, wait=False))["sent"]


def test_the_preview_lists_the_settling_hold(tmp_path):
    store, cloud, c = make_controller(tmp_path, enabled=True)
    c._state = lambda: {"planning": 0, "planning_paused": 0}
    c.start_out = {"cmd": "resume", "at": control.time.time()}
    p = run(c.preview("start_plan", {"plan_id": 1}))
    assert not p["would_send"] and any(w["code"] == "start_settling" for w in p["why"])


async def _until(cond, limit=2.0):
    end = asyncio.get_running_loop().time() + limit
    while not cond():
        assert asyncio.get_running_loop().time() < end, "timed out"
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("wait", ["background", True])
def test_a_resume_goes_after_the_start_was_confirmed_running_and_the_robot_paused(tmp_path, wait):
    """Shown running, then paused (by the robot or the app) well inside LATE_WATCH_S: a Resume is not held, though
    nothing asked start_showing while the plan was running. The confirmation itself ended the hold."""
    state = {"planning": 0, "planning_paused": 0}
    store, cloud, c = make_controller(tmp_path, enabled=True)
    c._state, c.poll_s = (lambda: state), 0.01

    async def go():
        async def show_running():
            await asyncio.sleep(0.05)
            state.update(planning=1)
        shown = asyncio.create_task(show_running())
        r = await c.send("start_plan", {"plan_id": 1}, wait=wait)
        assert r["sent"]
        await _until(lambda: c.start_out is None)
        await shown
        state.update(planning_paused=1)              # paused: the start's own test no longer passes
        return await c.send("resume", wait=False)
    r = run(go())
    assert r["sent"], r.get("refused")
    assert [cmd for cmd, _ in cloud.sent] == ["start_plan", "resume"]


def test_an_older_starts_confirmation_leaves_a_newer_starts_hold(tmp_path):
    state = {"planning": 0, "planning_paused": 0}
    store, cloud, c = make_controller(tmp_path, enabled=True)
    c._state, c.poll_s = (lambda: state), 0.01

    async def go():
        assert (await c.send("start_plan", {"plan_id": 1}, wait="background"))["sent"]
        c.start_out["at"] -= control.LATE_WATCH_S       # the first start's hold has run out; its watcher still looks
        assert (await c.send("resume", wait=False))["sent"]
        newer = c.start_out
        assert newer["cmd"] == "resume"
        state.update(planning=1)                         # the first start's watcher confirms it now
        await _until(lambda: all(t.done() for t in c._tasks))
        return newer
    newer = run(go())
    assert c.start_out is newer


@pytest.mark.parametrize("wait", ["background", True])
@pytest.mark.parametrize("cmd,args", [("start_plan", {"plan_id": 1}), ("resume", {})])
def test_a_start_the_robot_refused_holds_nothing(tmp_path, wait, cmd, args):
    """The robot's reply says no (state not 0): it is not starting, so the next start or resume is not held for
    LATE_WATCH_S."""
    store, cloud, c = make_controller(tmp_path, enabled=True, reply={"topic": cmd, "state": -1, "msg": "refused"})
    c._state, c.poll_s = (lambda: {"planning": 0, "planning_paused": 0}), 0.01

    async def go():
        r = await c.send(cmd, args, wait=wait)
        assert r["sent"]
        await _until(lambda: all(t.done() for t in c._tasks))
        return r
    run(go())
    assert c.start_out is None and c.start_showing() is None
    again = run(c.send("start_plan", {"plan_id": 1}, wait=False))
    assert again["sent"], again.get("refused")


class _BrokenLink:
    """A send that fails part-way: whether anything reached the robot is unknown."""
    state = "connected"

    def command(self, cmd, payload):
        raise ConnectionError("lost part-way through")


def test_a_start_whose_send_failed_part_way_still_holds(tmp_path):
    store, cloud, c = make_controller(tmp_path, enabled=True)
    c._state = lambda: {"planning": 0, "planning_paused": 0}
    c.link = _BrokenLink()
    r = run(c.send("start_plan", {"plan_id": 1}, wait=True))
    assert not r["sent"] and "lost part-way" in r["error"]
    assert c.start_out and c.start_showing()
    c.link = FakeLink(cloud)                        # the route is back: the hold, not the link, refuses the next one
    held = run(c.send("resume", wait=False))
    assert not held["sent"] and any(x["name"] == "No start just sent" for x in held["checks"]) and cloud.sent == []
