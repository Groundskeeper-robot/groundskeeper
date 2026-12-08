"""Health's timeline (docs/dev/ui-design.md → Charts): what the robot was doing over a stretch of telemetry, as spans
of one kind each (app/runs.py `spans`), and GET /api/health handing them to the page. Synthetic rows only."""
import asyncio
from types import SimpleNamespace

from app import main, runs
from app.store import Store

T0 = 1_000_000.0
DOCKED = {"planning": 0, "planning_paused": 0, "recharging": 4, "charging": 1, "speed_l": 0.0, "speed_r": 0.0}
MOWING = {"planning": 1, "planning_paused": 0, "recharging": 0, "charging": 0, "speed_l": 0.4, "speed_r": 0.4}
BETWEEN = {**MOWING, "planning": 3}
PAUSED = {**MOWING, "planning_paused": 1, "speed_l": 0.0, "speed_r": 0.0}
HOMING = {"planning": 0, "planning_paused": 0, "recharging": 1, "charging": 0, "speed_l": 0.4, "speed_r": 0.4}
STILL = {"planning": 0, "planning_paused": 0, "recharging": 0, "charging": 0, "speed_l": 0.0, "speed_r": 0.0}


def rows(*parts, step=10.0, head=3):
    """(flags, how many rows) after each other, `step` seconds apart; a number alone is a gap of that many seconds."""
    out, ts = [], T0
    for part in parts:
        if isinstance(part, (int, float)):
            ts += part
            continue
        flags, n = part
        for _ in range(n):
            out.append({"ts": ts, "head_type": head, **flags})
            ts += step
    return out


def kinds(found):
    return [(s["kind"], s["end"] - s["start"]) for s in found]


def test_a_span_is_one_kind_and_runs_to_the_next_row():
    found = runs.spans(rows((DOCKED, 6), (MOWING, 12), (HOMING, 3), (DOCKED, 6)))
    assert kinds(found) == [("charger", 60.0), ("work", 120.0), ("driving", 30.0), ("charger", 50.0)]
    assert all(a["end"] == b["start"] for a, b in zip(found, found[1:]))      # back to back, nothing between them


def test_mowing_and_driving_between_areas_are_one_span_of_work():
    assert kinds(runs.spans(rows((MOWING, 5), (BETWEEN, 3), (MOWING, 5), (DOCKED, 2)))) == [("work", 130.0), ("charger", 10.0)]


def test_a_pause_and_a_robot_standing_still_get_their_own_kinds():
    found = runs.spans(rows((MOWING, 4), (PAUSED, 6), (MOWING, 4), (STILL, 3)))
    assert [k for k, _ in kinds(found)] == ["work", "paused", "work", "idle"]


def test_a_gap_in_the_rows_ends_the_span_and_stays_empty():
    found = runs.spans(rows((DOCKED, 6), 3600, (DOCKED, 6)))
    assert kinds(found) == [("charger", 50.0), ("charger", 50.0)]
    assert found[1]["start"] - found[0]["end"] > 3600                          # out of touch: neither span covers it


def test_a_span_names_the_head_that_was_on():
    found = runs.spans(rows((MOWING, 4), (DOCKED, 2), head=1))
    assert found[0]["head"] == 1 and isinstance(found[0]["head"], int)
    late = rows((MOWING, 4), (DOCKED, 2))
    late[0]["head_type"] = None                                                # the head was heard a row later
    assert runs.spans(late)[0]["head"] == 3


def test_totals_add_up_each_kind():
    found = runs.spans(rows((DOCKED, 6), (MOWING, 12), (DOCKED, 7)))
    assert runs.span_totals(found) == {"charger": 120.0, "work": 120.0}


def test_slivers_join_the_span_before_them_and_the_totals_stay_exact():
    found = runs.spans(rows((DOCKED, 30), (STILL, 2), (DOCKED, 3), (PAUSED, 2), (DOCKED, 30)))
    thin = runs.thin_spans(found, 60)
    assert kinds(thin) == [("charger", 660.0)]
    found = runs.spans(rows((MOWING, 30), (PAUSED, 2), (MOWING, 30), (DOCKED, 30)))
    assert [k for k, _ in kinds(runs.thin_spans(found, 60))] == ["work", "paused", "work", "charger"]
    assert runs.span_totals(found)["paused"] == 20.0                           # taken before thinning
    assert found[1]["kind"] == "paused"                                        # and the input is left as it was


def test_a_sliver_after_a_gap_has_nothing_to_join_and_is_kept():
    found = runs.spans(rows((DOCKED, 30), 3600, (HOMING, 3), (DOCKED, 30)))
    assert [k for k, _ in kinds(runs.thin_spans(found, 60))] == ["charger", "driving", "charger"]


def test_work_is_never_folded_away_however_short():
    found = runs.spans(rows((DOCKED, 30), (MOWING, 3), (DOCKED, 30)))
    assert kinds(runs.thin_spans(found, 200)) == [("charger", 300.0), ("work", 30.0), ("charger", 290.0)]
    flapping = runs.spans(rows((DOCKED, 30), *[(MOWING, 2), (STILL, 1)] * 20, (DOCKED, 30)))
    work = lambda found: sum(d for k, d in kinds(found) if k == "work")      # noqa: E731
    assert work(runs.thin_spans(flapping, 200)) == work(flapping) == 400.0    # neither lost nor grown


