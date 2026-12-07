"""Route pattern and Boundary obstacle avoidance in an area's mow settings (#14), from a static read of the Yarbo app
(docs/dev/map-writes.md): how they are worked out from the robot's values, what a save sends, and what goes back when
the robot keeps something else. Uses the fake robot of tests/test_area_settings.py. Synthetic values only."""
import asyncio

import pytest
from fastapi import HTTPException

from app import areasettings as aset, main, mapwrite as mw
from tests.test_area_settings import READ, LabelRec, SettingsRobot, _request, run
from tests.test_area_writes import writer
from tests.test_mapstudio import REF, sample_map

PARALLEL, SPIRAL, CHECKERBOARD, DIAMOND, ADAPTIVE = 0, 1, 2, 3, 4


def robot_with(algorithm=0, **params):
    robot = SettingsRobot(sample_map())
    next(a for a in robot.map["areas"] if a["id"] == 1)["algorithm_type"] = algorithm
    for k, v in params.items():
        aset._put(robot.params[1], k, v)
    return robot


def area_saves(robot):
    return [p for c, p in robot.sent if c == mw.AREA_SAVE]


# -- reading ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("algorithm, step, mode, pattern", [
    (0, 90, 2, CHECKERBOARD), (0, 60, 2, DIAMOND), (0, 0, 0, PARALLEL), (0, 90, 0, PARALLEL), (0, 45, 2, PARALLEL),
    (0, 10, 1, PARALLEL), (1, 90, 2, SPIRAL), (4, 0, 0, ADAPTIVE), (2, 0, 0, None), (7, 0, 0, None), (None, 0, 0, None),
    (True, 0, 0, None)])
def test_the_pattern_is_worked_out_as_the_app_does(algorithm, step, mode, pattern):
    assert aset.route_pattern(algorithm, {"auto_step_angle": step, "parallel_offset_mode": mode}) == pattern


def test_boundary_avoidance_is_the_edge_bit_on_the_mower_pro_and_its_own_switch_on_the_other_mowers():
    assert aset.boundary_avoidance({**READ, "m1pro_sensor_switch": 139}, aset.MOWER_PRO) is False    # bit 4 clear
    assert aset.boundary_avoidance({**READ, "m1pro_sensor_switch": 187}, aset.MOWER_PRO) is True
    assert aset.boundary_avoidance({**READ, "edge_bypass_sw": True}, aset.MOWER) is True
    assert aset.boundary_avoidance({**READ, "edge_bypass_sw": False}, aset.MOWER) is False
    assert aset.boundary_avoidance(READ, None) is None and aset.boundary_avoidance(READ, 1) is None


def test_boundary_avoidance_is_editable_only_once_a_mower_head_is_known():
    field = lambda head: next(f for f in aset.fields_for(head) if f["key"] == "boundary_avoidance")   # noqa: E731
    assert field(aset.MOWER_PRO)["editable"] and field(aset.MOWER)["editable"]
    assert not field(None)["editable"] and not field(1)["editable"]
    with pytest.raises(ValueError, match="mower head"):
        aset.payload(READ, {"boundary_avoidance": True}, 1)
    pattern = next(f for f in aset.AREA_FIELDS if f["key"] == "route_pattern")
    assert pattern["options"] == aset.ROUTE_PATTERNS and pattern["editable"]
    assert not [f for f in aset.AREA_FIELDS if f["control"] == "pending"]


# -- what a save sends -----------------------------------------------------------------------------------------------
def test_checkerboard_and_diamond_set_the_step_and_offset_mode_on_a_parallel_area(tmp_path):
    robot = robot_with(0, auto_step_angle=0, parallel_offset_mode=0)
    _, r = run(robot, tmp_path, {"route_pattern": DIAMOND})
    assert r["ok"], r
    save = robot.sent[0][1]
    assert (save["auto_step_angle"], save["parallel_offset_mode"]) == (60, 2)
    assert area_saves(robot)[0]["algorithm_type"] == 0                              # still 0 on the area
    assert (r["before"]["route_pattern"], r["after"]["route_pattern"]) == (PARALLEL, DIAMOND)


