"""The emergency stop (#236): read from BodyMsg.body_stop_button_state (docs/dev/robot-states.md, a static read of the
app), shown, and a start check; and the panel has no way to send the unlock. All synthetic."""
import math
import time
from pathlib import Path

import pytest

from app import control, mapwrite, telemetry, why
from app.commands import COMPUTE_ONLY, READ_ONLY_COMMANDS, ReadOnlyViolation, check_command, check_read_only
from app.link import NoRoute, RobotLink
from tests.test_phase2 import FakeCloud, _ops, good_ctx, make_controller, run

ROOT = Path(__file__).resolve().parent.parent
NEVER = ("emergency_unlock", "push_rod_cmd")      # what the app sends around a stop, and the panel never does
SNOW, MOWER = 1, 3
PRESSED, LOCKED = 1, 3


def body(state) -> dict:
    return {"BodyMsg": {"body_stop_button_state": state}}


# -- reading it ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value, label", [(0, "off"), (1, "pressed"), (3, "locked"), (0.0, "off"), (2, "unknown"),
                                          (-1, "unknown"), (None, "unknown"), (True, "unknown"), (False, "unknown"),
                                          ("3", "unknown"), (3.5, "unknown"), (math.nan, "unknown"), ([], "unknown")])
def test_only_0_1_and_3_have_a_meaning_and_nothing_else_reads_as_off(value, label):
    assert telemetry.stop_button(value) == label


