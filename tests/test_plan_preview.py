"""A plan's whole route from the robot (preview_plan_path {id, percent}, #13): every entry placed in one frame with its
kind and the driving between areas marked, asked once and kept until the map or the plan changes, never while a plan
runs, and the demo robot answering it. Synthetic yards and replies only."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import demo_robot as dr, geo, main, planned
from app.commands import COMPUTE_ONLY, READ_ONLY_COMMANDS
from app.recorder import PlanPreviewRefused
from tests.test_demo_robot import _recorder

GPS = (39.0, -76.5)
REF = {"latitude": 39.0001, "longitude": -76.5002}      # the areas' own reference, a little off the map's


def _rect(x0, y0, x1, y1):
    return [{"x": x0, "y": y0}, {"x": x1, "y": y0}, {"x": x1, "y": y1}, {"x": x0, "y": y1}]


MAP = {"areas": [{"id": 11, "name": "North lawn", "ref": REF, "range": _rect(0, 0, 20, 10)},
                 {"id": 12, "name": "South lawn", "ref": REF, "range": _rect(30, 0, 50, 10)}],
       "sidewalks": [{"id": 51, "name": "Walk", "ref": REF, "range": [{"x": 25, "y": 0}, {"x": 25, "y": 10}]}]}
PLANS = [{"id": 1, "name": "Both lawns", "areaIds": [11, 12], "enable_self_order": True}]


def _path(*pts):
    return [{"x": float(x), "y": float(y), "phi": 0.0} for x, y in pts]


def _stripes(x0, x1):
    return _path(*[(x, y) for y in (1, 3, 5, 7, 9) for x in ((x0 + 1, x1 - 1) if y % 4 == 1 else (x1 - 1, x0 + 1))])


def _entry(fid, kind, path):
    return {"id": fid, "type": kind, "clean_index": 0, "clean_times": 0, "path": path, "path_slope": [0]}


def _reply(pid=1, **over):
    """A preview of plan `pid` with one entry of every type, in the robot's order, in the areas' own frame."""
    entries = [_entry(11, 3, _path((-5, 5), (-1, 5), (1, 1))),              # off the dock to the first area
               _entry(11, 1, _path((0.3, 0.3), (19.7, 0.3), (19.7, 9.7), (0.3, 9.7), (0.3, 0.3))),
               _entry(11, 0, _stripes(0, 20)),
               _entry(41, 2, _path((20, 5), (24, 5))),                       # along a pathway
               _entry(61, 4, _path((24, 5), (24, 8), (24, 5))),              # into a dead end and back
               _entry(51, 5, _path((25, 0), (25, 10))),                      # a sidewalk
               _entry(12, 3, _path((25, 10), (28, 6), (31, 1))),             # on to the next area
               _entry(12, 0, _stripes(30, 50))]
    data = {"planId": pid, "areaIds": [11, 12], "cleanAreaId": -1, "cleanPathProgress": entries,
            "totalCleanArea": 0.0, "actualCleanArea": 0.0, "finishCleanArea": 0.0, "finishIds": [],
            "totalTime": 1500, "leftTime": 1500, "duration": 0, "startTime": 1700000000, "state": 0}
    return {"topic": "preview_plan_path", "state": 0, "msg": "", "data": {**data, **over}}


def _back(coord):
    """A placed point back in the areas' own frame."""
    return geo.to_local((REF["latitude"], REF["longitude"]), *coord)


# -- placing the reply ---------------------------------------------------------------------------------------------
def test_preview_plan_path_is_a_listed_compute_only_read():
    assert "preview_plan_path" in READ_ONLY_COMMANDS and "preview_plan_path" in COMPUTE_ONLY


def test_every_entry_is_drawn_in_order_with_its_kind_and_only_type_3_is_transit():
    out = planned.place_plan_preview(_reply()["data"], MAP, GPS)
    props = [f["properties"] for f in out["features"]]
    assert [p["type"] for p in props] == [3, 1, 0, 2, 4, 5, 3, 0] and [p["order"] for p in props] == list(range(8))
    assert [p["kind"] for p in props] == ["transit", "edge", "fill", "pathway", "dead end", "sidewalk", "transit",
                                          "fill"]
    assert [p["transit"] for p in props] == [True, False, False, False, False, False, True, False]
    assert props[3]["length_m"] == pytest.approx(4.0) and props[4]["length_m"] == pytest.approx(6.0)
    assert out["checked"] is True