def test_no_rows_no_spans():
    assert runs.spans([]) == [] and runs.span_totals([]) == {} and runs.thin_spans([], 60) == []


def test_the_health_route_sends_the_spans_of_its_range(tmp_path, monkeypatch):
    store = Store(str(tmp_path))
    now = T0 + 1500
    monkeypatch.setattr(main.time, "time", lambda: now)
    for row in rows((DOCKED, 30), (MOWING, 60), (DOCKED, 30)):
        store.add_telemetry({**row, "rtk_status": 4})
    rec = SimpleNamespace(store=store, tempest=None, ha=SimpleNamespace(status=lambda: {"enabled": False}))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec)))
    got = asyncio.run(main.health_view(request, hours=24))["activity"]
    assert [s["kind"] for s in got["spans"]] == ["charger", "work", "charger"]
    assert got["totals"] == {"charger": 590.0, "work": 600.0} and got["work_by_head"] == {"3": 600.0}
    assert set(got["spans"][0]) == {"kind", "start", "end", "head"}            # times and a head type, nothing else
    short = asyncio.run(main.health_view(request, hours=0.1))["activity"]     # the last six minutes only
    assert [(s["kind"], s["start"]) for s in short["spans"]] == [("charger", now - 360)]


def test_nothing_is_folded_into_work():
    # A mow, a short way home, a short charging stop, and another mow: over a month every stop is a sliver, yet none
    # of it may be shaded as work.
    found = runs.spans(rows((MOWING, 30), (HOMING, 3), (DOCKED, 5), (MOWING, 30), (DOCKED, 30)))
    thin = runs.thin_spans(found, 600)
    assert [k for k, _ in kinds(thin)] == ["work", "driving", "work", "charger"]
    assert kinds(thin)[0] == ("work", 300.0) and kinds(thin)[2] == ("work", 300.0)


def test_work_of_two_heads_stays_apart():
    found = runs.spans(rows((MOWING, 10), head=5) + [{**r, "ts": r["ts"] + 100} for r in rows((MOWING, 10), head=1)])
    thin = runs.thin_spans(found, 600)
    assert [s["head"] for s in thin] == [5, 1]
    assert runs.work_by_head(found) == {"5": 100.0, "1": 90.0}


def test_work_of_a_head_never_heard_is_counted_apart():
    found = runs.spans(rows((MOWING, 10), head=None))
    assert runs.work_by_head(found) == {"none": 90.0}


def test_the_gap_follows_the_idle_poll(tmp_path, monkeypatch):
    # With no run open the robot is asked every poll_idle_s; ten minutes between docked rows is then no gap.
    store = Store(str(tmp_path))
    now = T0 + 7200
    monkeypatch.setattr(main.time, "time", lambda: now)
    for row in rows((DOCKED, 10), step=600.0):
        store.add_telemetry({**row, "rtk_status": 4})
    rec = SimpleNamespace(store=store, tempest=None, ha=SimpleNamespace(status=lambda: {"enabled": False}),
                          cfg=SimpleNamespace(poll_idle_s=600))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec)))
    got = asyncio.run(main.health_view(request, hours=24))
    assert got["activity"]["totals"] == {"charger": 5400.0}
    assert got["now"] - got["since"] == 24 * 3600 and got["now"] == now
    rec.cfg.poll_idle_s = 60                                                   # the default: every step is a gap
    assert asyncio.run(main.health_view(request, hours=24))["activity"]["totals"] == {}


def test_a_waypoint_drive_from_the_app_is_driving_even_where_it_stops(tmp_path):
    # ADR 0028: the robot can stand still for a while inside a waypoint drive; on_mul_points still says it is driving.
    drive = {**STILL, "mul_points": 1}
    found = runs.spans(rows((DOCKED, 3), (drive, 6), (DOCKED, 3)))
    assert [k for k, _ in kinds(found)] == ["charger", "driving", "charger"]
    store = Store(str(tmp_path))                                               # and the read from the store keeps the flag
    for row in rows((DOCKED, 3), (drive, 6), (DOCKED, 3)):
        store.add_telemetry(row)
    got = Store.read_activity(store.path, T0, 1500)
    assert [s["kind"] for s in got] == ["charger", "driving", "charger"]


def test_an_outage_in_a_run_stays_empty_however_slow_the_idle_poll():
    # Mowing rows with a 14-minute hole: the long idle poll must not stretch the work across it. Docked rows that far
    # apart, at the idle poll's cadence, are no gap.
    found = runs.spans(rows((MOWING, 2), 780, (MOWING, 2), step=60.0), runs.WORK_GAP_S, 1500)
    assert kinds(found) == [("work", 60.0), ("work", 60.0)]
    assert kinds(runs.spans(rows((DOCKED, 3), step=600.0), runs.WORK_GAP_S, 1500)) == [("charger", 1200.0)]
