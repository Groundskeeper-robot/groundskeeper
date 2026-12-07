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
    {"items": [{"reading": "depth", "value": 50}] * 7}, {"items": [{"reading": "new_snow", "value": 9}]},
    {"items": [{"reading": "depth", "value": 10 ** 400}]},              # too large for a float: still a refusal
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


def depths(*pairs):
    """Depth rows: (seconds before T, mm) pairs, oldest first."""
    return [{"ts": T - ago, "snow_depth_mm": mm} for ago, mm in pairs]


def test_depth_is_the_median_of_the_three_newest_while_all_are_fresh():
    assert startconds.readings(depths((180, 80), (120, 82), (60, 81)), T, None)["depth"] == 81
    assert startconds.readings(depths((120, 80), (60, 81)), T, None)["depth"] is None           # only two
    stale = depths((FRESH + 1, 80), (120, 82), (60, 81))
    assert startconds.readings(stale, T, None)["depth"] is None


def test_depth_now_does_not_need_a_row_after_the_clear():
    # A clear that ended a minute ago and depths read before it: the depth is still the depth now.
    v = startconds.readings(depths((300, 10), (240, 10), (180, 10)), T, T - 60)
    assert v["depth"] == 10


def test_new_snow_is_the_rise_since_the_clear():
    rows = depths((5000, 120), (4900, 120), (3000, 15), (2900, 15), (2800, 15),   # before the clear / what it left
                  (180, 70), (120, 70), (60, 70))
    v = startconds.readings(rows, T, T - 3600)
    assert v["new_snow"] == 55 and v["depth"] == 70


def test_new_snow_never_goes_below_nothing_and_is_unknown_without_a_fresh_depth():
    rows = depths((3000, 40), (2900, 40), (2800, 40), (180, 30), (120, 30), (60, 30))
    assert startconds.readings(rows, T, T - 3600)["new_snow"] == 0
    stale = depths((3000, 40), (2900, 40), (2800, 40))
    assert startconds.readings(stale, T, T - 3600)["new_snow"] is None


def test_with_no_finished_clear_new_snow_counts_from_the_lookback():
    old = startconds.LOOKBACK_S + 10
    rows = depths((old + 120, 0), (old + 60, 0), (old, 0),                       # too old to count
                  (86400, 20), (86340, 20), (86280, 20), (180, 50), (120, 50), (60, 50))
    assert startconds.readings(rows, T, None)["new_snow"] == 30


def test_one_low_glitch_never_makes_new_snow():
    # The review's probe: forty rows of 100 mm after a clear, one of them 0 (a reboot, a beam through a gap).
    rows = [{"ts": T - 3000 + i * 60, "snow_depth_mm": 100.0} for i in range(40)]
    rows[20]["snow_depth_mm"] = 0.0
    v = startconds.readings(rows, T, T - 3600)
    c = startconds.evaluate(startconds.validate(conds(("new_snow", 50))), v)
    assert v["new_snow"] == 0 and not c["met"]


@pytest.mark.parametrize("spike", [300.0, 600.0, 900.0])
def test_one_high_glitch_never_makes_depth_or_new_snow(spike):
    # An animal under a range sensor: one reading far above the snow.
    rows = [{"ts": T - 600 + i * 60, "snow_depth_mm": 20.0} for i in range(10)]
    for at in (-1, -2, 5):                       # the newest row, the one before it, or one in the middle
        bumped = [dict(r) for r in rows]
        bumped[at]["snow_depth_mm"] = spike
        v = startconds.readings(bumped, T, T - 900)
        assert v["depth"] == 20 and v["new_snow"] == 0, at
        c = startconds.evaluate(startconds.validate(conds(("depth", 100), ("new_snow", 50), mode="any")), v)
        assert not c["met"]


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
    c = startconds.validate(conds(("depth", 10), ("snowing", None), mode="any"))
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