def test_parallel_after_checkerboard_switches_the_rotation_off_so_it_reads_back_as_parallel(tmp_path):
    robot = robot_with(0)                                                         # READ: step 90, mode 2
    _, r = run(robot, tmp_path, {"route_pattern": PARALLEL})
    assert r["ok"], r
    assert (robot.params[1]["auto_step_angle"], robot.params[1]["parallel_offset_mode"]) == (0, 0)
    assert r["after"]["route_pattern"] == PARALLEL and set(r["changed"]) == {"auto_step_angle", "parallel_offset_mode"}


def test_parallel_from_spiral_keeps_a_rotation_that_is_not_checkerboard_or_diamond(tmp_path):
    robot = robot_with(1, auto_step_angle=45, parallel_offset_mode=2)
    _, r = run(robot, tmp_path, {"route_pattern": PARALLEL})
    assert r["ok"], r
    assert robot.params[1]["auto_step_angle"] == 45 and area_saves(robot)[0]["algorithm_type"] == 0
    assert next(a for a in robot.map["areas"] if a["id"] == 1)["algorithm_type"] == 0


def test_undo_back_to_parallel_puts_back_the_rotation_it_had(tmp_path):
    robot = robot_with(0, auto_step_angle=45, parallel_offset_mode=2)            # Parallel, turned 45° a mow
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"route_pattern": CHECKERBOARD}, robot.read, REF))
    assert r["ok"] and robot.params[1]["auto_step_angle"] == 90, r
    back = asyncio.run(aset.write(w, 1, {"route_pattern": r["before"]["route_pattern"]}, robot.read, REF,
                                  undo=r["undo"]))
    assert back["ok"] and back["after"]["route_pattern"] == PARALLEL, back
    assert (robot.params[1]["auto_step_angle"], robot.params[1]["parallel_offset_mode"]) == (45, 2)
    again = asyncio.run(aset.write(w, 1, {"route_pattern": CHECKERBOARD}, robot.read, REF))
    plain = asyncio.run(aset.write(w, 1, {"route_pattern": PARALLEL}, robot.read, REF))     # not an Undo: off
    assert again["ok"] and plain["ok"] and robot.params[1]["auto_step_angle"] == 0


@pytest.mark.parametrize("pattern", [SPIRAL, ADAPTIVE])
def test_undo_back_to_spiral_or_adaptive_puts_back_the_rotation_it_had(tmp_path, pattern):
    robot = robot_with(pattern, auto_step_angle=45, parallel_offset_mode=2, **{"first_clean_params.turn_type": 1})
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"route_pattern": CHECKERBOARD}, robot.read, REF))
    assert r["ok"] and robot.params[1]["auto_step_angle"] == 90, r
    back = asyncio.run(aset.write(w, 1, {"route_pattern": pattern}, robot.read, REF, undo=r["undo"]))
    assert back["ok"] and back["after"]["route_pattern"] == pattern, back
    assert (robot.params[1]["auto_step_angle"], robot.params[1]["parallel_offset_mode"]) == (45, 2)
    asyncio.run(aset.write(w, 1, {"route_pattern": CHECKERBOARD}, robot.read, REF))
    plain = asyncio.run(aset.write(w, 1, {"route_pattern": pattern}, robot.read, REF))     # not an Undo: as the app
    assert plain["ok"] and robot.params[1]["auto_step_angle"] == 90


def test_undo_never_takes_back_a_rotation_that_would_read_as_another_pattern(tmp_path):
    robot = robot_with(0)                                                         # Checkerboard: 90 and 2
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"route_pattern": DIAMOND}, robot.read, REF))
    back = asyncio.run(aset.write(w, 1, {"route_pattern": PARALLEL}, robot.read, REF, undo=r["undo"]))
    assert back["ok"] and (robot.params[1]["auto_step_angle"], robot.params[1]["parallel_offset_mode"]) == (0, 0)


def test_undo_of_leaving_spiral_with_a_new_angle_puts_both_back(tmp_path):
    robot = robot_with(1, **{"first_clean_params.turn_type": 1, "first_clean_params.route_angle": 30})
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"route_pattern": PARALLEL, "first_clean_params.route_angle": 45}, robot.read, REF))
    assert r["ok"], r
    undo = {"route_pattern": SPIRAL, "first_clean_params.route_angle": 30}            # what the page sends back
    back = asyncio.run(aset.write(w, 1, undo, robot.read, REF, undo=r["undo"]))
    assert back["ok"] and back["after"]["route_pattern"] == SPIRAL, back
    assert robot.params[1]["first_clean_params"]["route_angle"] == 30
    asyncio.run(aset.write(w, 1, {"route_pattern": PARALLEL, "first_clean_params.route_angle": 45}, robot.read, REF))
    with pytest.raises(ValueError, match="route angle"):                          # only the kept angle
        asyncio.run(aset.write(w, 1, {"route_pattern": SPIRAL, "first_clean_params.route_angle": 60}, robot.read, REF,
                               undo=r["undo"]))


