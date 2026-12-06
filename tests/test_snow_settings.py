"""The snow blower's settings, read only (app/snowsettings.py, GET /api/snow-settings/{kind}/{id}): the reads come
from a static read of the app (docs/dev/map-writes.md); the answers' shapes from #131 and a docked capture
(docs/dev/protocol.md). Every value here is made up."""
import asyncio
import json
import logging
import re
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import main, robotbody, snowsettings as ss
from app.commands import READ_ONLY_COMMANDS

PASS = {"roller_speed": 1700, "chute_0_angle": 0, "chute_180_angle": 180, "pitch_0_angle": 42, "pitch_45_angle": 10,
        "land_push_pod_place": 10, "plan_speed": 0.4, "heavy_snow_mode": False, "obs_avoid": True}
RECORD = {"id": 7, "gap": 0.3, "clean_times": 1, "route_offset_enable": False, "edge_circles": 1,
          "first_clean_params": PASS, "double_clean_params": {**PASS, "roller_speed": 1300}}
MAP = {"areas": [{"id": 7, "name": "Front", "labels": [1]}, {"id": 8, "name": "Lawn", "labels": [3]},
                 {"id": 9, "name": "Both", "labels": [3, 1]}],
       "pathways": [{"id": 20, "name": "Path"}],
       "sidewalks": [{"id": 30, "name": "Walk", "head_type": 1}, {"id": 31, "name": "Patrol", "head_type": 4}]}


class SnowRec:
    """The recorder's side of the route: the robot's map and a scripted answer to each snow read."""

    def __init__(self, answer, sn=None):
        self.map_raw, self.answer, self.sent, self.sn = MAP, answer, [], sn
        self.store = SimpleNamespace(setting=lambda k, d=None: d)        # map writing off: the save gate says so

    async def request_snow_params(self, cmd, fid):
        self.sent.append((cmd, fid))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer(cmd, fid) if callable(self.answer) else self.answer

    async def read_area_records(self):
        return {}


def ok(record):
    return lambda cmd, fid: {"topic": cmd, "state": 0, "data": record}


def call(rec, kind, fid):
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec, ops=SimpleNamespace())))
    return asyncio.run(main.snow_settings(req, kind, fid))


def refused(rec, kind, fid) -> HTTPException:
    with pytest.raises(HTTPException) as e:
        call(rec, kind, fid)
    return e.value


def test_the_three_reads_are_read_only_requests():
    assert {"read_area_params", "read_pathway_params", "read_sidewalk_params"} <= READ_ONLY_COMMANDS
    assert "read_ps_area_params" not in READ_ONLY_COMMANDS                    # plower areas: left out


@pytest.mark.parametrize("kind,fid,cmd", [("areas", 7, "read_area_params"), ("pathways", 20, "read_pathway_params"),
                                          ("sidewalks", 30, "read_sidewalk_params")])
def test_each_kind_sends_its_own_read_and_returns_the_record(kind, fid, cmd):
    rec = SnowRec(ok({**RECORD, "id": fid}))
    got = call(rec, kind, fid)
    assert rec.sent == [(cmd, fid)]
    assert got["record"]["id"] == fid and got["defaults"] is False and got["name"]
    assert {f["section"] for f in got["fields"]} >= {"First pass", kind[:-1].capitalize()}


def test_an_id_0_answer_is_the_robots_defaults():
    got = call(SnowRec(ok({**RECORD, "id": 0})), "areas", 7)
    assert got["defaults"] is True and got["id"] == 7


def test_a_record_sent_as_json_text_is_read():
    got = call(SnowRec(ok(json.dumps(RECORD))), "areas", 7)
    assert got["record"]["gap"] == 0.3


def test_an_answer_for_another_feature_is_refused():
    e = refused(SnowRec(ok({**RECORD, "id": 5})), "areas", 7)
    assert e.status_code == 503 and "id 5, not 7" in e.detail


def test_a_refused_read_says_the_state():
    e = refused(SnowRec(lambda cmd, fid: {"topic": cmd, "state": -1, "msg": "no params"}), "pathways", 20)
    assert e.status_code == 503 and "state -1: no params" in e.detail


