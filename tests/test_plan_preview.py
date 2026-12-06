"""A plan's whole route from the robot (preview_plan_path {id, percent}, #13): every entry placed in one frame with its
kind and the driving between areas marked, asked once and kept until the map, the plan or the head changes or a command
that is not a read is sent, never while a plan runs, and the demo robot answering it. Synthetic yards and replies
only."""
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


def _ref_at(x, y):
    """An area reference point `y` m north (and `x` m west) of the map's."""
    lon, lat = geo.to_lonlat(GPS, x, y)
    return {"latitude": lat, "longitude": lon}


def _up(path, dy):
    return [{**p, "y": p["y"] + dy} for p in path]


# Two areas whose own references are 25 m apart: the map's (A) and one 25 m north of it (B). Both are 20 x 10 m in
# their own frames, so in the map's frame B is 25 m north of A.
TWO = {"areas": [{"id": 1, "name": "A", "ref": _ref_at(0, 0), "range": _rect(0, 0, 20, 10)},
                 {"id": 2, "name": "B", "ref": _ref_at(0, 25), "range": _rect(0, 0, 20, 10)}]}


def _two(b_dy):
    """A's stripes, the drive north and B's stripes, B's moved by `b_dy` from its own frame."""
    entries = [_entry(1, 0, _stripes(0, 20)), _entry(2, 3, _path((10, 9), (10, 26))),
               _entry(2, 0, _up(_stripes(0, 20), b_dy))]
    return {"planId": 1, "cleanPathProgress": entries}


def test_every_area_entry_is_checked_in_its_own_area_when_the_refs_differ():
    """The robot's paths in the map's frame: B's entries, 25 m north, land inside B, so the preview is checked."""
    out = planned.place_plan_preview(_two(25), TWO, GPS)
    assert out["checked"] is True and out["unfit"] == []
    b = out["features"][2]["geometry"]["coordinates"]
    assert geo.to_local(GPS, *b[0])[1] == pytest.approx(26, abs=0.01)


def test_an_area_whose_entries_fall_outside_it_is_named_and_the_preview_is_not_checked():
    """B's entries in B's own frame (y 1..9) fall on A when drawn in the one frame A fits: drawn, but flagged."""
    out = planned.place_plan_preview(_two(0), TWO, GPS)
    assert out["checked"] is False and out["unfit"] == [2] and len(out["features"]) == 3


def test_the_frame_that_fits_every_area_is_chosen_over_the_first_that_fits_one():
    """A large area with its reference 3 m south of the map's fits both frames; only the map's also fits B."""
    big = {"areas": [{"id": 1, "name": "A", "ref": _ref_at(0, -3), "range": _rect(0, 0, 60, 60)},
                     {"id": 2, "name": "B", "ref": _ref_at(0, 70), "range": _rect(0, 0, 10, 10)}]}
    a = _path(*[(x, y) for y in range(5, 51, 5) for x in (5, 55)])
    data = {"planId": 1, "cleanPathProgress": [_entry(1, 0, a), _entry(2, 0, _up(_stripes(0, 10), 70))]}
    out = planned.place_plan_preview(data, big, GPS)
    assert out["checked"] is True and out["unfit"] == []
    assert geo.to_local(GPS, *out["features"][0]["geometry"]["coordinates"][0]) == pytest.approx((5, 5), abs=0.01)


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


@pytest.mark.parametrize("cmd, forgets", [("save_mower_area_params", True), ("start_plan", True), ("cmd_vel", True),
                                           ("read_mower_area_params", False), ("get_device_msg", False),
                                           ("preview_plan_path", False), ("set_working_state", False)])
def test_a_command_of_the_panels_that_is_not_a_read_forgets_the_kept_previews(tmp_path, cmd, forgets):
    """An area's settings (edge laps, angle) are not in the map, so a write of any kind makes the kept route stale."""
    r, sent = _asking(tmp_path, [_reply(), _reply()])
    asyncio.run(r.preview_plan_path(1, 0))
    r.mark_sent(cmd)
    assert asyncio.run(r.preview_plan_path(1, 0))[2] is (not forgets) and len(sent) == (2 if forgets else 1)


@pytest.mark.parametrize("cmd, forgets", [("save_mower_area_params", True), ("del_nogozone", True),
                                           ("read_mower_area_params", False), ("heart_beat", False),
                                           ("set_working_state", False)])
def test_another_clients_command_that_is_not_a_read_forgets_the_kept_previews(tmp_path, cmd, forgets):
    r, sent = _asking(tmp_path, [_reply(), _reply()])
    asyncio.run(r.preview_plan_path(1, 0))
    r._handle(f"snowbot/YB0000DEMO0001/app/{cmd}", {"id": 11}, time.time(), ours=False)
    assert asyncio.run(r.preview_plan_path(1, 0))[2] is (not forgets)


def test_the_panels_own_echo_forgets_nothing_more(tmp_path):
    r, sent = _asking(tmp_path, [_reply()])
    asyncio.run(r.preview_plan_path(1, 0))
    r._handle("snowbot/YB0000DEMO0001/app/read_mower_area_params", {"id": 11}, time.time(), ours=True)
    assert asyncio.run(r.preview_plan_path(1, 0))[2] is True