def test_spiral_and_adaptive_go_on_the_areas_own_record(tmp_path):
    for pattern in (SPIRAL, ADAPTIVE):
        robot = robot_with(0, **{"first_clean_params.turn_type": 1})
        store, r = run(robot, tmp_path, {"route_pattern": pattern})
        assert r["ok"], r
        assert [c for c, _ in robot.sent] == [aset.SAVE, mw.AREA_SAVE, "upload_cloud_map_backup"]
        assert robot.sent[0][1]["auto_step_angle"] == 90                          # the settings as read, as the app
        assert area_saves(robot)[0]["algorithm_type"] == pattern
        assert set(area_saves(robot)[0]) <= set(mw.AREA_KEYS)
        assert r["after"]["route_pattern"] == pattern
        ev = next(e for e in store.events(5) if e["kind"] == "area_settings_written")
        assert f"algorithm_type 0 -> {pattern}" in ev["detail"]


def test_spiral_and_u_turn_refuse_each_other_before_anything_is_sent(tmp_path):
    robot = robot_with(0, **{"first_clean_params.turn_type": 2})
    with pytest.raises(ValueError, match="U-Turn"):
        run(robot, tmp_path, {"route_pattern": SPIRAL})
    robot = robot_with(1, **{"first_clean_params.turn_type": 1})
    with pytest.raises(ValueError, match="U-Turn"):
        run(robot, tmp_path, {"first_clean_params.turn_type": 2})
    assert robot.sent == []
    robot = robot_with(0, **{"first_clean_params.turn_type": 2})                    # both in one save: allowed
    _, r = run(robot, tmp_path, {"route_pattern": SPIRAL, "first_clean_params.turn_type": 1})
    assert r["ok"], r


def test_spiral_keeps_the_route_angle_as_the_app_does(tmp_path):
    robot = robot_with(0, **{"first_clean_params.turn_type": 1})
    with pytest.raises(ValueError, match="route angle"):
        run(robot, tmp_path, {"route_pattern": SPIRAL, "first_clean_params.route_angle": 45})
    assert robot.sent == []


def test_a_pattern_the_app_does_not_list_is_read_only(tmp_path):
    robot = robot_with(7)
    with pytest.raises(ValueError, match="not one the app lists"):
        run(robot, tmp_path, {"route_pattern": PARALLEL})
    for bad in (5, -1, True, "1", 1.5):
        with pytest.raises(ValueError, match="one of"):
            run(robot_with(0), tmp_path, {"route_pattern": bad})
    _, r = run(robot, tmp_path, {"edge_circles": 3})                             # other settings still save
    assert r["ok"] and area_saves(robot)[0]["algorithm_type"] == 7


def test_nothing_is_sent_when_the_pattern_is_already_the_one_picked(tmp_path):
    robot = robot_with(0)
    _, r = run(robot, tmp_path, {"route_pattern": CHECKERBOARD})
    assert r["ok"] and r["unchanged"] and robot.sent == [] and r["before"]["route_pattern"] == CHECKERBOARD


# -- when the robot keeps something else -----------------------------------------------------------------------------
class StubbornArea(SettingsRobot):
    """Answers the area save but keeps the area's pattern."""
    def _apply(self, cmd, payload):
        if cmd == mw.AREA_SAVE and "algorithm_type" in payload:
            area = next(a for a in self.map["areas"] if a["id"] == payload["id"])
            payload = {**payload, "algorithm_type": area["algorithm_type"]}
        return super()._apply(cmd, payload)


def test_a_pattern_the_robot_did_not_keep_puts_the_settings_and_the_area_back(tmp_path):
    robot = StubbornArea(sample_map())
    robot.params[1]["first_clean_params"]["turn_type"] = 1
    _, r = run(robot, tmp_path, {"route_pattern": SPIRAL, "edge_circles": 3})
    assert not r["ok"] and "algorithm_type" in r["error"] and r["rollback_ok"], r
    assert robot.params[1]["edge_circles"] == 4                                  # the settings went back too
    assert area_saves(robot)[-1]["algorithm_type"] == 0


