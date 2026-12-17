"""The plan's replies kept each time its state changes (Recorder._keep_plan_step), so how a plan ended can be read
after the run: a sidewalk plan's progress can stay at 0 to the end. Synthetic replies."""
import asyncio

from app.recorder import Recorder
from app.store import Store


def _reply(state=0, plan_state=1, area=3, finished=(), running=None, left=100.0):
    data = {"planId": 4, "startTime": 1000, "state": plan_state, "cleanAreaId": area, "areaIds": [3],
            "finishIds": [{"id": i, "clean_times": 1} for i in finished], "finishCleanArea": 0.0,
            "totalCleanArea": 10.0, "leftTime": left,
            "cleanPathProgress": [{"id": area, "type": 5, "clean_index": 2, "path": [{"x": 1, "y": 2}] * 50,
                                   "path_slope": [0.1]}]}
    if running is not None:
        data["runningState"] = running
    return {"state": state, "msg": "", "topic": "get_plan_feedback", "data": data if state == 0 else {}}


def _rec(tmp_path, run_id=9):
    r = Recorder.__new__(Recorder)
    r.store, r.run_id = Store(str(tmp_path)), run_id
    return r


def _steps(r, run_id=9):
    return [(r.store.version(v["id"]) or {})["json"] for v in sorted(r.store.versions(f"plan_step:{run_id}"),
                                                                     key=lambda v: v["fetched"])]


def test_a_reply_is_kept_only_when_the_plans_state_changes(tmp_path):
    r = _rec(tmp_path)
    seq = [_reply(plan_state=3), _reply(plan_state=3, left=90), _reply(plan_state=3, running=13),
           _reply(plan_state=1), _reply(plan_state=1, finished=(3,)), _reply(state=-1)]
    for i, reply in enumerate(seq):
        r._keep_plan_step(reply, float(i))
    got = _steps(r)
    assert [(s["state"], s["data"].get("state"), s["data"].get("runningState")) for s in got] == [
        (0, 3, None), (0, 3, 13), (0, 1, None), (0, 1, None), (-1, None, None)]
    assert got[3]["data"]["finishIds"] == [{"id": 3, "clean_times": 1}]
    assert got[-1]["ts"] == 5.0                                     # the last reply, the plan over, is kept


def test_kept_steps_leave_the_paths_out(tmp_path):
    r = _rec(tmp_path)
    r._keep_plan_step(_reply(), 1.0)
    item = _steps(r)[0]["data"]["cleanPathProgress"][0]
    assert item == {"id": 3, "type": 5, "clean_index": 2}


def test_steps_are_capped_per_run(tmp_path, monkeypatch):
    import app.recorder as recorder_mod
    monkeypatch.setattr(recorder_mod, "PLAN_STEPS_KEPT", 3)
    r = _rec(tmp_path)
    for i in range(6):
        r._keep_plan_step(_reply(running=i), float(i))
    assert len(_steps(r)) == 3


def test_a_new_run_keeps_its_own_first_step(tmp_path):
    r = _rec(tmp_path)
    r._keep_plan_step(_reply(), 1.0)
    r.run_id = 10
    r._keep_plan_step(_reply(), 2.0)                                # the same reply, but another run
    assert len(_steps(r, 9)) == 1 and len(_steps(r, 10)) == 1


def test_joining_two_runs_moves_the_later_ones_steps(tmp_path):
    from app.runs import RunStats
    st = Store(str(tmp_path))
    a, b = st.start_run(1000, 1, None), st.start_run(5000, 1, None)
    for rid, ts in ((a, 1000), (b, 5000)):
        st.add_telemetry({"ts": ts, "run_id": rid, "x": 0.0, "y": 0.0, "rtk_status": 4})
        st.end_run(rid, ts + 10, "stopped", RunStats())
    st.save_version(f"plan_step:{b}", {"ts": 5001.0, "state": -1, "data": {}})
    st.merge_runs(a, b)
    assert st.latest_version(f"plan_step:{a}")["ts"] == 5001.0 and not st.versions(f"plan_step:{b}")


def test_a_join_keeps_the_newest_steps_within_the_bound(tmp_path):
    from app.runs import RunStats
    from app.store import PLAN_STEPS_KEPT, PLAN_STEPS_ROOM
    st = Store(str(tmp_path))
    a, b = st.start_run(1000, 1, None), st.start_run(5000, 1, None)
    for rid, ts in ((a, 1000), (b, 5000)):
        st.add_telemetry({"ts": ts, "run_id": rid, "x": 0.0, "y": 0.0, "rtk_status": 4})
        st.end_run(rid, ts + 10, "stopped", RunStats())
        for i in range(PLAN_STEPS_KEPT):
            st.save_version(f"plan_step:{rid}", {"ts": ts + i, "state": 0, "data": {"n": i}})
    st.save_version(f"plan_step:{b}", {"ts": 9999.0, "state": -1, "data": {}})          # how the later one ended
    st.merge_runs(a, b)
    kept = st.versions(f"plan_step:{a}")
    assert len(kept) == PLAN_STEPS_KEPT + PLAN_STEPS_ROOM
    assert st.latest_version(f"plan_step:{a}")["ts"] == 9999.0


def test_the_route_lists_a_runs_steps_oldest_first_behind_sign_in(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from app import auth, main
    monkeypatch.delenv("PANEL_AUTH", raising=False)
    r = _rec(tmp_path)
    r._keep_plan_step(_reply(plan_state=3), 1.0)
    r._keep_plan_step(_reply(plan_state=1), 2.0)
    gate = auth.Auth(r.store)
    gate.announce()
    old = {k: getattr(main.app.state, k, None) for k in ("auth", "rec", "ops")}
    main.app.state.auth, main.app.state.rec = gate, r
    main.app.state.ops = SimpleNamespace(cloud=SimpleNamespace(state="connected"), guard_status=lambda: [])
    try:
        anon = TestClient(main.app, base_url="http://panel.test")
        assert anon.get("/api/runs/9/plan-steps").status_code == 401
        c = TestClient(main.app, base_url="http://panel.test")
        assert c.post("/api/auth/setup", json={"code": gate.setup_code, "password": "correct horse"}).status_code == 200
        got = c.get("/api/runs/9/plan-steps")
        assert got.status_code == 200, got.text
        assert [s["data"]["state"] for s in got.json()["steps"]] == [3, 1]
        assert c.get("/api/runs/77/plan-steps").json()["steps"] == []
    finally:
        for k, v in old.items():
            setattr(main.app.state, k, v)
