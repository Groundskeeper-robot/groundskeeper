"""Start conditions on snow schedule windows (#156, ADR 0016): the readings, whether they are met, and what the
scheduler does with them. Synthetic weather rows only."""
import asyncio
import time
from datetime import datetime
from unittest import mock

import pytest

from mcp.server.mcpserver.exceptions import ToolError

from app import scheduler, startconds, why
from app.store import Store
from .test_auth import client, signed_in  # noqa: F401 (client is a fixture)
from .test_mcp import call, env  # noqa: F401 (env is a fixture)

T = 2_000_000_000.0           # a made-up "now"
FRESH = startconds.MEASURED_FRESH_S


def run(coro):
    return asyncio.run(coro)


def conds(*items, mode="all"):
    return {"mode": mode, "items": [{"reading": r, "value": v} for r, v in items]}


# -- validate ------------------------------------------------------------------------------------------------------

def test_no_conditions_is_none():
    assert startconds.validate(None) is None
    assert startconds.validate({"mode": "all", "items": []}) is None


@pytest.mark.parametrize("raw", [
    "2 in", [], {"mode": "most", "items": [{"reading": "depth", "value": 50}]},
    {"items": [{"reading": "drifts", "value": 50}]}, {"items": [{"reading": "depth", "value": 0}]},
    {"items": [{"reading": "depth", "value": 1001}]}, {"items": [{"reading": "depth", "value": True}]},
    {"items": [{"reading": "depth", "value": float("nan")}]}, {"items": [{"reading": "depth", "value": "50"}]},
    {"items": [{"reading": "stopped_snowing", "value": 1}]}, {"items": ["depth"]},
    {"items": [{"reading": "depth", "value": 50}] * 7},
])
def test_bad_conditions_are_refused(raw):
    with pytest.raises(ValueError):
        startconds.validate(raw)


def test_good_conditions_are_cleaned():
    out = startconds.validate({"mode": "any", "items": [{"reading": "new_snow", "value": 50},
                                                         {"reading": "snowing", "value": "ignored"}]})
    assert out == {"mode": "any", "items": [{"reading": "new_snow", "value": 50.0},
                                            {"reading": "snowing", "value": None}]}


def window(**kw):
    return {"id": "s1", "days": [1], "start": "05:00", "end": "09:00", "plan_id": 1, "head": "snow", **kw}


@pytest.mark.parametrize("head", ["mower", "any"])
def test_conditions_are_for_snow_windows_only(head):
    with pytest.raises(ValueError, match="snow windows only"):
        scheduler.validate(window(head=head, conditions=conds(("depth", 50))))


def test_repeat_needs_conditions_and_a_bool():
    with pytest.raises(ValueError, match="only on start conditions"):
        scheduler.validate(window(repeat=True))
    with pytest.raises(ValueError, match="true or false"):
        scheduler.validate(window(repeat="yes", conditions=conds(("depth", 50))))
    w = scheduler.validate(window(repeat=True, conditions=conds(("depth", 50))))
    assert w["repeat"] is True and w["conditions"]["items"][0]["value"] == 50.0


def test_an_old_window_gets_no_conditions():
    w = scheduler.validate({"id": "w1", "days": [1], "start": "09:00", "end": "10:00", "plan_id": 1})
    assert w["conditions"] is None and w["repeat"] is False


# -- readings ------------------------------------------------------------------------------------------------------

def test_nothing_known_is_all_unknown():
    assert startconds.readings([], T, None) == {"depth": None, "snowing": None, "new_snow": None,
                                                "new_snow_estimate": None, "stopped_snowing": None}


def test_depth_counts_only_while_fresh():
    assert startconds.readings([{"ts": T - 60, "snow_depth_mm": 80}], T, None)["depth"] == 80
    assert startconds.readings([{"ts": T - FRESH - 1, "snow_depth_mm": 80}], T, None)["depth"] is None


def test_depth_now_does_not_need_a_row_after_the_clear():
    # A clear that ended a minute ago and a depth read 5 minutes ago: the depth is still the depth now.
    v = startconds.readings([{"ts": T - 300, "snow_depth_mm": 10}], T, T - 60)
    assert v["depth"] == 10


def test_new_snow_is_the_rise_since_the_clear():
    rows = [{"ts": T - 5000, "snow_depth_mm": 120},          # before the clear: not counted
            {"ts": T - 3000, "snow_depth_mm": 15},           # what the clear left
            {"ts": T - 60, "snow_depth_mm": 70}]
    v = startconds.readings(rows, T, T - 3600)
    assert v["new_snow"] == 55 and v["depth"] == 70