def test_a_failed_pattern_on_an_area_on_its_defaults_restores_them_and_the_areas_record(tmp_path):
    robot = StubbornArea(sample_map(), defaults=True)
    _, r = run(robot, tmp_path, {"route_pattern": ADAPTIVE})
    assert not r["ok"] and r["rollback_ok"], r
    cmds = [c for c, _ in robot.sent]
    assert cmds[-2:] == [aset.RESTORE, mw.AREA_SAVE] and 1 not in robot.params


def test_an_area_record_that_cant_be_read_back_leaves_the_save_unverified(tmp_path):
    robot = robot_with(0, **{"first_clean_params.turn_type": 1})
    store, w = writer(robot, tmp_path)
    real, calls = robot.read_areas, []

    async def flaky():
        calls.append(1)
        if len(calls) > 1:
            raise TimeoutError("read_all_clean_area")
        return await real()
    w.read_areas = flaky
    r = asyncio.run(aset.write(w, 1, {"route_pattern": SPIRAL}, robot.read, REF))
    assert not r["ok"] and r["unverified"] and "own record" in r["error"], r


# -- Boundary obstacle avoidance -------------------------------------------------------------------------------------
def test_on_the_mower_pro_the_switch_sets_the_edge_bits_and_copies_the_vision_level():
    on = aset.payload(READ, {"boundary_avoidance": True}, 1, head=aset.MOWER_PRO)      # 139: area vision level 2
    assert on["m1pro_sensor_switch"] == 0b10111011 and on["sensor_switch"] == 8 and on["edge_bypass_sw"] is True
    off = aset.payload({**READ, "m1pro_sensor_switch": 0b11111011}, {"boundary_avoidance": False}, 1,
                       head=aset.MOWER_PRO)
    assert off["m1pro_sensor_switch"] == 0b11001011                              # bits 4-5 cleared, 6-7 kept
    none = aset.payload({**READ, "m1pro_sensor_switch": 0b00000011}, {"boundary_avoidance": True}, 1,
                        head=aset.MOWER_PRO)
    assert none["m1pro_sensor_switch"] == 0b00110011                             # no area level to copy


def test_on_the_other_mowers_the_switch_is_its_own_field_and_the_bits_stay():
    out = aset.payload(READ, {"boundary_avoidance": False}, 1, head=aset.MOWER)
    assert out["edge_bypass_sw"] is False and out["m1pro_sensor_switch"] == 139 and out["sensor_switch"] == 8
    with pytest.raises(ValueError, match="true or false"):
        aset.payload(READ, {"boundary_avoidance": 1}, 1, head=aset.MOWER)


def test_a_new_avoidance_mode_moves_the_boundary_level_too_while_boundary_avoidance_is_on():
    on = {**READ, "m1pro_sensor_switch": 0b10111011}                             # boundary on, both levels 2
    out = aset.payload(on, {"avoidance_level": 0}, 1, head=aset.MOWER_PRO)        # Sensitive: level 3
    assert out["m1pro_sensor_switch"] == 0b11111111 and out["sensor_switch"] == 12
    out = aset.payload(READ, {"avoidance_level": 0}, 1, head=aset.MOWER_PRO)       # boundary off: 6-7 stay
    assert out["m1pro_sensor_switch"] == 143


def test_a_boundary_save_reads_back_and_offers_its_undo(tmp_path):
    robot = robot_with(0)
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"boundary_avoidance": True}, robot.read, REF, head=aset.MOWER_PRO))
    assert r["ok"] and r["before"]["boundary_avoidance"] is False and r["after"]["boundary_avoidance"] is True, r
    back = asyncio.run(aset.write(w, 1, {"boundary_avoidance": r["before"]["boundary_avoidance"]}, robot.read, REF,
                                  head=aset.MOWER_PRO, undo=r["undo"]))
    assert back["ok"] and robot.params[1]["m1pro_sensor_switch"] == 0b10001011     # 6-7 keep the copied level
    stored = store.version(store.versions_like("area_params:1")[0]["id"])["json"]["settings"]
    assert "route_pattern" not in stored and "boundary_avoidance" not in stored  # the page's view is never kept