def test_the_transit_legs_are_placed_in_the_frame_the_areas_fit():
    """The areas' own reference places the area entries inside them, so the driving between areas uses it too."""
    out = planned.place_plan_preview(_reply()["data"], MAP, GPS)
    first, on_to_12 = out["features"][0], out["features"][6]
    assert _back(first["geometry"]["coordinates"][0]) == pytest.approx((-5, 5), abs=0.01)
    assert _back(on_to_12["geometry"]["coordinates"][-1]) == pytest.approx((31, 1), abs=0.01)


def test_a_route_that_fits_no_frame_is_not_drawn():
    data = _reply()["data"]
    data["cleanPathProgress"] = [{**e, "path": [{**p, "x": p["x"] + 500} for p in e["path"]]}
                                 for e in data["cleanPathProgress"]]
    assert planned.place_plan_preview(data, MAP, GPS) is None


def test_a_reply_with_no_area_entry_is_placed_with_the_maps_reference_and_says_so():
    data = _reply()["data"]
    data["cleanPathProgress"] = [e for e in data["cleanPathProgress"] if e["type"] not in (0, 1)]
    out = planned.place_plan_preview(data, MAP, GPS)
    assert out["checked"] is False and len(out["features"]) == 5
    assert geo.to_local(GPS, *out["features"][0]["geometry"]["coordinates"][0]) == pytest.approx((-5, 5), abs=0.01)


def test_an_entry_without_a_type_is_an_area_and_short_or_odd_entries_are_skipped():
    data = _reply()["data"]
    fill = {k: v for k, v in data["cleanPathProgress"][2].items() if k != "type"}
    data["cleanPathProgress"] = [fill, "junk", _entry(11, 3, _path((1, 1)))]
    out = planned.place_plan_preview(data, MAP, GPS)
    assert [f["properties"]["kind"] for f in out["features"]] == ["fill"]


# -- asking the robot ----------------------------------------------------------------------------------------------
def _asking(tmp_path, replies):
    """A recorder whose robot answers preview_plan_path with `replies` in turn; `sent` records each request."""
    r = _recorder(tmp_path)
    r.map_raw, r.gps_ref, r.plans = MAP, GPS, [dict(p) for p in PLANS]
    sent = []

    async def request(cmd, timeout=15, payload=None, replies_=()):
        sent.append((cmd, payload, timeout))
        return replies.pop(0)
    r.request = request
    return r, sent


def test_the_preview_is_asked_once_and_kept_until_the_map_or_the_plan_changes(tmp_path):
    r, sent = _asking(tmp_path, [_reply() for _ in range(5)])

    async def go():
        out = [await r.preview_plan_path(1, 0), await r.preview_plan_path(1, 0)]
        out.append(await r.preview_plan_path(1, 30))                       # another start point
        r.map_raw = {**MAP, "nogozones": [{"id": 21, "range": _rect(2, 2, 3, 3)}]}
        out.append(await r.preview_plan_path(1, 0))                        # the map changed
        r.plans = [{**PLANS[0], "areaIds": [12, 11]}]
        out.append(await r.preview_plan_path(1, 0))                        # the plan changed
        return out
    out = asyncio.run(go())
    assert [kept for _, _, kept in out] == [False, True, False, False, False]
    assert sent[0] == ("preview_plan_path", {"id": 1, "percent": 0}, 90)
    assert [p["percent"] for _, p, _ in sent] == [0, 30, 0, 0]


def test_two_previews_at_once_send_one_request(tmp_path):
    r, sent = _asking(tmp_path, [_reply()])

    async def go():
        return await asyncio.gather(r.preview_plan_path(1, 0), r.preview_plan_path(1, 0))
    a, b = asyncio.run(go())
    assert len(sent) == 1 and {a[2], b[2]} == {False, True}


def test_a_planning_error_is_a_refusal_with_its_code_and_is_not_kept(tmp_path):
    r, sent = _asking(tmp_path, [{"topic": "preview_plan_path", "state": -5, "msg": "", "data": {"state": 17}},
                                 _reply()])
    with pytest.raises(PlanPreviewRefused, match="planning error 17"):
        asyncio.run(r.preview_plan_path(1, 0))
    assert asyncio.run(r.preview_plan_path(1, 0))[2] is False and len(sent) == 2


def test_an_answer_for_another_plan_is_not_used(tmp_path):
    r, _ = _asking(tmp_path, [_reply(pid=2)])
    with pytest.raises(ValueError, match="plan 2"):
        asyncio.run(r.preview_plan_path(1, 0))
    assert not r._plan_previews


def test_a_check_that_says_no_sends_nothing_but_a_kept_preview_is_still_shown(tmp_path):
    r, sent = _asking(tmp_path, [_reply()])
    with pytest.raises(PlanPreviewRefused, match="running"):
        asyncio.run(r.preview_plan_path(1, 0, check=lambda: "a plan is running"))
    assert not sent
    asyncio.run(r.preview_plan_path(1, 0))
    assert asyncio.run(r.preview_plan_path(1, 0, check=lambda: "a plan is running"))[2] is True


