"""The Sentry Mode hold (ADR 0024): while the panel reads Sentry Mode on, it refuses every start and resume itself,
from a person, the scheduler, a guard, an assistant or an API token, with no override; Pause, Stop and Return to dock
always go. Not known (no report, a stale one, a value that is not a bool) holds everyone but a person, who sees it
listed, as for the emergency stop. Sentry Mode is read from the robot (docs/dev/protocol.md → Device settings); the
panel never switches it. All synthetic."""
import time
from types import SimpleNamespace

import pytest

from app import control, mcp_server, why
from tests.test_estop import _window_ops
from tests.test_mcp import call
from tests.test_phase2 import _ops, good_ctx, make_controller, run

SNOW, MOWER = 1, 3
ACTORS = ["user", "scheduler", "guard", "mcp", "token"]
UNATTENDED = ["scheduler", "guard", "mcp", "token"]
# Not known: none heard, a report past the Robot online limit or from the future, a value that is not a bool.
UNKNOWN = [dict(sentry=None, age=None), dict(sentry=False, age=control.ONLINE_S + 1), dict(sentry=False, age=-1.0),
           dict(sentry=1, age=5.0), dict(sentry="false", age=5.0), dict(sentry=False, age=True),
           dict(sentry=True, age=control.ONLINE_S + 1)]


def ctx_with(sentry, age=5.0, **over):
    return good_ctx(sentry=sentry, sentry_age_s=age, **over)


def _check(cmd, actor, sentry, age=5.0, head=MOWER, **over):
    ctx = ctx_with(sentry, age, head_type=head, **over)
    if head == SNOW:
        ctx["area_labels"] = {}
        ctx.setdefault("air_temp_c", -3.0)            # warm enough for snow (ADR 0016)
    checks = control.check(cmd, {"plan_id": 1} if cmd == "start_plan" else {}, ctx, dict(control.GATE_DEFAULTS), actor)
    found = [c for c in checks if c["name"] == "Sentry Mode off"]
    return (found[0] if found else None), control.verdict(checks, override=True)


# -- the check --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("cmd", ["start_plan", "resume"])
@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("head", [SNOW, MOWER])
def test_sentry_on_refuses_a_start_or_resume_from_anyone_with_any_head_and_no_override(cmd, actor, head):
    c, (ok, reason) = _check(cmd, actor, True, head=head)
    assert c == {"name": "Sentry Mode off", "ok": False, "hard": True, "detail": control.SENTRY_ON}
    assert not ok and "Sentry Mode is on: turn it off in the Yarbo app" in reason


@pytest.mark.parametrize("cmd", ["start_plan", "resume"])
@pytest.mark.parametrize("actor", ACTORS)
def test_sentry_off_passes(cmd, actor):
    c, (ok, _) = _check(cmd, actor, False)
    assert c["ok"] is True and c["detail"] == "off"
    assert ok


@pytest.mark.parametrize("cmd", ["start_plan", "resume"])
@pytest.mark.parametrize("actor", UNATTENDED)
@pytest.mark.parametrize("unknown", UNKNOWN)
def test_an_unknown_sentry_holds_a_start_or_resume_nobody_is_watching(cmd, actor, unknown):
    c, (ok, reason) = _check(cmd, actor, unknown["sentry"], unknown["age"])
    assert c["ok"] is None and c["hard"] is True and c["detail"] == "unknown"
    assert not ok and "Sentry Mode off" in reason


@pytest.mark.parametrize("cmd", ["start_plan", "resume"])
@pytest.mark.parametrize("unknown", UNKNOWN)
def test_an_unknown_sentry_is_listed_for_a_person(cmd, unknown):
    c, (ok, _) = _check(cmd, "user", unknown["sentry"], unknown["age"])
    assert c["ok"] is None and c["hard"] is False
    assert ok


def test_any_other_actor_is_held_as_strictly_as_an_unattended_one():
    for actor in ("", "robot", "metrics"):
        c, (ok, _) = _check("start_plan", actor, None, None)
        assert c["hard"] is True and not ok, actor


@pytest.mark.parametrize("cmd", ["pause", "stop", "cmd_recharge", "smart_vision_control"])
@pytest.mark.parametrize("sentry", [True, None])
def test_pause_stop_dock_and_the_cameras_never_ask_it(cmd, sentry):
    c, (ok, _) = _check(cmd, "user", sentry, running=True)
    assert c is None and ok


# -- every path to a start or resume goes through it ------------------------------------------------------------------
@pytest.mark.parametrize("cmd", ["start_plan", "resume"])
@pytest.mark.parametrize("actor", ACTORS)
def test_the_controller_sends_nothing_while_sentry_is_on(tmp_path, cmd, actor):
    """The page's buttons, the scheduler's auto start, a guard's resume, an assistant's and a token's command all
    send through Controller.send."""
    store, cloud, c = make_controller(tmp_path, ctx=ctx_with(True, running=cmd == "resume"), enabled=True)
    r = run(c.send(cmd, {"plan_id": 1} if cmd == "start_plan" else {}, actor=actor, override=True))
    assert not r["sent"] and control.SENTRY_ON in r["refused"] and cloud.sent == []
    assert any(x["code"] == "sentry_on" for x in r["why"])
    assert store.control_log()[0]["cmd"] == cmd and store.control_log()[0]["sent"] == 0      # the refusal is logged