def test_undo_puts_back_the_boundary_level_bits_as_they_were(tmp_path):
    robot = robot_with(0, m1pro_sensor_switch=0b11001011)                       # off, boundary level 3 kept
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"boundary_avoidance": True}, robot.read, REF, head=aset.MOWER_PRO))
    assert r["ok"] and robot.params[1]["m1pro_sensor_switch"] == 0b10111011, r   # level 2 copied in
    back = asyncio.run(aset.write(w, 1, {"boundary_avoidance": False}, robot.read, REF, head=aset.MOWER_PRO,
                                  undo=r["undo"]))
    assert back["ok"] and robot.params[1]["m1pro_sensor_switch"] == 0b11001011, back
    robot = robot_with(0, m1pro_sensor_switch=0b01111011)                       # on, boundary level 1, area 2
    store, w = writer(robot, tmp_path / "b")
    r = asyncio.run(aset.write(w, 1, {"avoidance_level": 0}, robot.read, REF, head=aset.MOWER_PRO))
    assert r["ok"] and robot.params[1]["m1pro_sensor_switch"] == 0b11111111, r
    back = asyncio.run(aset.write(w, 1, {"avoidance_level": 1}, robot.read, REF, head=aset.MOWER_PRO, undo=r["undo"]))
    assert back["ok"] and robot.params[1]["m1pro_sensor_switch"] == 0b01111011, back


# -- the routes ------------------------------------------------------------------------------------------------------
def test_the_page_gets_both_settings_and_a_lock_for_a_pattern_it_cant_read(tmp_path):
    rec = LabelRec(tmp_path, [3], records={1: {"id": 1, "labels": [3], "algorithm_type": 0}})
    rec.head_type = aset.MOWER_PRO
    got = asyncio.run(main.area_settings(_request(rec), 1))
    assert got["settings"]["route_pattern"] == CHECKERBOARD and got["settings"]["boundary_avoidance"] is False
    assert "route_pattern" not in got["locks"]
    assert next(f for f in got["fields"] if f["key"] == "boundary_avoidance")["editable"]
    odd = LabelRec(tmp_path, [3], records={1: {"id": 1, "labels": [3], "algorithm_type": 9}})
    assert "not one the app lists" in asyncio.run(main.area_settings(_request(odd), 1))["locks"]["route_pattern"]
    stale = LabelRec(tmp_path, [3], records={1: {"id": 1, "labels": [3], "algorithm_type": 0}})
    stale.map_raw["areas"][0]["algorithm_type"] = 1                              # the panel's map is older
    assert asyncio.run(main.area_settings(_request(stale), 1))["settings"]["route_pattern"] == CHECKERBOARD
    fallback = LabelRec(tmp_path, [3])
    fallback.map_raw["areas"][0]["algorithm_type"] = 4                           # no record read: the map's value
    assert asyncio.run(main.area_settings(_request(fallback), 1))["settings"]["route_pattern"] == ADAPTIVE
    unread = LabelRec(tmp_path, [3])                                              # the record can't be read
    got = asyncio.run(main.area_settings(_request(unread), 1))
    assert "could not read" in got["locks"]["route_pattern"] and got["settings"]["route_pattern"] is None
    assert got["settings"]["boundary_avoidance"] is None                         # no mower head seen


def test_a_boundary_save_is_refused_when_the_mower_head_changed_since_the_page_read(tmp_path, monkeypatch):
    rec = LabelRec(tmp_path, [3])
    rec.head_type = aset.MOWER
    seen = {}

    async def fake(writer, aid, changes, read, ref, check=None, **kw):
        seen["check"] = check()
        return {"ok": True}
    monkeypatch.setattr(aset, "write", fake)
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_area_settings(_request(rec), 1, {"changes": {"boundary_avoidance": True},
                                                              "mower_head": aset.MOWER_PRO}))
    assert e.value.status_code == 409 and "mower head" in e.value.detail
    asyncio.run(main.put_area_settings(_request(rec), 1, {"changes": {"boundary_avoidance": True},
                                                          "mower_head": aset.MOWER}))
    assert seen["check"] is None
    rec.head_type = aset.MOWER_PRO                                                # a pattern alone needs no head
    asyncio.run(main.put_area_settings(_request(rec), 1, {"changes": {"route_pattern": 1}}))
    assert seen["check"] is None