def test_no_answer_is_a_503_with_the_reason():
    e = refused(SnowRec(asyncio.TimeoutError()), "sidewalks", 30)
    assert e.status_code == 503 and "TimeoutError" in e.detail


def test_an_answer_without_a_record_is_refused():
    e = refused(SnowRec(lambda cmd, fid: {"topic": cmd, "state": 0, "data": None}), "areas", 7)
    assert e.status_code == 503 and "no settings record" in e.detail


@pytest.mark.parametrize("kind,fid,word", [("areas", 8, "not for the snow blower"), ("sidewalks", 31, "patrol line")])
def test_a_feature_the_snow_blower_is_not_used_on_is_refused_before_anything_is_sent(kind, fid, word):
    rec = SnowRec(ok(RECORD))
    e = refused(rec, kind, fid)
    assert e.status_code == 400 and word in e.detail and rec.sent == []


def test_an_area_for_the_mower_and_the_snow_blower_has_snow_settings():
    assert call(SnowRec(ok({**RECORD, "id": 9})), "areas", 9)["id"] == 9


def test_an_unknown_kind_or_feature_is_a_404():
    assert refused(SnowRec(ok(RECORD)), "deadends", 1).status_code == 404
    assert refused(SnowRec(ok(RECORD)), "areas", 99).status_code == 404


# The shape of the read_area_params answer captured in #131 (the record itself as `data`, with its id; a read for id 1
# answered with id 0), with made-up values; rotate_push_pod_place is a push-snow key the snow page doesn't show.
CAPTURED_SHAPE = {"id": 0, "gap": 0.45, "clean_times": 2, "contract_dis": 0.1, "edge_circles": 1,
                  "edge_direction_mode": 0, "route_offset_enable": True,
                  "first_clean_params": {"roller_speed": 1900, "chute_0_angle": 0, "chute_180_angle": 170,
                                         "pitch_0_angle": 40, "pitch_45_angle": 12, "land_push_pod_place": 30,
                                         "rotate_push_pod_place": 15, "plan_speed": 0.5, "heavy_snow_mode": True},
                  "double_clean_params": {"roller_speed": 1300, "chute_0_angle": 0, "chute_180_angle": 170,
                                          "pitch_0_angle": 40, "pitch_45_angle": 12, "land_push_pod_place": 30,
                                          "rotate_push_pod_place": 15, "plan_speed": 0.5, "heavy_snow_mode": None}}


def test_an_answer_shaped_like_the_capture_is_shown_as_the_defaults():
    got = call(SnowRec(ok(CAPTURED_SHAPE)), "areas", 7)
    r = {f["key"]: f for f in got["fields"]}
    assert got["defaults"] is True and got["twice"] is True
    assert r["first_clean_params.roller_speed"]["shown"] == "1900 · Turbo"
    assert r["double_clean_params.heavy_snow_mode"]["shown"] == "—"          # null in a pathway's capture
    assert r["first_clean_params.rotate_push_pod_place"]["section"] == "Not in the app"
    assert r["contract_dis"]["section"] == "Not in the app" and r["route_offset_enable"]["shown"] == "on"


# The docked capture's shapes (docs/dev/protocol.md), with made-up values: a pathway's record is flat, a sidewalk's
# has passes without heavy_snow_mode and no gap.
PATHWAY_SHAPE = {"id": 20, "roller_speed": 1600, "chute_0_angle": 0, "chute_180_angle": 175, "pitch_0_angle": 42,
                 "pitch_45_angle": 10, "land_push_pod_place": 60, "rotate_push_pod_place": 20, "plan_speed": 0.4,
                 "obs_avoid": True, "sensor_switch": 1}
SIDEWALK_PASS = {k: v for k, v in PATHWAY_SHAPE.items() if k not in ("id", "obs_avoid", "sensor_switch")}
SIDEWALK_SHAPE = {"id": 30, "clean_times": 1, "first_clean_params": SIDEWALK_PASS,
                  "double_clean_params": {**SIDEWALK_PASS, "roller_speed": 1300}, "turning_mode": 0,
                  "tow_length": 0.6, "tow_width": 0.6, "patrol_level": 0, "custom_app_title": ""}


