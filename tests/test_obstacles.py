"""The Obstacles map layer (#234): get_grid_map_mirror's answer parsed as the app reads it ([static read], app 3.20.2,
docs/dev/protocol.md → Detected obstacles), drawn in its area's frame, read only when asked and one read at a time.
Every reply here is synthetic: the demo robot's, or one made up in the test."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import demo_robot as dr, geo, main
from app.commands import READ_ONLY_COMMANDS
from app.recorder import OBSTACLES_CMD, SESSION_SKIP_REPLIES, parse_obstacles
from tests.test_demo_robot import _recorder

SQUARE = [{"x": 0.0, "y": 0.0, "phi": 0.0}, {"x": 1.0, "y": 0.0, "phi": 0.0}, {"x": 1.0, "y": 1.0, "phi": 0.0},
          {"x": 0.0, "y": 1.0, "phi": 0.0}]


def test_the_read_is_a_read_request():
    assert OBSTACLES_CMD == "get_grid_map_mirror" and OBSTACLES_CMD in READ_ONLY_COMMANDS
    assert "ignore_obstacles" not in READ_ONLY_COMMANDS          # the app's write stays out


# -- the reply ---------------------------------------------------------------------------------------------------
def test_an_obstacle_takes_the_apps_defaults_for_what_it_leaves_out():
    items, error = parse_obstacles({"state": 0, "msg": "", "data": [{"id": 4, "range": SQUARE}]})
    assert error is None
    assert items == [{"id": 4, "state": 0, "on": False, "area_id": 0, "label": 0,
                      "range": [{"x": p["x"], "y": p["y"]} for p in SQUARE]}]


def test_state_1_is_on_and_anything_else_is_off():
    data = [{"id": 1, "state": 1, "range": SQUARE}, {"id": 2, "state": 0, "range": SQUARE},
            {"id": 3, "state": 7, "range": SQUARE}, {"id": 4, "state": True, "range": SQUARE}]
    items, _ = parse_obstacles({"state": 0, "data": data})
    assert [(o["id"], o["on"]) for o in items] == [(1, True), (2, False), (3, False), (4, False)]


def test_an_obstacle_needs_three_usable_points_and_a_whole_number_id():
    data = [{"id": 1, "range": SQUARE[:2]},                                            # two points: dropped
            {"id": 2, "range": SQUARE[:2] + [{"x": float("nan"), "y": 1.0}, {"y": 2.0}, "x"]},  # still two usable
            {"id": "3", "range": SQUARE}, {"id": True, "range": SQUARE}, {"range": SQUARE},   # no usable id
            {"id": 6, "range": SQUARE[:3]}, "junk", None]
    items, error = parse_obstacles({"state": 0, "data": data})
    assert error is None and [o["id"] for o in items] == [6]


def test_data_sent_as_json_text_is_read_too():
    items, _ = parse_obstacles({"state": 0, "data": '[{"id": 9, "state": 1, "area_id": 2, "range": '
                                                    '[{"x": 0, "y": 0}, {"x": 2, "y": 0}, {"x": 0, "y": 2}]}]'})
    assert [(o["id"], o["on"], o["area_id"]) for o in items] == [(9, True, 2)]


@pytest.mark.parametrize("body, why", [({"state": -1, "msg": "busy", "data": None}, "busy"),
                                       ({"state": 3, "data": []}, "the robot answered state 3"),
                                       ({"state": 0, "data": {"id": 1}}, "the reply holds no obstacle list"),
                                       ("nonsense", "no reply")])
def test_a_refused_or_odd_reply_is_an_error_not_an_empty_list(body, why):
    assert parse_obstacles(body) == ([], why)


def test_an_empty_list_is_no_obstacles():
    assert parse_obstacles({"state": 0, "msg": "", "data": []}) == ([], None)


# -- on the map --------------------------------------------------------------------------------------------------
def test_an_obstacle_is_drawn_in_the_frame_of_its_area():
    area_ref = (45.6, -122.68)
    raw = {"areas": [{"id": 5, "name": "Side strip", "ref": {"latitude": area_ref[0], "longitude": area_ref[1]}}]}
    items, _ = parse_obstacles({"state": 0, "data": [{"id": 1, "state": 1, "area_id": 5, "range": SQUARE},
                                                     {"id": 2, "area_id": 99, "range": SQUARE}]})
    fc = geo.obstacles_to_geojson(items, raw, (45.0, -122.0))
    inside, orphan = fc["features"]
    assert inside["geometry"]["coordinates"][0][0] == geo.to_lonlat(area_ref, 0.0, 0.0)
    assert inside["properties"] == {"kind": "obstacle", "id": 1, "state": 1, "on": True, "area_id": 5,
                                   "area": "Side strip", "points": 4, "area_m2": 1.0}
    assert orphan["geometry"]["coordinates"][0][0] == geo.to_lonlat((45.0, -122.0), 0.0, 0.0)   # the map origin
    assert orphan["properties"]["area"] == "" and orphan["geometry"]["coordinates"][0][-1] == \
        orphan["geometry"]["coordinates"][0][0]                                                    # a closed ring


def test_without_any_reference_nothing_is_drawn():
    items, _ = parse_obstacles({"state": 0, "data": [{"id": 1, "range": SQUARE}]})
    assert geo.obstacles_to_geojson(items, {}, None)["features"] == []


# -- through the recorder and the routes (the demo robot) -------------------------------------------------------
def _with_demo(r, coro_fn):
    """Run coro_fn() with the demo robot answering reads and the recorder consuming, after a first map read."""
    async def go():
        r.loop = asyncio.get_running_loop()
        robot = dr.DemoRobot(time.time(), plan_id=0)
        r.transport = dr.DemoTransport(dr.DEMO_SN, r._from_thread, robot)
        r.transport.connected = True
        consume = asyncio.create_task(r._consume())

        async def ticking():
            while True:
                r.transport.tick(time.time())
                await asyncio.sleep(0.01)
        ticker = asyncio.create_task(ticking())
        try:
            await r.refresh_map()
            if getattr(r, "_switches_task", None):             # the map refresh's own settings read (#156)
                await r._switches_task
            return await coro_fn()
        finally:
            ticker.cancel()
            consume.cancel()
    return asyncio.run(go())


def _rec(tmp_path):
    """A recorder following the demo robot's serial, as the panel does once it knows the robot."""
    r = _recorder(tmp_path)
    r.sn = r._state_sn = dr.DEMO_SN
    return r


