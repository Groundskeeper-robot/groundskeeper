"""The snow blower's raw readings over a run (#132), the plan's named waits for the auger and the chute, and the
snow depth the map draws as of a time (#155). Synthetic values only."""
import asyncio
from types import SimpleNamespace

import pytest

from app import main, weather
from app.recorder import Recorder
from app.runs import PLAN_WAITS, RunStats, parse_plan_feedback
from app.store import SNOW_READINGS, Store
from app.telemetry import FIELDS

FEEDBACK = {"state": 0, "msg": "", "topic": "get_plan_feedback", "data": {
    "areaIds": [11], "cleanAreaId": 11, "finishIds": [], "planId": 1, "startTime": 1000, "state": 1,
    "finishCleanArea": 10.0, "totalCleanArea": 100.0, "leftTime": 600.0}}


def _feedback(running_state=None):
    data = dict(FEEDBACK["data"])
    if running_state is not None:
        data["runningState"] = running_state
    return {**FEEDBACK, "data": data}


def test_every_reading_is_recorded_from_the_robots_own_message():
    for k in SNOW_READINGS:
        assert k in FIELDS
    assert FIELDS["brushless_motor_current"].startswith("EletricMSG.")          # the robot's own spelling
    assert FIELDS["snow_roller_motor"].startswith("RunningStatusMSG.")


def _run_with_rows(st, rows):
    rid = st.start_run(1000, 1, None)
    for i, extra in enumerate(rows):
        st.add_telemetry({"ts": 1000 + i, "run_id": rid, "x": float(i), "y": 0.0, "rtk_status": 4, **extra})
    return rid


def test_run_rows_keeps_rows_with_a_reading_and_thins_them(tmp_path):
    st = Store(str(tmp_path))
    rid = _run_with_rows(st, [{"snow_roller_motor": i, "current_chute": 0.5} if i % 2 == 0 else {}
                              for i in range(20)])
    rows = st.run_rows(rid, SNOW_READINGS, 0)
    assert len(rows) == 10 and rows[0][0] == 1000 and rows[0][1] == 0 and rows[0][4] == 0.5
    assert all(len(r) == 1 + len(SNOW_READINGS) for r in rows)
    assert len(st.run_rows(rid, SNOW_READINGS, 4)) <= 4
    assert st.run_rows(_run_with_rows(st, [{}, {}]), SNOW_READINGS) == []          # a mower run: none
    with pytest.raises(ValueError):
        st.run_rows(rid, ("x; DROP TABLE runs",))


def test_events_between_is_one_kind_in_a_window_oldest_first(tmp_path, monkeypatch):
    st = Store(str(tmp_path))
    clock = iter([10.0, 20.0, 30.0, 40.0])
    monkeypatch.setattr("app.store.time.time", lambda: next(clock))
    st.event("plan_wait", "a")
    st.event("other", "b")
    st.event("plan_wait", "c")
    st.event("plan_wait", "d")
    assert [e["detail"] for e in st.events_between("plan_wait", 15, 35)] == ["c"]
    assert [e["detail"] for e in st.events_between("plan_wait", 0, 100)] == ["a", "c", "d"]


def test_the_plan_names_only_the_auger_and_chute_waits():
    assert parse_plan_feedback(_feedback()).running_state is None
    for n, (label, kind) in PLAN_WAITS.items():
        v = parse_plan_feedback(_feedback(n)).view()
        assert v["running_state"] == n and v["running_label"] == label and v["running_kind"] == kind
    assert PLAN_WAITS[12][1] == "warn" and PLAN_WAITS[13] == ("waiting for the auger to reach speed", "info")
    other = parse_plan_feedback(_feedback(3)).view()
    assert other["running_state"] == 3 and other["running_label"] is None and other["running_kind"] is None


def _recorder(st):
    r = Recorder.__new__(Recorder)
    r.store, r.plan, r.plan_at, r.run_plan, r.t, r.activity_at = st, None, 0.0, None, {}, 0.0
    r.plans, r.run_head, r._plan_wait = [], None, None
    r.run_id, r.run_started, r.run_stats = st.start_run(1000, 1, None), 1000, RunStats()
    return r


def test_a_wait_is_logged_once_when_it_starts(tmp_path):
    st = Store(str(tmp_path))
    r = _recorder(st)
    for n in (None, 13, 13, 13, None, 13, 7, 3):
        r._on_plan(parse_plan_feedback(_feedback(n)), 1010)
    got = [e["detail"] for e in st.events_between("plan_wait", 0, 1e12)]
    assert got == ["waiting for the auger to reach speed (plan state 13)"] * 2 + ["waiting for the chute (plan state 7)"]


# -- the endpoints -----------------------------------------------------------------------------------------------
class _Rec:
    def __init__(self, st, units="us", default_mm=76.2):
        self.store, self._w = st, {"units": units, "snow_default_mm": default_mm}

    def weather_config(self):
        return self._w