def test_a_flat_pathway_record_shows_its_values_in_the_pathway_section():
    got = call(SnowRec(ok(PATHWAY_SHAPE)), "pathways", 20)
    r = {f["key"]: f for f in got["fields"]}
    shown = [(f["section"], f["label"], f["shown"]) for f in got["fields"] if f["section"] != "Not in the app"]
    assert shown == [("Pathway", "Auger speed mode", "1600"),    # Quiet on one body, Power on the other
                     ("Pathway", "Deflector angle: upper", "42 · 29° (8° on some robots)"),
                     ("Pathway", "Deflector angle: lower", "10 · 61° (40° on some robots)"),
                     ("Pathway", "Auger minimum height", "60 (about 0.35 cm)"),
                     ("Pathway", "Moving speed", "0.4 m/s · Slow"),
                     ("Pathway", "Obstacle avoidance (Beta)", "on")]   # no Cleaning mode, Overlap, Work twice
    assert r["obs_avoid"]["help"] == ss.PATHWAY_AVOID[1]
    assert r["chute_180_angle"]["label"] == "Chute angle 180"
    assert {"rotate_push_pod_place", "sensor_switch"} <= set(r) and "id" not in r
    assert got["defaults"] is False and got["twice"] is False


def test_a_sidewalk_record_shows_no_cleaning_mode_or_overlap_it_does_not_have():
    got = call(SnowRec(ok(SIDEWALK_SHAPE)), "sidewalks", 30)
    r = {f["key"]: f for f in got["fields"]}
    assert r["first_clean_params.roller_speed"]["shown"] == "1600"
    assert "first_clean_params.heavy_snow_mode" not in r and "gap" not in r
    assert r["clean_times"]["section"] == "Sidewalk" and r["clean_times"]["shown"] == "off"
    assert r["tow_length"]["label"] == "Tow length" and r["tow_length"]["section"] == "Not in the app"
    assert r["patrol_level"]["section"] == "Not in the app"


def test_a_sidewalk_with_cleaning_mode_shows_it():
    rec = {**SIDEWALK_SHAPE, "first_clean_params": {**SIDEWALK_PASS, "heavy_snow_mode": True}}
    r = {f["key"]: f for f in ss.fields(rec, "sidewalks")}
    assert r["first_clean_params.heavy_snow_mode"]["shown"] == "Heavy snow (over 2 in)"


def test_an_area_still_shows_a_missing_cleaning_mode_and_overlap_as_a_dash():
    r = {f["key"]: f for f in ss.fields({"id": 7, "first_clean_params": SIDEWALK_PASS}, "areas")}
    assert r["first_clean_params.heavy_snow_mode"]["shown"] == "—" and r["gap"]["shown"] == "—"


def test_a_sidewalk_with_work_twice_shows_no_offset_it_does_not_have():
    r = {f["key"]: f for f in ss.fields({**SIDEWALK_SHAPE, "clean_times": 2}, "sidewalks")}
    assert r["double_clean_params.roller_speed"]["section"] == "Second pass"
    assert "route_offset_enable" not in r and "double_clean_params.heavy_snow_mode" not in r


def test_a_value_sent_as_null_counts_as_not_kept():
    walk = {**SIDEWALK_SHAPE, "gap": None, "first_clean_params": {**SIDEWALK_PASS, "heavy_snow_mode": None}}
    r = {f["key"]: f for f in ss.fields(walk, "sidewalks")}
    assert "gap" not in r and "first_clean_params.heavy_snow_mode" not in r
    path = {f["label"]: f for f in ss.fields({**PATHWAY_SHAPE, "heavy_snow_mode": None}, "pathways")
            if f["section"] == "Pathway"}
    assert "Cleaning mode" not in path


def test_a_pathway_that_keeps_a_cleaning_mode_shows_it():
    r = {f["label"]: f for f in ss.fields({**PATHWAY_SHAPE, "heavy_snow_mode": True}, "pathways")}
    assert r["Cleaning mode"]["section"] == "Pathway" and r["Cleaning mode"]["shown"] == "Heavy snow (over 2 in)"