def test_new_snow_never_goes_below_nothing_and_is_unknown_without_a_fresh_depth():
    rows = [{"ts": T - 3000, "snow_depth_mm": 40}, {"ts": T - 60, "snow_depth_mm": 30}]
    assert startconds.readings(rows, T, T - 3600)["new_snow"] == 0
    stale = [{"ts": T - 3000, "snow_depth_mm": 40}]
    assert startconds.readings(stale, T, T - 3600)["new_snow"] is None


def test_with_no_finished_clear_new_snow_counts_from_the_lookback():
    rows = [{"ts": T - startconds.LOOKBACK_S - 10, "snow_depth_mm": 0},    # too old to count
            {"ts": T - 86400, "snow_depth_mm": 20}, {"ts": T - 60, "snow_depth_mm": 50}]
    assert startconds.readings(rows, T, None)["new_snow"] == 30


def test_the_estimate_adds_up_since_the_clear_while_it_keeps_reporting():
    rows = [{"ts": T - 7200, "snow_mm": 9.0}, {"ts": T - 1800, "snow_mm": 4.0}, {"ts": T - 60, "snow_mm": 2.5}]
    assert startconds.readings(rows, T, T - 3600)["new_snow_estimate"] == 6.5
    assert startconds.readings(rows[:2], T, T - 3600)["new_snow_estimate"] is None       # stopped reporting


def test_stopped_snowing_is_minutes_since_the_last_snowing_row():
    rows = [{"ts": T - 3600, "snowing": 1}, {"ts": T - 1200, "snowing": 1}, {"ts": T - 60, "snowing": 0}]
    v = startconds.readings(rows, T, None)
    assert v["snowing"] is False and v["stopped_snowing"] == 20


def test_stopped_snowing_is_unknown_while_snowing_or_when_it_never_snowed():
    snowing = [{"ts": T - 60, "snowing": 1}]
    assert startconds.readings(snowing, T, None)["stopped_snowing"] is None
    never = [{"ts": T - 600, "snowing": 0}, {"ts": T - 60, "snowing": 0}]
    assert startconds.readings(never, T, None)["stopped_snowing"] is None
    stale = [{"ts": T - 3600, "snowing": 1}, {"ts": T - FRESH - 1, "snowing": 0}]
    v = startconds.readings(stale, T, None)
    assert v["snowing"] is None and v["stopped_snowing"] is None


def test_the_default_depth_is_never_a_reading():
    # Rows carry readings only; the drawn default lives in settings and never reaches them.
    assert startconds.readings([{"ts": T - 60, "temp_c": -3}], T, None)["depth"] is None


# -- evaluate ------------------------------------------------------------------------------------------------------

def test_all_needs_every_item_and_measured_only_needs_every_item_measured():
    c = startconds.validate(conds(("new_snow", 50), ("stopped_snowing", 30)))
    r = startconds.evaluate(c, {"new_snow": 60, "stopped_snowing": 45})
    assert r["met"] and not r["measured_only"]
    r = startconds.evaluate(c, {"new_snow": 60, "stopped_snowing": 10})
    assert not r["met"] and not r["measured_only"]
    m = startconds.evaluate(startconds.validate(conds(("new_snow", 50), ("depth", 80))), {"new_snow": 50, "depth": 90})
    assert m["met"] and m["measured_only"]


def test_any_is_measured_only_when_a_measured_item_is_met():
    c = startconds.validate(conds(("depth", 80), ("new_snow_estimate", 50), mode="any"))
    assert startconds.evaluate(c, {"depth": 90, "new_snow_estimate": None})["measured_only"]
    r = startconds.evaluate(c, {"depth": 40, "new_snow_estimate": 60})
    assert r["met"] and not r["measured_only"]


def test_unknown_is_unmet_and_snowing_needs_true():
    c = startconds.validate(conds(("depth", 1), ("snowing", None), mode="any"))
    assert not startconds.evaluate(c, {"depth": None, "snowing": None})["met"]
    assert not startconds.evaluate(c, {"depth": None, "snowing": False})["met"]
    assert startconds.evaluate(c, {"depth": None, "snowing": True})["met"]


def test_no_conditions_evaluate_to_none():
    assert startconds.evaluate(None, {}) is None