def _request(r):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=r)))


def test_nothing_is_shown_before_the_first_read_and_nothing_is_asked(tmp_path):
    r = _rec(tmp_path)
    sent = r.reads_sent
    view = asyncio.run(main.obstacles(_request(r)))
    assert view["read_at"] is None and view["error"] is None and view["count"] == 0 and r.reads_sent == sent


def test_refresh_reads_the_demo_robots_obstacles_once(tmp_path):
    r = _rec(tmp_path)

    async def refresh():
        before = r.reads_sent
        view = await main.obstacles_refresh(_request(r))
        return view, r.reads_sent - before
    view, sent = _with_demo(r, refresh)
    assert sent == 1
    assert view["count"] == 2 and view["on"] == 1 and view["error"] is None and view["read_at"]
    by_id = {f["properties"]["id"]: f["properties"] for f in view["geojson"]["features"]}
    assert by_id[51]["on"] and by_id[51]["area"] == "Front lawn" and not by_id[52]["on"]
    assert 0 < by_id[51]["area_m2"] < 5


def test_the_last_list_outlives_a_restart(tmp_path):
    r = _rec(tmp_path)
    _with_demo(r, r.read_obstacles)
    again = _rec(tmp_path)                            # a new process on the same data
    view = again.obstacles()
    assert view["count"] == 2 and view["read_at"] and again.reads_sent == 0


def test_a_second_refresh_while_one_is_in_flight_is_refused(tmp_path):
    r = _rec(tmp_path)

    async def both():
        tick, r.transport.tick = r.transport.tick, lambda now: None      # the robot is slow to answer
        first = asyncio.create_task(r.read_obstacles())
        await asyncio.sleep(0.05)                     # the first is waiting for its answer
        sent = r.reads_sent
        with pytest.raises(HTTPException) as refused:
            await main.obstacles_refresh(_request(r))
        assert refused.value.status_code == 409 and "already" in refused.value.detail and r.reads_sent == sent
        r.transport.tick = tick
        return await first
    assert _with_demo(r, both)["count"] == 2


def test_no_route_to_the_robot_is_refused_before_anything_is_sent(tmp_path):
    r = _rec(tmp_path)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(main.obstacles_refresh(_request(r)))
    assert refused.value.status_code == 409 and r.reads_sent == 0