def test_a_pathway_missing_a_setting_the_app_shows_still_lists_it():
    rec = {k: v for k, v in PATHWAY_SHAPE.items() if k != "plan_speed"}
    r = {f["label"]: f for f in ss.fields(rec, "pathways")}
    assert r["Moving speed"]["section"] == "Pathway" and r["Moving speed"]["shown"] == "—"
    only = [(f["section"], f["shown"]) for f in ss.fields({"id": 0, "obs_avoid": True}, "pathways")]
    assert ("Pathway", "—") in only and all(s != "First pass" for s, _ in only)


def test_a_pathway_with_no_settings_at_all_has_no_first_pass():
    out = ss.fields({"id": 0}, "pathways")
    assert {f["section"] for f in out} == {"Pathway"} and len(out) == 5


def test_a_pathway_without_obstacle_avoidance_shows_no_row_for_it():
    rec = {k: v for k, v in PATHWAY_SHAPE.items() if k != "obs_avoid"}
    assert "obs_avoid" not in {f["key"] for f in ss.fields(rec, "pathways")}
    nulls = {**PATHWAY_SHAPE, "obs_avoid": None, "heavy_snow_mode": None}      # null is not kept: no row anywhere
    keys = {f["key"] for f in ss.fields(nulls, "pathways")}
    assert "obs_avoid" not in keys and "heavy_snow_mode" not in keys


def test_obstacle_avoidance_stays_out_of_the_app_rows_for_an_area_and_a_sidewalk():
    area = {f["key"]: f for f in ss.fields(PATHWAY_SHAPE, "areas")}
    assert area["obs_avoid"]["section"] == "Not in the app" and area["obs_avoid"]["label"] == "Obstacle avoidance"
    walk = {**SIDEWALK_SHAPE, "first_clean_params": {**SIDEWALK_PASS, "obs_avoid": False}}
    r = {f["key"]: f for f in ss.fields(walk, "sidewalks")}
    assert r["first_clean_params.obs_avoid"]["section"] == "Not in the app"
    flat = {f["key"]: f for f in ss.fields({"id": 2, "roller_speed": 1600, "obs_avoid": True}, "sidewalks")}
    assert flat["obs_avoid"]["section"] == "Not in the app" and flat["obs_avoid"]["label"] == "Obstacle avoidance"


def test_a_flat_record_for_an_area_still_shows_every_area_row():
    r = {f["label"]: f for f in ss.fields(PATHWAY_SHAPE, "areas")}
    assert r["Cleaning mode"]["shown"] == "—" and r["Overlap"]["shown"] == "—" and r["Work twice"]["section"] == "Area"


def test_the_demo_robot_answers_each_kind_in_its_captured_shape():
    from app import demo_robot
    path, walk, area = (demo_robot.snow_params(c) for c in
                        ("read_pathway_params", "read_sidewalk_params", "read_area_params"))
    assert "first_clean_params" not in path and "roller_speed" in path and "heavy_snow_mode" not in path
    assert "gap" not in walk and "heavy_snow_mode" not in walk["first_clean_params"]
    assert area["first_clean_params"]["heavy_snow_mode"] is False and "gap" in area
    assert {r["id"] for r in (path, walk, area)} == {0}
    for kind, rec in (("pathways", path), ("sidewalks", walk), ("areas", area)):
        for twice in (1, 2):                                   # what an owner sees: no setting the robot keeps is blank
            main = [f for f in ss.fields({**rec, "clean_times": twice} if kind != "pathways" else rec, kind)
                    if f["section"] != "Not in the app"]
            assert main and all(f["shown"] != "—" for f in main), (kind, twice)


def test_an_answer_without_an_id_is_refused():
    e = refused(SnowRec(ok({k: v for k, v in RECORD.items() if k != "id"})), "areas", 7)
    assert e.status_code == 503 and "no id" in e.detail


class LateRec:
    """The recorder's request() with scripted answers, to drive Recorder.request_snow_params."""

    def __init__(self):
        self._snow_lock, self._snow_timeouts, self.answers, self.asked = asyncio.Lock(), {}, [], []

    async def request(self, cmd, timeout=15, payload=None):
        self.asked.append((cmd, payload["id"]))
        a = self.answers.pop(0)
        if a == "timeout":
            raise asyncio.TimeoutError
        return {"state": 0, "data": a}


def snow_read(r, cmd, fid):
    from app import recorder as recmod
    return asyncio.run(recmod.Recorder.request_snow_params(r, cmd, fid))