# -- the route -----------------------------------------------------------------------------------------------------
def _route(tmp_path, replies, active=False, run_id=None):
    r, sent = _asking(tmp_path, replies)

    async def reload_plans():
        return r.plans
    r.reload_plans = reload_plans
    r.plan_active = lambda ts=None: active
    r.run_id = run_id
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=r))), sent


def test_the_route_returns_the_whole_route_with_its_transit(tmp_path):
    req, sent = _route(tmp_path, [_reply()])
    out = asyncio.run(main.plan_preview(req, 1, None))
    assert out["name"] == "Both lawns" and out["percent"] == 0 and out["kept"] is False and out["checked"] is True
    assert [a["name"] for a in out["areas"]] == ["North lawn", "South lawn"] and out["missing"] == []
    assert out["transit_m"] == pytest.approx(sum(f["properties"]["length_m"] for f in out["route"]["features"]
                                                 if f["properties"]["transit"]), abs=0.1)
    assert out["transit_m"] > 10 and out["length_m"] > out["transit_m"] and out["total_time_s"] == 1500
    assert len(sent) == 1


def test_the_route_names_an_area_the_robot_left_out(tmp_path):
    reply = _reply()
    reply["data"]["cleanPathProgress"] = [e for e in reply["data"]["cleanPathProgress"] if e["id"] != 12]
    req, _ = _route(tmp_path, [reply])
    out = asyncio.run(main.plan_preview(req, 1, {"percent": 40}))
    assert out["percent"] == 40 and [m["name"] for m in out["missing"]] == ["South lawn"]


@pytest.mark.parametrize("active, run_id, why", [(True, None, "running"), (False, 7, "running"),
                                                 (None, None, "unknown")])
def test_the_route_does_not_ask_while_a_plan_runs_or_that_is_unknown(tmp_path, active, run_id, why):
    req, sent = _route(tmp_path, [_reply()], active=active, run_id=run_id)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.plan_preview(req, 1, None))
    assert exc.value.status_code == 409 and why in exc.value.detail and not sent


@pytest.mark.parametrize("percent", [-1, 100, 12.5, "10", True])
def test_the_route_refuses_a_start_point_it_would_not_send(tmp_path, percent):
    req, sent = _route(tmp_path, [_reply()])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.plan_preview(req, 1, {"percent": percent}))
    assert exc.value.status_code == 400 and not sent


def test_the_route_says_when_the_route_does_not_fit_the_map(tmp_path):
    reply = _reply()
    for e in reply["data"]["cleanPathProgress"]:
        e["path"] = [{**p, "y": p["y"] + 400} for p in e["path"]]
    req, _ = _route(tmp_path, [reply])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.plan_preview(req, 1, None))
    assert exc.value.status_code == 502 and "map" in exc.value.detail


def test_an_unknown_plan_is_not_asked_for(tmp_path):
    req, sent = _route(tmp_path, [_reply()])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.plan_preview(req, 9, None))
    assert exc.value.status_code == 404 and not sent


# -- the demo robot ------------------------------------------------------------------------------------------------
def test_the_demo_robot_previews_a_plan_with_the_driving_between_its_areas(tmp_path):
    r = _recorder(tmp_path)

    async def go():
        r.loop = asyncio.get_running_loop()
        r.transport = dr.DemoTransport(dr.DEMO_SN, r._from_thread, dr.DemoRobot(time.time(), plan_id=0))
        r.transport.connected = True
        consume = asyncio.create_task(r._consume())

        async def ticking():
            while True:
                r.transport.tick(time.time())
                await asyncio.sleep(0.01)
        ticker = asyncio.create_task(ticking())
        try:
            await r.refresh_map()
            return await r.preview_plan_path(1, 0), await r.preview_plan_path(1, 50)
        finally:
            ticker.cancel()
            consume.cancel()
    (whole, _, _), (half, _, _) = asyncio.run(go())
    entries = whole["cleanPathProgress"]
    assert [(e["id"], e["type"]) for e in entries] == [(a, t) for a in (11, 12, 13) for t in (3, 1, 0)]
    for a, b in zip(entries, entries[1:]):                     # one continuous drive
        assert (a["path"][-1]["x"], a["path"][-1]["y"]) == (b["path"][0]["x"], b["path"][0]["y"])
    out = planned.place_plan_preview(whole, r.map_raw, r.gps_ref)
    assert out["checked"] and sum(f["properties"]["transit"] for f in out["features"]) == 3
    assert len(half["cleanPathProgress"]) < len(entries) and half["cleanPathProgress"][-1]["id"] == 13