def test_the_waiting_reason_is_info_and_names_what_is_missing():
    c = startconds.evaluate(startconds.validate(conds(("new_snow", 50), ("snowing", None))),
                            {"new_snow": None, "snowing": True})
    r = why.conditions_unmet(c)
    assert r["code"] == "conditions" and r["severity"] == "info"
    assert "New snow since the last clear (measured) (unknown)" in r["detail"] and "Still snowing" not in r["detail"]


# -- the scheduler -------------------------------------------------------------------------------------------------

DAY = "2026-10-06"
NOW = datetime(2026, 10, 6, 6, 0)               # a Tuesday (weekday 1), inside 05:00-09:00


class Calls:
    def __init__(self, store, ok=True):
        self.store, self.ok = store, ok
        self.evaluated, self.pending, self.started = [], [], []

    async def evaluate(self, w):
        self.evaluated.append(w["id"])
        return self.ok, [], "ok" if self.ok else "Battery: 20%"

    async def raise_pending(self, w, checks):
        self.pending.append(w["id"])
        self.store.log_schedule(w["id"], DAY, "pending", {})

    async def auto_start(self, w):
        self.started.append(w["id"])
        self.store.log_schedule(w["id"], DAY, "started", {})


def sched(tmp_path, **kw):
    store = Store(str(tmp_path))
    s = scheduler.Scheduler(store)
    s.save_windows([window(**kw)])
    return store, s, Calls(store)


def met(measured=True):
    def check(w):
        items = [{"reading": "depth", "value": 1, "label": "x", "unit": "mm", "measured": measured, "now": 99,
                  "met": True}]
        return {"mode": "all", "met": True, "measured_only": measured, "items": items}
    return check


def unmet(w):
    return startconds.evaluate(w["conditions"], {})


def tick(s, c, conditions, now=NOW, head=1):
    run(s.tick(now, head, c.evaluate, c.raise_pending, c.auto_start, None, conditions))


def test_an_unmet_window_waits_quietly_without_checking(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    for minute in range(3):
        tick(s, c, unmet, NOW.replace(minute=minute))
    assert c.evaluated == [] and c.started == [] and c.pending == []
    assert store.schedule_outcome("s1", DAY) is None                     # no outcome: the next minute tries again
    ev = s.last_eval[f"s1:{DAY}"]
    assert ev["reason"] == startconds.UNMET and ev["why"][0]["code"] == "conditions"


def test_a_window_with_conditions_and_no_callback_never_finds_them_met(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    run(s.tick(NOW, 1, c.evaluate, c.raise_pending, c.auto_start))
    assert c.evaluated == [] and c.started == []


def test_a_window_that_ends_unmet_is_skipped_without_a_notification(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)))
    told = []

    async def on_skip(w, why_, reason):
        told.append(why_)
    run(s.tick(NOW, 1, c.evaluate, c.raise_pending, c.auto_start, on_skip, unmet))
    run(s.tick(datetime(2026, 10, 6, 9, 1), 1, c.evaluate, c.raise_pending, c.auto_start, on_skip, unmet))
    assert store.schedule_outcome("s1", DAY) == "skipped"
    assert told and told[0][0]["code"] == "conditions"       # ops._skipped stays quiet on this code


def test_met_on_measured_readings_an_auto_window_starts(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    tick(s, c, met(True))
    assert c.evaluated == ["s1"] and c.started == ["s1"] and c.pending == []


def test_met_on_an_estimate_an_auto_window_asks_first(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("new_snow_estimate", 50)), auto_start=True)
    tick(s, c, met(False))
    assert c.started == [] and c.pending == ["s1"]