def test_a_late_id_0_answer_to_a_read_that_timed_out_is_dropped_and_asked_again():
    r = LateRec()
    r.answers = ["timeout"]
    with pytest.raises(asyncio.TimeoutError):
        snow_read(r, "read_area_params", 5)
    r.answers = [{"id": 0, "gap": 0.6}, {**RECORD, "id": 9}]             # area 5's late defaults, then area 9's own
    assert snow_read(r, "read_area_params", 9)["data"]["id"] == 9
    assert r.asked[-2:] == [("read_area_params", 9)] * 2
    r.answers = [{"id": 0, "gap": 0.6}]                                   # nothing outstanding: id 0 is the defaults
    assert snow_read(r, "read_area_params", 9)["data"]["id"] == 0


def test_a_timeout_on_one_read_does_not_hold_up_another_command():
    r = LateRec()
    r.answers = ["timeout"]
    with pytest.raises(asyncio.TimeoutError):
        snow_read(r, "read_area_params", 5)
    r.answers = [{"id": 0}]
    assert snow_read(r, "read_pathway_params", 20)["data"]["id"] == 0


def test_answers_that_keep_being_for_someone_else_end_in_try_again():
    r = LateRec()
    r.answers = ["timeout", "timeout", "timeout"]
    for _ in range(3):
        with pytest.raises(asyncio.TimeoutError):
            snow_read(r, "read_sidewalk_params", 30)
    r.answers = [{"id": 0}, {"id": 0}, {"id": 0}]
    with pytest.raises(ValueError, match="try again"):
        snow_read(r, "read_sidewalk_params", 31)


def test_the_recorder_sends_only_the_snow_reads():
    from app import recorder as recmod
    with pytest.raises(ValueError):
        asyncio.run(recmod.Recorder.request_snow_params(SimpleNamespace(), "save_area_params", 1))


# -- the rows ---------------------------------------------------------------------------------------------------
def rows(record):
    return {f["key"]: f for f in ss.fields(record)}


def test_each_value_shows_the_stored_number_and_the_apps_name_for_it():
    r = rows(RECORD)
    assert r["first_clean_params.roller_speed"]["shown"] == "1700 · Balanced"     # one body's table only
    assert "71 − 42 = 29°" in r["first_clean_params.pitch_0_angle"]["help"]
    assert "50 − 10 = 40°" in r["first_clean_params.pitch_45_angle"]["help"]
    assert r["first_clean_params.land_push_pod_place"]["shown"] == "10 (about 5.1 cm)"
    assert r["first_clean_params.plan_speed"]["shown"] == "0.4 m/s · Slow"
    assert r["first_clean_params.heavy_snow_mode"]["shown"] == "Thin snow (under 2 in)"
    assert r["gap"]["shown"] == "30 cm" and r["clean_times"]["shown"] == "off"


def test_the_deflector_rows_show_the_apps_degrees_both_ways_when_the_body_is_not_known():
    # the body, so the formula, isn't known: the row gives both, on screen (a tooltip can't be read on a phone)
    r = rows({**RECORD, "clean_times": 2})
    assert r["first_clean_params.pitch_0_angle"]["shown"] == "42 · 29° (8° on some robots)"
    assert r["first_clean_params.pitch_45_angle"]["shown"] == "10 · 61° (40° on some robots)"
    assert r["double_clean_params.pitch_0_angle"]["shown"] == "42 · 29° (8° on some robots)"
    assert rows({"first_clean_params": {**PASS, "pitch_0_angle": 55}})[
        "first_clean_params.pitch_0_angle"]["shown"] == "55 · 16° (-5° on some robots)"
    for odd, shown in ((None, "—"), ("x", "x"), (True, "True")):
        assert rows({"first_clean_params": {**PASS, "pitch_0_angle": odd}})[
            "first_clean_params.pitch_0_angle"]["shown"] == shown


def test_no_row_keeps_a_worked_out_value_in_its_tooltip_alone():
    for body in (None, robotbody.ESSENTIAL_CORE, robotbody.UNIVERSAL_BODY, robotbody.Y40):
        for f in ss.fields({**RECORD, "clean_times": 2, "edge_circles": 2}, body=body):
            worked_out = re.findall(r"= (-?[\d.]+°)", f["help"])
            assert all(v in f["shown"] for v in worked_out), f"{body} {f['key']}: {worked_out} is only in the tooltip"