def tick(s, c, conditions, minute=0, head=1, on_skip=None):
    """One scheduler tick `minute` minutes into the window, with the wall clock (the scheduler's and the schedule
    log's) moved on to match."""
    with mock.patch("app.scheduler.time.time", return_value=T + minute * 60), \
            mock.patch("app.store.time.time", return_value=T + minute * 60):
        run(s.tick(NOW.replace(hour=6 + minute // 60, minute=minute % 60), head, c.evaluate, c.raise_pending,
                   c.auto_start, on_skip, conditions))


def clear(store, minute, reason="plan finished", head=1):
    """A snow run that ended `minute` minutes into the window."""
    rid = store.start_run(T + minute * 60 - 600, head, "p")
    store.db.execute("UPDATE runs SET ended=?, end_reason=? WHERE id=?", (T + minute * 60, reason, rid))


def test_an_unmet_window_waits_quietly_without_checking(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    for minute in range(3):
        tick(s, c, unmet, minute)
    assert c.evaluated == [] and c.started == [] and c.pending == []
    assert store.schedule_outcome("s1", DAY) is None                     # no outcome: the next minute tries again
    ev = s.last_eval[f"s1:{DAY}"]
    assert ev["reason"] == startconds.UNMET and ev["why"][0]["code"] == "conditions"


def test_a_window_with_conditions_and_no_callback_never_finds_them_met(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    run(s.tick(NOW, 1, c.evaluate, c.raise_pending, c.auto_start))
    assert c.evaluated == [] and c.started == []


def test_conditions_that_cannot_be_read_are_unmet_and_break_no_other_window(tmp_path):
    store = Store(str(tmp_path))
    s = scheduler.Scheduler(store)
    s.save_windows([window(conditions=conds(("depth", 50)), auto_start=True),
                    {"id": "m1", "days": [1], "start": "05:00", "end": "09:00", "plan_id": 1, "head": "any"}])
    c = Calls(store)

    def broken(w):
        raise RuntimeError("weather table locked")
    tick(s, c, broken)
    assert c.evaluated == ["m1"] and c.pending == ["m1"] and c.started == []


def test_a_window_that_ends_unmet_is_skipped_without_a_notification(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)))
    told = []

    async def on_skip(w, why_, reason):
        told.append(why_)
    tick(s, c, unmet, 0, on_skip=on_skip)
    tick(s, c, unmet, 181, on_skip=on_skip)                 # 09:01: the window has ended
    assert store.schedule_outcome("s1", DAY) == "skipped"
    assert told and told[0][0]["code"] == "conditions"       # ops._skipped stays quiet on this code


def test_conditions_met_then_a_failed_check_still_notifies_at_the_end(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)))
    c.ok = False
    told = []

    async def on_skip(w, why_, reason):
        told.append(reason)
    tick(s, c, met(True), 0, on_skip=on_skip)               # met, but the battery check fails
    tick(s, c, unmet, 30, on_skip=on_skip)                  # then the snow goes
    tick(s, c, unmet, 181, on_skip=on_skip)
    assert store.schedule_outcome("s1", DAY) == "skipped" and told == ["Battery: 20%"]


def test_met_on_measured_readings_an_auto_window_starts_once_they_have_held(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    for minute in range(10):
        tick(s, c, met(True), minute)
    assert c.started == [] and c.evaluated == [] and c.pending == []
    assert s.last_eval[f"s1:{DAY}"]["reason"] == startconds.HOLDING
    tick(s, c, met(True), 10)
    assert c.evaluated == ["s1"] and c.started == ["s1"] and c.pending == []


def test_a_break_in_the_conditions_starts_the_hold_again(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    for minute in range(9):
        tick(s, c, met(True), minute)
    tick(s, c, unmet, 9)
    for minute in range(10, 20):
        tick(s, c, met(True), minute)
    assert c.started == []
    tick(s, c, met(True), 20)
    assert c.started == ["s1"]


def test_a_restart_waits_for_the_hold_again(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    for minute in range(9):
        tick(s, c, met(True), minute)
    s2 = scheduler.Scheduler(store)
    tick(s2, c, met(True), 10)
    assert c.started == []


def test_an_ask_first_window_asks_at_once(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)))
    tick(s, c, met(True))
    assert c.pending == ["s1"] and c.started == []


def test_met_on_an_estimate_an_auto_window_asks_first(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("new_snow_estimate", 50)), auto_start=True)
    tick(s, c, met(False))
    assert c.started == [] and c.pending == ["s1"]