def _request(rec):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec)))


def test_the_readings_endpoint_gives_rows_and_the_runs_waits(tmp_path, monkeypatch):
    st = Store(str(tmp_path))
    rid = _run_with_rows(st, [{"snow_roller_motor": 1}, {"snow_roller_motor": 2, "chute_angle": 30}])
    monkeypatch.setattr("app.store.time.time", lambda: 1001.0)
    st.event("plan_wait", "waiting for the chute (plan state 7)")
    out = asyncio.run(main.run_snow_readings(_request(_Rec(st)), rid))
    assert out["fields"] == ["ts", *SNOW_READINGS] and len(out["rows"]) == 2
    assert out["rows"][1][-1] == 30 and out["waits"] == [{"ts": 1001.0, "what": "waiting for the chute (plan state 7)"}]
    csv = asyncio.run(main.run_snow_readings_csv(_request(_Rec(st)), rid))
    lines = csv.body.decode().splitlines()
    assert lines[0] == "ts," + ",".join(SNOW_READINGS) and lines[1].startswith("1000,1,") and ",30" in lines[2] and len(lines) == 3
    assert "attachment" in csv.headers["content-disposition"]
    with pytest.raises(main.HTTPException):
        asyncio.run(main.run_snow_readings(_request(_Rec(st)), 999))


def test_the_drawn_depth_is_as_of_the_time_asked(tmp_path):
    st = Store(str(tmp_path))
    st.add_weather({"ts": 10_000, "snow_depth_mm": 120.0})
    st.add_weather({"ts": 50_000, "snow_depth_mm": 40.0})
    ask = lambda at: asyncio.run(main.snow_drawn(_request(_Rec(st)), at))
    first = ask(10_060)                     # a run started just after the first reading: the later one is not used
    assert first["drawn_mm"] == 120.0 and first["drawn_from"] == "measured" and first["units"] == "us"
    assert ask(10_000 + 3600)["drawn_from"] == "last measured"
    assert ask(10_000 + 3 * 3600)["drawn_from"] == "default" and ask(10_000 + 3 * 3600)["drawn_mm"] == 76.2
    assert ask(50_010)["drawn_mm"] == 40.0
    assert weather.snow_now([], 0, 76.2)["drawn_from"] == "default"


def test_the_csv_keeps_a_unix_time_whole():
    assert main._csv_number(1796770000.25) == "1796770000.25" and main._csv_number(1796770000.0) == "1796770000"
    assert main._csv_number(None) == "" and main._csv_number(3) == "3"


def test_a_running_state_that_is_no_number_is_none_and_never_raises():
    for bad in (float("nan"), float("inf"), "13", None):
        assert parse_plan_feedback(_feedback(bad)).running_state is None


def test_thinning_keeps_the_newest_row(tmp_path):
    st = Store(str(tmp_path))
    rid = _run_with_rows(st, [{"snow_roller_motor": i} for i in range(10)])
    rows = st.run_rows(rid, SNOW_READINGS, 4)
    assert rows[0][1] == 0 and rows[-1][1] == 9 and len(rows) <= 5


def test_a_wait_after_the_last_movement_is_still_the_runs(tmp_path, monkeypatch):
    """A run's `ended` is its last movement; the robot standing in a wait after it is still that run."""
    st = Store(str(tmp_path))
    rid = _run_with_rows(st, [{"snow_roller_motor": i} for i in range(30)])        # rows 1000..1029
    st.db.execute("UPDATE runs SET ended = 1010 WHERE id = ?", (rid,))
    monkeypatch.setattr("app.store.time.time", lambda: 1020.0)
    st.event("plan_wait", "chute over-current (plan state 12)")
    out = asyncio.run(main.run_snow_readings(_request(_Rec(st)), rid))
    assert [w["what"] for w in out["waits"]] == ["chute over-current (plan state 12)"]


def test_a_wait_after_the_plan_stopped_is_a_new_one(tmp_path):
    st = Store(str(tmp_path))
    r = _recorder(st)
    r._on_plan(parse_plan_feedback(_feedback(13)), 1010)
    r._on_plan(parse_plan_feedback({"data": "", "msg": "no plan working", "state": -1}), 1020)
    r._on_plan(parse_plan_feedback(_feedback(13)), 1030)
    assert len(st.events_between("plan_wait", 0, 1e12)) == 2


def test_weather_is_read_only_up_to_the_time_asked(tmp_path):
    st = Store(str(tmp_path))
    for ts in (100, 200, 300):
        st.add_weather({"ts": ts, "snow_depth_mm": 1.0})
    assert [w["ts"] for w in st.weather_since(100, 200)] == [100, 200]
    assert [w["ts"] for w in st.weather_since(150)] == [200, 300]