# -- the robot's body, from its serial (app/robotbody.py) -------------------------------------------------------------
# Synthetic serials in the demo's style: the fifth to eighth characters are the model code the app reads.
@pytest.mark.parametrize("serial,body", [
    ("YB001701DEMO01", "YarboMini"), ("YB001901DEMO01", "YarboMiniLadar"), ("YB000101DEMO01", "UniversalBody"),
    ("YB000103DEMO01", "Y40"), ("YB000104DEMO01", "Y40Series"), ("YB000105DEMO01", "Y40X"),
    # the older serials: the code's last two characters alone
    ("YB000002DEMO01", "EssentialCore"), ("YB009903DEMO01", "EssentialCore"), ("YB000102DEMO01", "EssentialCore"),
    ("YB001702DEMO01", "EssentialCore"), ("YB00XX03DEMO01", "EssentialCore"), ("YB000004DEMO01", "Y40Series"),
    ("YB000005DEMO01", "Y40Series"), ("YB000106DEMO01", "Y40Series"), ("YB0103", None),
    # where the app only falls back to a default of its own, the panel doesn't guess
    ("YB0000DEMO0001", None), ("YB000001DEMO01", None), ("YB000107DEMO01", None), ("YB0001", None), ("", None),
    (None, None), (1234567890, None)])
def test_the_body_is_read_from_the_serial_as_the_app_does(serial, body):
    assert robotbody.body_of(serial) == body


ESSENTIAL_SN, UNIVERSAL_SN, Y40_SN = "YB000002DEMO01", "YB000101DEMO01", "YB000103DEMO01"


def rows_for(record, body):
    return {f["key"]: f for f in ss.fields(record, body=body)}


def test_on_essentialcore_the_rows_use_its_table_and_its_degrees_only():
    r = rows_for({**RECORD, "clean_times": 2, "first_clean_params": {**PASS, "roller_speed": 1600}}, "EssentialCore")
    assert r["first_clean_params.roller_speed"]["shown"] == "1600 · Quiet"
    assert r["first_clean_params.pitch_0_angle"]["shown"] == "42 · 8°"
    assert r["first_clean_params.pitch_45_angle"]["shown"] == "10 · 40°"
    assert r["double_clean_params.pitch_0_angle"]["shown"] == "42 · 8°"
    assert r["double_clean_params.roller_speed"]["shown"] == "1300 · Quiet"  # the second pass: one table, any body
    help_ = r["first_clean_params.pitch_0_angle"]["help"]
    assert "50 − 42 = 8°" in help_ and "EssentialCore" in help_ and "71" not in help_


def test_on_universalbody_the_rows_use_the_other_table_and_71_less_the_value():
    r = rows_for({**RECORD, "first_clean_params": {**PASS, "roller_speed": 1600}}, "UniversalBody")
    assert r["first_clean_params.roller_speed"]["shown"] == "1600 · Power"
    assert r["first_clean_params.pitch_0_angle"]["shown"] == "42 · 29°"
    assert "50" not in r["first_clean_params.pitch_0_angle"]["help"]
    assert rows_for(RECORD, "UniversalBody")["first_clean_params.roller_speed"]["shown"] == "1700"   # not on its table


def test_a_body_not_tied_to_a_deflector_formula_names_the_auger_mode_but_keeps_both_degrees():
    r = rows_for({**RECORD, "first_clean_params": {**PASS, "roller_speed": 1600}}, "Y40")
    assert r["first_clean_params.roller_speed"]["shown"] == "1600 · Power"
    assert r["first_clean_params.pitch_0_angle"]["shown"] == "42 · 29° (8° on some robots)"


def test_odd_deflector_values_stay_as_stored_on_a_known_body():
    for odd, shown in ((None, "—"), ("x", "x"), (True, "True")):
        r = rows_for({"first_clean_params": {**PASS, "pitch_0_angle": odd}}, "EssentialCore")
        assert r["first_clean_params.pitch_0_angle"]["shown"] == shown
        assert "50 minus the stored value" in r["first_clean_params.pitch_0_angle"]["help"]