def test_met_conditions_never_skip_the_start_checks(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    c.ok = False
    for minute in range(12):
        tick(s, c, met(True), minute)
    assert c.evaluated == ["s1", "s1"] and c.started == [] and c.pending == []


def test_the_head_check_comes_before_the_conditions(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)

    def boom(w):
        raise AssertionError("conditions read with the mower on")
    tick(s, c, boom, head=3)
    assert c.started == []


def start_auto(s, c, at=0):
    """Hold the conditions until the auto-start goes, ending at minute `at` + 10."""
    for minute in range(at, at + 11):
        tick(s, c, met(True), minute)


def test_without_repeat_a_started_window_is_done_for_the_day(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True)
    start_auto(s, c)
    clear(store, 40)
    tick(s, c, unmet, 90)
    start_auto(s, c, 100)
    assert c.started == ["s1"]


def test_a_repeat_needs_a_finished_clear_then_unmet_then_met_and_an_hour(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    start_auto(s, c)
    assert c.started == ["s1"]
    tick(s, c, unmet, 20)                                    # unmet, but no clear has finished yet
    start_auto(s, c, 80)
    assert c.started == ["s1"]
    assert s.last_eval[f"s1:{DAY}"]["reason"] == startconds.REPEAT_WAIT     # the card no longer says "passes"
    clear(store, 95)
    start_auto(s, c, 100)                                   # met all along since the clear: not seen unmet after it
    assert c.started == ["s1"]
    tick(s, c, unmet, 115)
    start_auto(s, c, 120)
    assert c.started == ["s1", "s1"]


def test_a_stopped_clear_is_no_clear_for_a_repeat(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    start_auto(s, c)
    clear(store, 40, reason="stopped")
    tick(s, c, unmet, 70)
    start_auto(s, c, 80)
    assert c.started == ["s1"]


def test_a_repeat_waits_an_hour_after_the_last_start(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    start_auto(s, c)                                         # started at minute 10
    clear(store, 25)
    tick(s, c, unmet, 30)
    start_auto(s, c, 40)                                     # met again and held by minute 50: under the hour
    assert c.started == ["s1"]
    tick(s, c, met(True), 70)
    assert c.started == ["s1", "s1"]


@pytest.mark.parametrize("every,starts", [(7, 0), (20, 1)])
def test_readings_that_flap_around_the_threshold_start_at_most_once(tmp_path, every, starts):
    # The review's probe: depth 49/51 around a 50 mm threshold all day, with repeat and auto-start. Under every 7
    # minutes it never holds for 10; every 20 it starts once, and with no finished clear never again.
    store = Store(str(tmp_path))
    s = scheduler.Scheduler(store)
    s.save_windows([window(start="05:00", end="22:00", conditions=conds(("depth", 50)), auto_start=True,
                           repeat=True)])
    c = Calls(store)
    for m in range(17 * 60):
        depth = 49.0 if m % every == 0 else 51.0
        cond = startconds.evaluate(conds(("depth", 50.0)), {"depth": depth})
        with mock.patch("app.scheduler.time.time", return_value=T + m * 60), \
                mock.patch("app.store.time.time", return_value=T + m * 60):
            run(s.tick(datetime(2026, 10, 6, 5 + m // 60, m % 60), 1, c.evaluate, c.raise_pending, c.auto_start,
                       None, lambda w, cond=cond: cond))
    assert len(c.started) == starts


def test_a_restart_forgets_the_unmet_spell(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    start_auto(s, c)
    clear(store, 30)
    tick(s, c, unmet, 40)
    s2 = scheduler.Scheduler(store)                         # the panel restarted
    start_auto(s2, c, 100)
    assert c.started == ["s1"]


@pytest.mark.parametrize("outcome", ["dismissed", "expired", "failed", "pending"])
def test_a_repeat_does_not_follow_anything_but_a_start(tmp_path, outcome):
    store, s, c = sched(tmp_path, conditions=conds(("depth", 50)), auto_start=True, repeat=True)
    with mock.patch("app.store.time.time", return_value=T):
        store.log_schedule("s1", DAY, outcome, {})
    clear(store, 30)
    tick(s, c, unmet, 90)
    start_auto(s, c, 100)
    assert c.started == [] and c.evaluated == []


def test_a_confirmed_start_can_repeat_and_asks_again(tmp_path):
    store, s, c = sched(tmp_path, conditions=conds(("new_snow_estimate", 50)), repeat=True)
    with mock.patch("app.store.time.time", return_value=T):
        store.log_schedule("s1", DAY, "confirmed", {})
    clear(store, 30)
    tick(s, c, unmet, 90)
    tick(s, c, met(False), 91)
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


# -- through Ops -------------------------------------------------------------------------------------------------

def fake_ops(store, **kw):
    from types import SimpleNamespace
    from app.ops import Ops
    sent = []
    kw.setdefault("scheduler", scheduler.Scheduler(store))

    async def send(kind, title, body, **extra):
        sent.append((kind, title, body))
    o = SimpleNamespace(store=store, notifier=SimpleNamespace(send=send), cfg=SimpleNamespace(panel_url=None),
                        controller=SimpleNamespace(enabled=lambda: True), camera_for_plan=lambda pid: None,
                        plan_name=lambda pid: "Driveway", _signed_snapshot=lambda base, cam: None, sent=sent, **kw)
    for name in ("snow_readings", "_conditions_for_tick", "_skipped", "_raise_pending"):
        setattr(o, name, getattr(Ops, name).__get__(o))
    return o


@pytest.mark.parametrize("code,quiet", [("conditions", True), ("wrong_head", True), ("battery", False)])
def test_ops_skip_is_quiet_only_for_waiting(tmp_path, code, quiet):
    o = fake_ops(Store(str(tmp_path)))
    run(o._skipped(window(), [why.reason(code, "x", "y")], "x"))
    assert (o.sent == []) is quiet


@pytest.mark.parametrize("auto,said", [(True, True), (False, False)])
def test_an_auto_window_that_asks_says_why(tmp_path, auto, said):
    o = fake_ops(Store(str(tmp_path)))
    run(o._raise_pending(window(auto_start=auto), []))
    assert o.sent[0][0] == "start_pending"
    assert ("rest on an estimate, not a measured depth" in o.sent[0][2]) is said


def test_from_weather_rows_and_a_finished_clear_to_an_auto_start(tmp_path):
    """End to end: depth rows in the store, a finished clear, Ops' readings once per tick, the scheduler."""
    store = Store(str(tmp_path))
    now = time.time()
    rid = store.start_run(now - 7200, 1, "Driveway")
    store.db.execute("UPDATE runs SET ended=?, end_reason='plan finished' WHERE id=?", (now - 5400, rid))
    for i in range(80):                          # 10 mm left by the clear, then 10 mm of new snow per 10 minutes
        ts = now - 5400 + 60 + i * 60
        store.add_weather({"ts": ts, "snow_depth_mm": 10.0 + (i // 10) * 10})
    o = fake_ops(store)
    v = o.snow_readings(now)["values"]
    assert v["depth"] == 80 and v["new_snow"] == 70
    s = scheduler.Scheduler(store)
    s.save_windows([window(conditions=conds(("new_snow", 50)), auto_start=True)])
    c = Calls(store)
    reads = []
    real = o.snow_readings
    o.snow_readings = lambda t=None: reads.append(1) or real(now)
    for minute in range(11):
        tick(s, c, o._conditions_for_tick(), minute)
    assert c.started == ["s1"] and len(reads) == 11            # the weather read once per tick


# -- the app's Auto Schedule switches ------------------------------------------------------------------------------

def test_read_global_params_is_a_read_and_its_save_cannot_change_the_switches():
    """ADR 0022: the save exists for the snow blower's preferences only (app/snowprefs.py). It is a write, never a
    read, and neither switch is a key it may change; tests/test_snow_prefs.py checks both go back as read."""
    from app import control, mapwrite, snowprefs
    from app.commands import READ_ONLY_COMMANDS, check_command
    assert "read_global_params" in READ_ONLY_COMMANDS and "save_global_params" not in READ_ONLY_COMMANDS
    # the boundary: a captured write the map writer may send (read back, put back), never a run command
    assert "save_global_params" in mapwrite.WRITE_COMMANDS and "save_global_params" not in control.CATALOGUE
    check_command("save_global_params")
    assert not {"enable_weather_schedule", "enable_no_notice"} & set(snowprefs.KEYS)
    for key in ("enable_weather_schedule", "enable_no_notice"):
        with pytest.raises(ValueError, match="cannot be changed here"):
            snowprefs.payload(__import__("app.demo_robot", fromlist=["x"]).global_params(), {key: True})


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
    assert rec.snow_switches["at"] > 0
    assert sent == [("read_global_params", 60, {"id": 1})] * 3
    assert rec.snow_switches["creates_schedules"] is True                 # a refused read keeps the last answer
    assert [e["kind"] for e in rec.store.events()].count("robot_auto_schedule_on") == 1


def test_switches_older_than_a_day_are_unknown():
    from types import SimpleNamespace
    from app.recorder import SWITCHES_STALE_S, Recorder
    rec = SimpleNamespace(snow_switches={"creates_schedules": True, "at": time.time()})
    assert Recorder.snow_switches_now(rec)["creates_schedules"] is True
    rec.snow_switches["at"] -= SWITCHES_STALE_S + 1
    assert Recorder.snow_switches_now(rec) is None


def test_a_map_refresh_does_not_wait_for_the_switches(tmp_path):
    """refresh_map returns while read_global_params is still unanswered; a robot change cancels the read."""
    from tests.test_demo_robot import _recorder
    from app import demo_robot as dr
    r = _recorder(tmp_path)

    async def go():
        r.loop = asyncio.get_running_loop()
        r.transport = dr.DemoTransport(dr.DEMO_SN, r._from_thread, dr.DemoRobot(time.time(), plan_id=1))
        r.transport.connected = True
        real = r.request
        hold = asyncio.Event()

        async def request(cmd, timeout=15, payload=None, replies=()):
            if cmd == "read_global_params":
                await hold.wait()                    # never answered in this test
            return await real(cmd, timeout, payload, replies)
        r.request = request
        consume = asyncio.create_task(r._consume())

        async def ticking():
            while True:
                r.transport.tick(time.time())
                await asyncio.sleep(0.01)
        ticker = asyncio.create_task(ticking())
        try:
            await asyncio.wait_for(r.refresh_map(), 10)
            task = r._switches_task
            assert task is not None and not task.done() and r.snow_switches is None
            r._forget_robot_state()
            await asyncio.sleep(0)
            assert task.cancelled() or task.done()
        finally:
            ticker.cancel()
            consume.cancel()
    run(go())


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
    ops.wont_charge = lambda *a, **k: None                       # no-charging periods (#246): none here
    monkeypatch.setattr(main.app.state, "ops", ops)
    for k, v in (("plans", []), ("map_raw", None), ("robot_schedules", None), ("snow_switches_now", lambda: None)):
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


# -- a weather service's depth -------------------------------------------------------------------------------------

def test_a_weather_services_depth_is_not_offered_as_measured():
    from app import weather
    from tests.test_weather import ent
    out = weather.candidates([
        ent("sensor.yard_snow_depth", 120, "mm", "distance", "Yard snow depth"),
        ent("sensor.openweathermap_snow_depth", 30, "mm", "distance", "Snow depth",
            attribution="Data provided by OpenWeatherMap"),
        ent("sensor.home_snow_depth", 2, "cm", "distance", "Home snow depth"),
        ent("weather.home", "snowy", temperature=-3),
    ])
    picks = {x["entity"]: x for x in out["snow_depth"]}
    assert picks["sensor.yard_snow_depth"]["likely"] and "modelled" not in picks["sensor.yard_snow_depth"]
    for e in ("sensor.openweathermap_snow_depth", "sensor.home_snow_depth"):
        assert picks[e]["modelled"] and not picks[e]["likely"] and "not measured" in picks[e]["why"]