@pytest.mark.parametrize("cmd", ["pause", "stop", "cmd_recharge"])
@pytest.mark.parametrize("actor", ["user", "guard"])
def test_pause_stop_and_dock_still_go_while_sentry_is_on(tmp_path, cmd, actor):
    store, cloud, c = make_controller(tmp_path, ctx=ctx_with(True, running=True), enabled=True)
    r = run(c.send(cmd, actor=actor, wait=False))
    assert r["sent"] and [x for x, _ in cloud.sent] == [cmd]


@pytest.mark.parametrize("auto_start", [False, True])
def test_sentry_on_refuses_every_schedule_window(tmp_path, auto_start):
    o = _window_ops(tmp_path, ctx_with(True))
    ok, checks, reason = run(o._evaluate_window({"plan_id": 1, "auto_start": auto_start}))
    c = next(c for c in checks if c["name"] == "Sentry Mode off")
    assert not ok and c["ok"] is False and "Sentry Mode off" in reason


@pytest.mark.parametrize("unknown", UNKNOWN)
def test_an_auto_start_window_is_refused_while_sentry_is_not_known(tmp_path, unknown):
    ctx = ctx_with(unknown["sentry"], unknown["age"])
    ok, checks, reason = run(_window_ops(tmp_path, ctx)._evaluate_window({"plan_id": 1, "auto_start": True}))
    c = next(c for c in checks if c["name"] == "Sentry Mode off")
    assert not ok and c["ok"] is None and c["hard"] is True
    store, cloud, ctl = make_controller(tmp_path / "c", ctx=ctx, enabled=True)
    r = run(ctl.send("start_plan", {"plan_id": 1}, actor="scheduler"))     # the auto start's own send
    assert not r["sent"] and "Sentry Mode off" in r["refused"] and cloud.sent == []


@pytest.mark.parametrize("unknown", UNKNOWN)
def test_a_window_that_asks_first_lists_an_unknown_sentry_and_the_person_who_confirms_starts(tmp_path, unknown):
    ctx = ctx_with(unknown["sentry"], unknown["age"])
    ok, checks, _ = run(_window_ops(tmp_path, ctx)._evaluate_window({"plan_id": 1}))
    c = next(c for c in checks if c["name"] == "Sentry Mode off")
    assert ok and c["ok"] is None and c["hard"] is False
    store, cloud, ctl = make_controller(tmp_path / "c", ctx=ctx, enabled=True)
    assert run(ctl.send("start_plan", {"plan_id": 1}, actor="user", wait="background"))["sent"]


@pytest.mark.parametrize("command", ["start_plan", "resume"])
def test_an_assistants_command_is_refused_while_sentry_is_on(tmp_path, command):
    """The MCP server's robot_command sends through the controller as "mcp" (tests/test_mcp.py)."""
    store, cloud, ctl = make_controller(tmp_path, ctx=ctx_with(True, running=command == "resume"), enabled=True)
    store.set_setting(mcp_server.SWITCH, True)

    async def api(method, path, json=None, params=None, raw=False):
        return {"ok": True}

    state = SimpleNamespace(rec=SimpleNamespace(store=store), ops=SimpleNamespace(controller=ctl))
    e = SimpleNamespace(server=mcp_server.PanelMCP(api=api, state=lambda: state), store=store)
    out = call(e, "robot_command", command=command, plan_id=1 if command == "start_plan" else None, confirm=True)
    assert out["sent"] is False and control.SENTRY_ON in out["refused"] and cloud.sent == []


def test_the_start_checks_get_sentry_and_the_age_of_the_message_that_carried_it(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    ctx = run(o.context({}))
    assert ctx["sentry"] is None and ctx["sentry_age_s"] is None
    o.rec._ingest({"StateMSG": {"sentry_mode_status": True}}, time.time() - 30, full=True)
    ctx = run(o.context({}))
    assert ctx["sentry"] is True and 29 <= ctx["sentry_age_s"] <= 40
    assert control.sentry_check(ctx, strict=False)[0] is False
    o.rec._ingest({"sentry_mode_status": False}, time.time() - 1, full=False)      # DeviceMSG's own key
    assert control.sentry_check(run(o.context({})), strict=True) == (True, "off", True)


# -- the words --------------------------------------------------------------------------------------------------------
def test_the_reason_says_where_to_switch_it_off_and_what_still_works():
    on = {"name": "Sentry Mode off", "ok": False, "hard": True, "detail": control.SENTRY_ON}
    r = why.from_checks([on])[0]
    assert r["code"] == "sentry_on" and r["severity"] == "block" and r["title"] == "Sentry Mode is on"
    assert "Yarbo app" in r["fix"] and "Stop, Pause and Return to dock" in r["fix"]
    assert r["link"] == "#robot/settings/security"
    r = why.from_checks([{**on, "ok": None, "detail": "unknown"}])[0]
    assert r["title"] == "Cannot tell: sentry mode off" and "Robot → Settings → Security" in r["fix"]