def test_the_recorder_keeps_the_stop_from_the_last_message_that_carried_it(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    r = o.rec
    assert r.stop_button is None and r.status()["robot"]["stop_button"] == {"state": None, "label": "unknown",
                                                                             "fix": None}
    now = time.time()
    r._ingest({**body(LOCKED), "BatteryMSG": {"capacity": 80}}, now - 10, full=True)
    assert (r.stop_button, r.stop_at) == (LOCKED, now - 10)
    sb = r.status()["robot"]["stop_button"]
    assert sb["state"] == LOCKED and sb["label"] == "locked" and "Yarbo app" in sb["fix"]
    r._ingest({"BatteryMSG": {"capacity": 79}}, now - 5, full=False)     # a message without it changes nothing
    assert (r.stop_button, r.stop_at) == (LOCKED, now - 10)
    r._ingest(body(0), now - 4, full=False)
    assert r.status()["robot"]["stop_button"]["label"] == "off"
    r._ingest(body("0"), now - 3, full=False)                             # not a whole number: no value, never off
    assert r.stop_button is None and r.status()["robot"]["stop_button"]["label"] == "unknown"
    r._ingest({"BodyMsg": {}}, now - 2, full=False)                       # the block without the field: no report
    assert r.stop_button is None
    r._ingest(body(2), now - 1, full=False)                               # a value without a meaning stays itself
    assert r.status()["robot"]["stop_button"] == {"state": 2, "label": "unknown", "fix": None}


def test_an_old_report_is_unknown_not_off(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    o.rec._ingest(body(0), time.time() - control.ONLINE_S - 1, full=True)
    assert o.rec.status()["robot"]["stop_button"]["label"] == "unknown"
    ctx = run(o.context({}))
    assert ctx["stop_button"] == 0 and ctx["stop_age_s"] > control.ONLINE_S
    assert control.stop_check(ctx, strict=True)[0] is None


def test_the_start_checks_get_the_stop_and_the_age_of_the_message_that_carried_it(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    ctx = run(o.context({}))
    assert ctx["stop_button"] is None and ctx["stop_age_s"] is None
    o.rec._ingest(body(PRESSED), time.time() - 30, full=True)
    ctx = run(o.context({}))
    assert ctx["stop_button"] == PRESSED and 29 <= ctx["stop_age_s"] <= 40


def test_the_demo_robot_reports_the_stop_off():
    from app.demo_robot import DemoRobot
    now = time.time()
    snap = DemoRobot(now).snapshot(now, full=False)
    assert telemetry.stop_button(telemetry.get(snap, telemetry.STOP_BUTTON_PATH)) == "off"


# -- the start check -------------------------------------------------------------------------------------------------
def _check(cmd, actor, head, stop, age=5.0, **over):
    ctx = good_ctx(head_type=head, head_age_s=5.0, stop_button=stop, stop_age_s=age, **over)
    if head == SNOW:
        ctx["area_labels"] = {}
        ctx.setdefault("air_temp_c", -3.0)            # warm enough for snow (ADR 0016)
    checks = control.check(cmd, {"plan_id": 1} if cmd == "start_plan" else {}, ctx, dict(control.GATE_DEFAULTS), actor)
    found = [c for c in checks if c["name"] == "Emergency stop off"]
    return (found[0] if found else None), control.verdict(checks, override=True)


@pytest.mark.parametrize("head", [SNOW, MOWER])
@pytest.mark.parametrize("actor", ["user", "scheduler", "mcp", "token"])
@pytest.mark.parametrize("stop", [PRESSED, LOCKED])
def test_a_stop_that_is_on_refuses_a_start_from_anyone_with_any_head_and_no_override(head, actor, stop):
    c, (ok, reason) = _check("start_plan", actor, head, stop)
    assert c["ok"] is False and c["hard"] is True
    assert not ok and "Emergency stop off" in reason
    assert ("pull the stop button" if stop == PRESSED else "unlock it in the Yarbo app") in c["detail"]


@pytest.mark.parametrize("head", [SNOW, MOWER])
@pytest.mark.parametrize("actor", ["user", "scheduler", "mcp", "token"])
def test_a_stop_that_is_off_passes(head, actor):
    c, (ok, _) = _check("start_plan", actor, head, 0)
    assert c["ok"] is True and c["detail"] == "off"
    assert ok


# stop=0.0: the recorder turns a whole-number float into an int (test_a_whole_number_float_reaches_the_check_as_an_int)
# and hands the check ints only, so a float that reaches the check came some other way: not known, never off.
UNKNOWN = [dict(stop=None, age=None), dict(stop=0, age=control.ONLINE_S + 1), dict(stop=0, age=-1.0),
           dict(stop=2, age=5.0), dict(stop=True, age=5.0), dict(stop=0, age=True), dict(stop=0.0, age=5.0)]


@pytest.mark.parametrize("head", [SNOW, MOWER])
@pytest.mark.parametrize("actor", ["scheduler", "mcp", "token"])
@pytest.mark.parametrize("unknown", UNKNOWN)
def test_an_unknown_stop_blocks_a_start_nobody_is_watching(head, actor, unknown):
    c, (ok, reason) = _check("start_plan", actor, head, **unknown)
    assert c["ok"] is None and c["hard"] is True and c["detail"].startswith("unknown")
    assert not ok and "Emergency stop off" in reason


@pytest.mark.parametrize("head", [SNOW, MOWER])
@pytest.mark.parametrize("unknown", UNKNOWN)
def test_an_unknown_stop_is_listed_for_a_person(head, unknown):
    c, (ok, _) = _check("start_plan", "user", head, **unknown)
    assert c["ok"] is None and c["hard"] is False
    assert ok


def test_a_whole_number_float_reaches_the_check_as_an_int(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    o.rec._ingest(body(0.0), time.time() - 5, full=True)
    ctx = run(o.context({}))
    assert type(ctx["stop_button"]) is int and control.stop_check(ctx, strict=True) == (True, "off", True)


# -- the scheduler's windows -----------------------------------------------------------------------------------------
def _window_ops(tmp_path, ctx):
    from app import ops as ops_mod
    from app.store import Store
    o = ops_mod.Ops.__new__(ops_mod.Ops)
    o.store = Store(str(tmp_path))

    async def context(args):
        return ctx

    o.context = context
    return o


@pytest.mark.parametrize("unknown", UNKNOWN)
def test_an_auto_start_window_is_refused_while_the_stop_is_not_known(tmp_path, unknown):
    o = _window_ops(tmp_path, good_ctx(stop_button=unknown["stop"], stop_age_s=unknown["age"]))
    ok, checks, reason = run(o._evaluate_window({"plan_id": 1, "auto_start": True}))
    c = next(c for c in checks if c["name"] == "Emergency stop off")
    assert not ok and c["ok"] is None and c["hard"] is True and "Emergency stop off" in reason
    store, cloud, ctl = make_controller(tmp_path / "c", ctx=good_ctx(stop_button=unknown["stop"],
                                                                     stop_age_s=unknown["age"]), enabled=True)
    r = run(ctl.send("start_plan", {"plan_id": 1}, actor="scheduler"))     # the auto start's own send
    assert not r["sent"] and "Emergency stop off" in r["refused"] and cloud.sent == []


@pytest.mark.parametrize("unknown", UNKNOWN)
def test_a_window_that_asks_first_still_asks_while_the_stop_is_not_known(tmp_path, unknown):
    """The confirmation lists it; the person who confirms starts as "user", for whom it is listed, not blocking."""
    ctx = good_ctx(stop_button=unknown["stop"], stop_age_s=unknown["age"])
    ok, checks, _ = run(_window_ops(tmp_path, ctx)._evaluate_window({"plan_id": 1}))
    c = next(c for c in checks if c["name"] == "Emergency stop off")
    assert ok and c["ok"] is None and c["hard"] is False
    store, cloud, ctl = make_controller(tmp_path / "c", ctx=ctx, enabled=True)
    r = run(ctl.send("start_plan", {"plan_id": 1}, actor="user", wait="background"))
    assert r["sent"]


@pytest.mark.parametrize("auto_start", [False, True])
@pytest.mark.parametrize("stop", [PRESSED, LOCKED])
def test_a_stop_that_is_on_refuses_every_window(tmp_path, auto_start, stop):
    o = _window_ops(tmp_path, good_ctx(stop_button=stop, stop_age_s=5.0))
    ok, checks, reason = run(o._evaluate_window({"plan_id": 1, "auto_start": auto_start}))
    c = next(c for c in checks if c["name"] == "Emergency stop off")
    assert not ok and c["ok"] is False and c["hard"] is True and "Emergency stop off" in reason


@pytest.mark.parametrize("head", [SNOW, MOWER])
def test_a_stop_that_is_on_refuses_a_resume(head):
    for actor in ("user", "guard", "mcp", "token"):
        c, (ok, _) = _check("resume", actor, head, LOCKED)
        assert c["ok"] is False and not ok, actor


@pytest.mark.parametrize("head", [SNOW, MOWER])
def test_an_unknown_stop_blocks_a_guards_or_an_assistants_resume_not_a_persons(head):
    for actor in ("guard", "mcp", "token"):
        c, (ok, _) = _check("resume", actor, head, None, None)
        assert c["ok"] is None and c["hard"] and not ok, actor
    c, (ok, _) = _check("resume", "user", head, None, None)
    assert c["ok"] is None and not c["hard"] and ok


@pytest.mark.parametrize("cmd", ["pause", "stop", "cmd_recharge"])
def test_pause_stop_and_dock_never_wait_for_the_stop(cmd):
    c, (ok, _) = _check(cmd, "user", MOWER, LOCKED, running=True)
    assert c is None and ok


def test_the_reason_says_how_to_clear_it_and_unknown_says_cannot_tell():
    on = {"name": "Emergency stop off", "ok": False, "hard": True, "detail": "locked: ..."}
    r = why.from_checks([on])[0]
    assert r["code"] == "estop_on" and r["severity"] == "block"
    assert "stop button" in r["fix"] and "Yarbo app" in r["fix"]
    r = why.from_checks([{**on, "ok": None, "detail": "unknown"}])[0]
    assert r["title"].startswith("Cannot tell") and "report" in r["fix"]


def test_a_refused_start_sends_nothing(tmp_path):
    store, cloud, c = make_controller(tmp_path, ctx=good_ctx(stop_button=LOCKED, stop_age_s=5.0), enabled=True)
    r = run(c.send("start_plan", {"plan_id": 1}))
    assert not r["sent"] and "Emergency stop off" in r["refused"] and cloud.sent == []


# -- never the unlock, never the push rod ----------------------------------------------------------------------------
# The app sends emergency_unlock on a person's tap and push_rod_cmd stop when the stop comes on (robot-states.md);
# the panel sends neither.
@pytest.mark.parametrize("cmd", NEVER)
def test_neither_is_in_any_list_of_what_may_be_sent(cmd):
    for name, cmds in [("control.CATALOGUE", control.CATALOGUE), ("READ_ONLY_COMMANDS", READ_ONLY_COMMANDS),
                       ("COMPUTE_ONLY", COMPUTE_ONLY), ("mapwrite.WRITE_COMMANDS", mapwrite.WRITE_COMMANDS),
                       ("mapwrite.BOOKKEEPING", mapwrite.BOOKKEEPING)]:
        assert cmd not in cmds, f"{cmd} must never be in {name} (#236)"
    with pytest.raises(ReadOnlyViolation):
        check_command(cmd)
    with pytest.raises(ReadOnlyViolation):
        check_read_only(cmd)


@pytest.mark.parametrize("cmd", NEVER)
def test_no_code_names_either(cmd):
    """Not in the server, the pages or the MCP server: nothing there can even build the request."""
    files = [*(ROOT / "app").rglob("*.py"), *(ROOT / "web").glob("*.js"), *(ROOT / "web").glob("*.html")]
    hits = [p.relative_to(ROOT).as_posix() for p in files if cmd in p.read_text(encoding="utf-8")]
    assert not hits, f"{hits} name {cmd}: the panel never sends it (#236)"


@pytest.mark.parametrize("cmd", NEVER)
@pytest.mark.parametrize("actor", ["user", "scheduler", "guard", "mcp", "token"])
def test_the_controller_refuses_either_from_anyone(tmp_path, cmd, actor):
    store, cloud, c = make_controller(tmp_path, enabled=True)
    r = run(c.send(cmd, {"confirm": 1}, actor=actor))
    assert not r["sent"] and cloud.sent == []


@pytest.mark.parametrize("cmd", NEVER)
def test_the_link_refuses_either_by_every_door(cmd):
    cloud = FakeCloud()
    link = RobotLink(None, cloud, None)
    for send in (link.command, link.write_command, link.read):
        with pytest.raises((ReadOnlyViolation, NoRoute)):
            send(cmd, {"confirm": 1})
    assert cloud.sent == []