@pytest.mark.parametrize("serial,body,upper", [(ESSENTIAL_SN, "EssentialCore", "42 · 8°"),
                                               (UNIVERSAL_SN, "UniversalBody", "42 · 29°"),
                                               (Y40_SN, "Y40", "42 · 29° (8° on some robots)"),
                                               ("YB0000DEMO0001", None, "42 · 29° (8° on some robots)"),
                                               (None, None, "42 · 29° (8° on some robots)")])
def test_the_route_works_the_body_out_and_never_returns_the_serial(serial, body, upper, caplog):
    caplog.set_level(logging.DEBUG)
    for kind, fid, record in (("areas", 7, RECORD), ("pathways", 20, PATHWAY_SHAPE)):
        got = call(SnowRec(ok(record), sn=serial), kind, fid)
        assert got["body"] == body
        shown = {f["label"]: f["shown"] for f in got["fields"] if f["section"] != "Not in the app"}
        assert shown["Deflector angle: upper"] == upper
        if serial:
            assert serial not in json.dumps(got) and serial not in caplog.text


@pytest.mark.parametrize("value,shown", [(1600, "1600"), (1800, "1800"), (1250, "1250 · Quiet"),
                                         (1900, "1900 · Turbo"), (1430, "1430 · Balanced"), (2100, "2100")])
def test_an_auger_mode_is_named_when_one_mode_on_any_table_is_within_50(value, shown):
    r = rows({"first_clean_params": {**PASS, "roller_speed": value}})
    assert r["first_clean_params.roller_speed"]["shown"] == shown


def test_the_second_pass_uses_its_own_table_and_shows_only_with_work_twice():
    assert not any(k.startswith("double_clean_params.roller") for k in rows(RECORD))
    r = rows({**RECORD, "clean_times": 2})
    assert r["double_clean_params.roller_speed"]["shown"] == "1300 · Quiet"
    assert r["double_clean_params.roller_speed"]["section"] == "Second pass"
    assert r["route_offset_enable"]["section"] == "Second pass" and r["clean_times"]["shown"] == "on"


def test_missing_values_show_a_dash_and_the_robots_other_values_are_not_in_the_app():
    r = rows({"id": 3, "first_clean_params": {"roller_speed": 1700, "mystery": 4}, "edge_circles": 2})
    assert r["first_clean_params.plan_speed"]["shown"] == "—" and r["gap"]["shown"] == "—"
    assert r["first_clean_params.mystery"]["section"] == "Not in the app"
    assert r["edge_circles"]["section"] == "Not in the app" and r["edge_circles"]["shown"] == "2"


def test_the_chute_angles_and_obstacle_switch_are_listed_with_the_robots_other_values():
    r = rows(RECORD)
    assert r["first_clean_params.chute_180_angle"]["section"] == "Not in the app"
    assert r["first_clean_params.obs_avoid"]["shown"] == "on"


@pytest.mark.parametrize("record", [{}, None, {"first_clean_params": "not json", "gap": "x"},
                                    {"first_clean_params": json.dumps(PASS)}, {"first_clean_params": [1, 2]}])
def test_odd_records_still_give_rows(record):
    out = ss.fields(record)
    assert [f["section"] for f in out[:6]] == ["First pass"] * 6 and all(isinstance(f["shown"], str) for f in out)


def test_the_height_follows_the_apps_table():
    assert (ss.height_cm(0), ss.height_cm(10), ss.height_cm(60), ss.height_cm(64)) == (6.1, 5.1, 0.35, 0.0)
    assert ss.height_cm(65) is None and ss.height_cm(True) is None



def test_map_studio_rows_say_which_head_a_sidewalk_is_for():
    from app import mapstudio
    pts = [{"x": 0, "y": 0}, {"x": 0, "y": 5}]
    raw = {"sidewalks": [{"id": 30, "name": "Walk", "head_type": 1, "range": pts},
                         {"id": 31, "name": "Patrol", "head_type": 4, "range": pts}]}
    rows = mapstudio.summary(raw, (39.0, -76.5))
    assert [r["head_type"] for r in rows if r["kind"] == "sidewalks"] == [1, 4]