def test_a_robot_that_does_not_answer_is_a_timeout_not_a_hang(tmp_path, monkeypatch):
    r = _rec(tmp_path)
    r.can_read = lambda: True
    r._send_read = lambda cmd, payload=None: "demo"          # sent, never answered

    real_wait_for = asyncio.wait_for
    monkeypatch.setattr(asyncio, "wait_for", lambda fut, timeout: real_wait_for(fut, 0.01))

    async def go():
        r.loop = asyncio.get_running_loop()
        with pytest.raises(HTTPException) as refused:
            await main.obstacles_refresh(_request(r))
        return refused.value
    err = asyncio.run(go())
    assert err.status_code == 504 and err.detail == "the robot did not answer in 15 s"
    assert not r.obstacles_reading() and r.obstacles()["read_at"] is None


def test_an_answer_to_the_phone_apps_own_read_is_kept_the_same_way(tmp_path):
    r = _rec(tmp_path)
    r.gps_ref = dr.REF                                # no map read yet: drawn in the map origin
    r._handle(f"snowbot/{dr.DEMO_SN}/device/data_feedback",
              {"topic": OBSTACLES_CMD, "state": 0, "msg": "", "data": dr.detected_obstacles()}, 1_800_000_000.0)
    view = r.obstacles()
    assert view["count"] == 2 and view["read_at"] == 1_800_000_000.0


def _answer(r, body, ts, sn=dr.DEMO_SN):
    r._handle(f"snowbot/{sn}/device/data_feedback", {"topic": OBSTACLES_CMD, **body}, ts)


GOOD = {"state": 0, "msg": "", "data": dr.detected_obstacles()}
T0 = 1_800_000_000.0


@pytest.mark.parametrize("bad, why", [({"state": -1, "msg": "busy", "data": None}, "busy"),
                                      ({"state": 0, "msg": "", "data": {"id": 1}}, "the reply holds no obstacle list")])
def test_a_refused_or_odd_answer_keeps_the_last_good_list_and_says_why(tmp_path, bad, why):
    r = _rec(tmp_path)
    r.gps_ref = dr.REF
    _answer(r, GOOD, T0)
    _answer(r, bad, T0 + 100)
    view = r.obstacles()
    assert view["count"] == 2 and view["read_at"] == T0 and view["error"] == why and view["error_at"] == T0 + 100
    again = _rec(tmp_path)                            # on disk too: the refusal never replaced the list
    again.gps_ref = dr.REF
    view = again.obstacles()
    assert view["count"] == 2 and view["read_at"] == T0
    _answer(r, GOOD, T0 + 200)                        # a good answer again: the error is gone
    view = r.obstacles()
    assert view["error"] is None and view["error_at"] is None and view["read_at"] == T0 + 200


def test_after_a_restart_the_time_is_the_last_answers_even_when_the_list_did_not_change(tmp_path):
    r = _rec(tmp_path)
    _answer(r, GOOD, T0)
    _answer(r, GOOD, T0 + 3600)                       # the same list, read an hour later
    assert _rec(tmp_path).obstacles()["read_at"] == T0 + 3600


def test_another_robots_obstacles_never_stand_for_this_one_after_a_restart_either(tmp_path):
    r = _rec(tmp_path)
    r.gps_ref = dr.REF
    _answer(r, GOOD, T0)
    _answer(r, {"state": -1, "msg": "busy", "data": None}, T0 + 1)
    r._follow("YB0000DEMO0002")                       # another robot from now on
    view = r.obstacles()
    assert view["count"] == 0 and view["read_at"] is None and view["error"] is None
    other = _recorder(tmp_path)                       # restarted, following the other robot
    other.sn = other._state_sn = "YB0000DEMO0002"
    other.gps_ref = dr.REF
    assert other.obstacles()["count"] == 0 and other.obstacles()["read_at"] is None
    unknown = _recorder(tmp_path)                     # no robot followed yet: nothing stands for it
    unknown.gps_ref = dr.REF
    assert unknown.obstacles()["read_at"] is None
    back = _rec(tmp_path)                             # the first robot again: its own list is its own
    back.gps_ref = dr.REF
    assert back.obstacles()["count"] == 2


def test_the_panels_own_read_is_not_recorded_as_an_app_edit():
    assert OBSTACLES_CMD in SESSION_SKIP_REPLIES