def test_a_head_change_asks_again(tmp_path):
    r, sent = _asking(tmp_path, [_reply(), _reply()])
    r.head_type = 1
    asyncio.run(r.preview_plan_path(1, 0))
    r.head_type = 5
    assert asyncio.run(r.preview_plan_path(1, 0))[2] is False and len(sent) == 2


def test_fresh_asks_the_robot_whatever_is_kept_and_keeps_the_new_answer(tmp_path):
    r, sent = _asking(tmp_path, [_reply(), _reply(totalTime=900)])
    asyncio.run(r.preview_plan_path(1, 0))
    data, _, kept = asyncio.run(r.preview_plan_path(1, 0, fresh=True))
    assert kept is False and data["totalTime"] == 900 and len(sent) == 2
    assert asyncio.run(r.preview_plan_path(1, 0))[0]["totalTime"] == 900


@pytest.mark.parametrize("meanwhile", ["write", "foreign preview"])
def test_a_reply_is_shown_but_not_kept_when_something_happened_during_the_wait(tmp_path, meanwhile):
    r, sent = _asking(tmp_path, [_reply(), _reply()])
    plain = r.request

    async def request(cmd, timeout=15, payload=None, replies_=()):
        if meanwhile == "write":
            r.mark_sent("save_mower_area_params")
        else:              # the official app asks for the same plan's preview: its reply comes on the same topic
            r._handle("snowbot/YB0000DEMO0001/app/preview_plan_path", {"id": 1, "percent": 50}, time.time(),
                      ours=False)
        return await plain(cmd, timeout, payload, replies_)
    r.request = request
    data, _, kept = asyncio.run(r.preview_plan_path(1, 0))
    assert data["planId"] == 1 and kept is False and not r._plan_previews
    r.request = plain
    assert asyncio.run(r.preview_plan_path(1, 0))[2] is False and len(sent) == 2


def test_preview_replies_are_shown_live_but_not_versioned(tmp_path):
    r = _recorder(tmp_path)
    for topic in ("preview_plan_path", "preview_snowbot_area_path"):
        r._handle("snowbot/YB0000DEMO0001/device/data_feedback", {**_reply(), "topic": topic}, time.time())
        assert topic in r.replies and r.store.latest_version(f"reply:{topic}") is None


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
    entries = [e for e in reply["data"]["cleanPathProgress"] if e["id"] != 12]
    entries.append(_entry(12, 4, _path((40, 5), (41, 5))))           # not one of the area's own passes
    reply["data"]["cleanPathProgress"] = entries
    req, _ = _route(tmp_path, [reply])
    out = asyncio.run(main.plan_preview(req, 1, None))
    assert [m["name"] for m in out["missing"]] == ["South lawn"] and [a["id"] for a in out["areas"]] == [11]


def test_from_a_later_start_point_the_areas_left_out_are_not_missing(tmp_path):
    reply = _reply()
    reply["data"]["cleanPathProgress"] = [e for e in reply["data"]["cleanPathProgress"] if e["id"] != 11]
    req, _ = _route(tmp_path, [reply])
    out = asyncio.run(main.plan_preview(req, 1, {"percent": 40}))
    assert out["percent"] == 40 and out["missing"] == [] and [a["id"] for a in out["areas"]] == [12]


def test_an_areas_length_counts_only_its_edge_laps_and_stripes(tmp_path):
    req, _ = _route(tmp_path, [_reply()])
    out = asyncio.run(main.plan_preview(req, 1, None))
    feats = [f["properties"] for f in out["route"]["features"]]
    own = sum(p["length_m"] for p in feats if p["id"] == 11 and p["type"] in (0, 1))
    assert out["areas"][0]["length_m"] == pytest.approx(own, abs=0.1)


def test_an_unexpected_failure_is_a_502_naming_it(tmp_path):
    req, _ = _route(tmp_path, [])

    async def broken(*a, **k):
        raise KeyError("x")
    req.app.state.rec.preview_plan_path = broken
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.plan_preview(req, 1, None))
    assert exc.value.status_code == 502 and "KeyError" in exc.value.detail


@pytest.mark.parametrize("fresh", [1, "yes", None])
def test_the_route_refuses_a_fresh_that_is_not_true_or_false(tmp_path, fresh):
    req, sent = _route(tmp_path, [_reply()])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.plan_preview(req, 1, {"fresh": fresh}))
    assert exc.value.status_code == 400 and not sent


def test_preview_again_asks_the_robot_and_a_kept_one_says_when_it_was_asked(tmp_path):
    req, sent = _route(tmp_path, [_reply(), _reply()])
    first = asyncio.run(main.plan_preview(req, 1, None))
    kept = asyncio.run(main.plan_preview(req, 1, None))
    again = asyncio.run(main.plan_preview(req, 1, {"fresh": True}))
    assert (first["kept"], kept["kept"], again["kept"]) == (False, True, False) and len(sent) == 2
    assert kept["asked_at"] == first["asked_at"] and again["asked_at"] >= first["asked_at"]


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