def test_met_conditions_never_skip_the_start_checks(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    c.ok = False
    tick(s, c, met(True))
    assert c.evaluated == ["s1"] and c.started == [] and c.pending == []


def test_the_head_check_comes_before_the_conditions(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)

    def boom(w):
        raise AssertionError("conditions read with the mower on")
    tick(s, c, boom, head=3)
    assert c.started == []


def _backdate(store, seconds):
    store.db.execute("UPDATE schedule_log SET ts = ts - ?", (seconds,))


def test_without_repeat_a_started_window_is_done_for_the_day(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    tick(s, c, met(True))
    _backdate(store, 7200)
    tick(s, c, unmet, NOW.replace(minute=1))
    tick(s, c, met(True), NOW.replace(minute=2))
    assert c.started == ["s1"]


def test_a_repeat_needs_the_conditions_unmet_since_the_start_and_an_hour(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    tick(s, c, met(True))
    assert c.started == ["s1"]
    tick(s, c, met(True), NOW.replace(minute=1))            # still met: never seen unmet since
    _backdate(store, 7200)
    tick(s, c, met(True), NOW.replace(minute=2))            # an hour on, still never seen unmet
    assert c.started == ["s1"]
    tick(s, c, unmet, NOW.replace(minute=3))                # the clear finished: new snow back to nothing
    tick(s, c, met(True), NOW.replace(minute=4))            # snow again
    assert c.started == ["s1", "s1"]


def test_a_repeat_waits_an_hour_after_the_last_start(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    tick(s, c, met(True))
    tick(s, c, unmet, NOW.replace(minute=1))
    tick(s, c, met(True), NOW.replace(minute=2))
    assert c.started == ["s1"]                              # unmet and met again, but within the hour
    later = time.time() + scheduler.REPEAT_GAP_S
    with mock.patch("app.scheduler.time.time", return_value=later):
        tick(s, c, met(True), NOW.replace(minute=3))
    assert c.started == ["s1", "s1"]


def test_a_restart_forgets_the_unmet_spell(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    tick(s, c, met(True))
    tick(s, c, unmet, NOW.replace(minute=1))
    _backdate(store, 7200)
    s2 = scheduler.Scheduler(store)                         # the panel restarted
    tick(s2, c, met(True), NOW.replace(minute=2))
    assert c.started == ["s1"]


@pytest.mark.parametrize("outcome", ["dismissed", "expired", "failed", "pending"])
def test_a_repeat_does_not_follow_anything_but_a_start(tmp_path, outcome):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    store.log_schedule("s1", DAY, outcome, {})
    _backdate(store, 7200)
    tick(s, c, unmet)
    tick(s, c, met(True), NOW.replace(minute=1))
    assert c.started == [] and c.evaluated == []


def test_a_confirmed_start_can_repeat_and_asks_again(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("new_snow_estimate", 50)), repeat=True)
    store.log_schedule("s1", DAY, "confirmed", {})
    _backdate(store, 7200)
    tick(s, c, unmet)
    tick(s, c, met(False), NOW.replace(minute=1))
    assert c.pending == ["s1"] and c.started == []


# -- the last clear ------------------------------------------------------------------------------------------------

def test_the_last_clear_is_the_last_snow_run_that_finished_its_plan(tmp_path):
    store = Store(str(tmp_path))
    assert store.last_clear_end() is None

    def add(head, ended, reason):
        rid = store.start_run(ended - 3600, head, "p")
        store.db.execute("UPDATE runs SET ended=?, end_reason=? WHERE id=?", (ended, reason, rid))
    add(1, T - 9000, "plan finished")
    add(11, T - 5000, "plan finished")
    add(1, T - 1000, "stopped")                         # cut short: not a clear
    add(3, T - 500, "plan finished")                    # a mow
    assert store.last_clear_end() == T - 5000


# -- the assistant ------------------------------------------------------------------------------------------------

def test_an_assistant_cannot_make_or_change_an_auto_windows_conditions(env):
    auto = scheduler.validate(window(auto_start=True, conditions=conds(("depth", 50))))
    env.replies[("GET", "/api/schedule")] = {"windows": [auto]}
    for bad in ([{**auto, "conditions": conds(("new_snow_estimate", 1))}], [{**auto, "conditions": None}],
                [{**auto, "repeat": True}], [{**auto, "id": "new"}]):
        with pytest.raises(ToolError, match="auto-start windows"):
            call(env, "set_schedule_windows", windows=bad, confirm=True)
    call(env, "set_schedule_windows", windows=[auto], confirm=True)          # kept exactly as it is
    assert env.calls[-1][1] == "/api/schedule/windows"


def test_ops_quiet_skip_covers_the_waiting_reason():
    import inspect
    from app import ops
    assert '"conditions"' in inspect.getsource(ops.Ops._skipped)


# -- the app's Auto Schedule switches ------------------------------------------------------------------------------

def test_read_global_params_is_a_read_and_its_save_never_is():
    from app.commands import READ_ONLY_COMMANDS, ReadOnlyViolation, check_command
    assert "read_global_params" in READ_ONLY_COMMANDS and "save_global_params" not in READ_ONLY_COMMANDS
    with pytest.raises(ReadOnlyViolation):
        check_command("save_global_params")


@pytest.mark.parametrize("data,creates", [
    ({"id": 1, "enable_weather_schedule": True, "enable_no_notice": True}, True),
    ({"id": 1, "enable_weather_schedule": True, "enable_no_notice": False}, False),
    ({"id": 1, "enable_weather_schedule": False, "enable_no_notice": True}, False),
    ({"id": 1, "enable_weather_schedule": True}, None),                     # one unknown: can't tell
    ({"id": 1, "enable_weather_schedule": 1, "enable_no_notice": 1}, None),  # not a bool: unknown
    ('{"enable_weather_schedule": true, "enable_no_notice": true}', True),
])
def test_the_switches_are_read_strictly(data, creates):
    assert scheduler.snow_switches({"state": 0, "data": data})["creates_schedules"] is creates


@pytest.mark.parametrize("reply", [None, "x", {"state": -1, "data": {}}, {"state": 0, "data": "not json"},
                                   {"state": 0, "data": [1]}])
def test_no_usable_answer_is_none(reply):
    assert scheduler.snow_switches(reply) is None


def test_the_demo_answers_with_both_switches_off():
    from app.demo_robot import DemoTransport
    t = DemoTransport.__new__(DemoTransport)
    t.robot = None
    state, _, data = DemoTransport.answer(t, "read_global_params", {"id": 1}, T)
    assert state == 0 and scheduler.snow_switches({"state": 0, "data": data})["creates_schedules"] is False


def test_the_recorder_reads_them_as_the_app_does_and_notes_when_they_turn_on(tmp_path):
    from types import SimpleNamespace
    from app.recorder import Recorder
    sent, answers = [], [{"state": 0, "data": {"enable_weather_schedule": True, "enable_no_notice": True}},
                         {"state": 0, "data": {"enable_weather_schedule": True, "enable_no_notice": True}},
                         {"state": -1, "msg": "busy"}]

    async def request(cmd, timeout=15, payload=None, replies=()):
        sent.append((cmd, timeout, payload))
        return answers.pop(0)
    rec = SimpleNamespace(request=request, store=Store(str(tmp_path)), snow_switches=None)
    for _ in range(3):
        run(Recorder._read_snow_switches(rec))
    assert sent == [("read_global_params", 60, {"id": 1})] * 3
    assert rec.snow_switches["creates_schedules"] is True                 # a refused read keeps the last answer
    assert [e["kind"] for e in rec.store.events()].count("robot_auto_schedule_on") == 1


def test_a_silent_robot_leaves_the_switches_unknown(tmp_path):
    from types import SimpleNamespace
    from app.recorder import Recorder

    async def request(cmd, timeout=15, payload=None, replies=()):
        raise asyncio.TimeoutError
    rec = SimpleNamespace(request=request, store=Store(str(tmp_path)), snow_switches=None)
    run(Recorder._read_snow_switches(rec))
    assert rec.snow_switches is None


# -- the API -------------------------------------------------------------------------------------------------------

@pytest.fixture
def panel(client, monkeypatch):
    """test_auth's signed-in panel, with a real scheduler and the snow readings over its store."""
    from types import SimpleNamespace
    from app import main
    from app.ops import Ops
    signed_in(client)
    ops = SimpleNamespace(scheduler=scheduler.Scheduler(client.store), store=client.store)
    ops.snow_readings = lambda now=None: Ops.snow_readings(ops, now)
    monkeypatch.setattr(main.app.state, "ops", ops)
    for k, v in (("plans", []), ("map_raw", None), ("robot_schedules", None), ("snow_switches", None)):
        monkeypatch.setattr(main.app.state.rec, k, v, raising=False)
    return client


def test_the_schedule_page_gets_each_windows_conditions_now(panel):
    w = window(conditions=conds(("depth", 50)))
    assert panel.c.put("/api/schedule/windows", json=[w]).status_code == 200
    assert panel.c.put("/api/schedule/windows", json=[{**w, "head": "mower"}]).status_code == 400
    d = panel.c.get("/api/schedule").json()
    now = next(u for u in d["upcoming"] if u["window"]["id"] == "s1")["conditions_now"]
    assert now["met"] is False and now["items"][0]["now"] is None         # no snow readings: unknown, unmet
    assert d["snow"]["readings"]["depth"]["measured"] is True and d["snow"]["units"] in ("metric", "us")
