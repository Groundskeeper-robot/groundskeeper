"""The Smart Cover (#321, #322): its settings read only with the app's names, its patrol schedules listed apart, and
the one alert its patrol messages carry (out of the electronic fence), untested on a robot. Synthetic values."""
import asyncio
import json
import time
from pathlib import Path

import pytest

from app import commands, control, mapwrite, scheduler, smartcover
from tests.test_phase2 import _ops

AREA = {"id": 7, "first_clean_params": {"plan_speed": 0.6, "en_trimmer": False}, "double_clean_params": {},
        "clean_times": 1, "patrol_level": 4, "patrol_turn_mode": 1, "patrol_custom_push_freq": 900,
        "patrol_ped_or_ani": 3, "patrol_photo": 0, "single_alert_or_five_sec": 1,
        "detected_abnormal_push_options": 6, "turning_mode": 0, "mapping_module_type": 0,
        "custom_app_title": "Night watch", "contract_dis": 0.0, "plan_speed": 0.6, "en_trimmer": False}


def shown(rows):
    return {r["key"]: r["shown"] for r in rows}


def test_an_areas_settings_read_with_the_apps_names():
    s = shown(smartcover.rows("areas", AREA))
    assert s["patrol_level"] == "Customize" and s["custom_app_title"] == "Night watch"
    assert s["patrol_ped_or_ani"] == "People and animals" and s["single_alert_or_five_sec"] == "Instant"
    assert s["detected_abnormal_push_options"] == "App, Email" and s["patrol_custom_push_freq"] == "15 min"
    assert s["plan_speed"] == "0.6 m/s" and s["en_trimmer"] == "Off"


def test_values_it_cant_name_show_the_robots_number():
    rows = {r["key"]: r for r in smartcover.rows("areas", {**AREA, "patrol_level": 9, "patrol_ped_or_ani": "x"})}
    assert rows["patrol_turn_mode"]["shown"] == "patrol_turn_mode 1" and not rows["patrol_turn_mode"]["named"]
    assert rows["patrol_photo"]["shown"] == "patrol_photo 0" and "no page" in rows["patrol_photo"]["note"]
    assert rows["patrol_level"]["shown"] == "patrol_level 9" and "not known" in rows["patrol_level"]["note"]
    assert rows["patrol_ped_or_ani"]["shown"] == "patrol_ped_or_ani x"


@pytest.mark.parametrize("v, word", [(0, "None"), (1, "Voice prompt"), (7, "Voice prompt, App, Email"), (8, None),
                                     (-1, None), (True, None)])
def test_push_options(v, word):
    assert smartcover._push(v) == word


@pytest.mark.parametrize("kind", ["sidewalks", "areas", "pathways"])
def test_a_nested_value_it_cant_name_shows_that_number_not_a_dash(kind):
    rec = {"id": 3, "en_trimmer": None, "first_clean_params": {"plan_speed": "fast", "en_trimmer": 2}}
    rows = shown(smartcover.rows(kind, rec))
    assert rows["en_trimmer"] == "en_trimmer 2" and rows["plan_speed"] == "plan_speed fast"
    top = shown(smartcover.rows(kind, {"id": 3, "en_trimmer": 3, "plan_speed": 0.4}))      # no nested record
    assert top["en_trimmer"] == "en_trimmer 3" and top["plan_speed"] == "0.4 m/s"


def test_a_patrol_line_shows_turn_trimmer_and_speed():
    rows = smartcover.rows("sidewalks", {"id": 3, "patrol_turn_mode": 0, "first_clean_params": {"plan_speed": 0.5,
                                                                                                  "en_trimmer": True}})
    assert [r["key"] for r in rows] == ["patrol_turn_mode", "en_trimmer", "plan_speed"]
    assert shown(rows)["en_trimmer"] == "On" and shown(rows)["plan_speed"] == "0.5 m/s"


def test_the_reads_are_reads_and_nothing_writes():
    for cmd in ("read_sam_area_params", "read_sam_pathway_params"):
        assert cmd in commands.READ_ONLY_COMMANDS
    allowed = set(control.CATALOGUE) | set(mapwrite.WRITE_COMMANDS)
    assert not [c for c in allowed if "sam" in c]


def test_the_recorder_reads_them_serialised_with_the_id(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    asked = []

    async def request(cmd, timeout=15, payload=None, replies=()):
        asked.append((cmd, payload))
        return {"state": 0, "data": json.dumps(AREA)}
    o.rec.request = request
    reply = asyncio.run(o.rec.request_snow_params("read_sam_area_params", 7))
    assert asked == [("read_sam_area_params", {"id": 7})] and smartcover.record_of(reply, 7)["patrol_level"] == 4
    with pytest.raises(ValueError):
        asyncio.run(o.rec.request_snow_params("save_sam_area_params", 7))


# -- patrol schedules -------------------------------------------------------------------------------------------------
def test_patrol_schedules_are_marked_apart():
    got = scheduler.robot_schedules({"state": 0, "data": [
        {"id": 1, "name": "Fence walk", "enable": True, "schedule_type": 4, "week_day": 0b0101010,
         "start_time": "02:00:00", "end_time": "06:00:00"},
        {"id": 2, "name": "Mow", "enable": True, "schedule_type": 3, "plan_id": 1, "week_day": 1}]})
    assert [s["patrol"] for s in got] == [True, False]
    assert got[0]["days"] == ["Mon", "Wed", "Fri"] and got[0]["end_utc"] == "06:00:00"


# -- the fence event ----------------------------------------------------------------------------------------------
def _patrol(o, payload, ts):
    o.rec._handle(f"snowbot/{o.rec.sn}/device/patrol_feedback", payload, ts)


def test_leaving_and_coming_back_are_one_event_each_and_the_status_says_so(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    now = time.time()
    assert o.rec.status()["robot"]["out_of_fence"] == {"out": None, "age_s": None}
    _patrol(o, {"is_out_elec_fence": False}, now - 30)
    _patrol(o, {"is_out_elec_fence": True}, now - 20)
    _patrol(o, json.dumps({"is_out_elec_fence": True}), now - 10)          # JSON text, as some messages come
    assert o.rec.status()["robot"]["out_of_fence"]["out"] is True
    asyncio.run(o._check_fence())
    _patrol(o, {"is_out_elec_fence": False}, now)
    asyncio.run(o._check_fence())
    asyncio.run(o._check_fence())
    kinds = [e["kind"] for e in reversed(o.rec.store.events(50)) if e["kind"] in ("out_of_fence", "back_in_fence")]
    assert kinds == ["out_of_fence", "back_in_fence"]


@pytest.mark.parametrize("bad", [{}, {"is_out_elec_fence": 1}, {"is_out_elec_fence": "true"}, "nope", None, []])
def test_anything_but_a_bool_changes_nothing(tmp_path, monkeypatch, bad):
    o = _ops(tmp_path, monkeypatch)
    _patrol(o, bad, time.time())
    assert o.rec.out_of_fence is None and not [e for e in o.rec.store.events(20) if "fence" in e["kind"]]


def test_leaving_is_notified_once_and_coming_back_once(tmp_path, monkeypatch):
    o = _ops(tmp_path, monkeypatch)
    sent = []

    async def send(kind, title, message, url=None, image=None):
        sent.append((kind, title))
    o.notifier.send = send
    for out in (True, True, False, False):
        o.rec.out_of_fence = out
        asyncio.run(o._check_fence())
    assert sent == [("out_of_fence", "Smart Cover left its electronic fence"),
                    ("back_in_fence", "Smart Cover is back inside its electronic fence")]


def test_an_id_0_answer_is_reported_not_read_as_nothing_saved():
    """The app never looks at the answer's id, and no capture shows the Smart Cover's id-0 answer, so the panel says
    the answer came with id 0 and marks the meaning inferred (docs/dev/protocol.md → Smart Cover)."""
    v = smartcover.view("areas", 7, "Front", {**AREA, "id": 0})
    assert v["id_zero"] is True and "defaults" not in v
    assert smartcover.view("areas", 7, "Front", AREA)["id_zero"] is False
    studio = (Path(__file__).resolve().parent.parent / "web" / "studio.js").read_text(encoding="utf-8")
    card = studio[studio.index('d.id_zero ? h('):].split(": null,", 1)[0]
    assert "inferred, not confirmed" in card and "nothing is saved for this ${d.noun}" not in card


@pytest.mark.parametrize("kind", ["sidewalks", "areas"])
def test_which_speed_and_trimmer_is_shown_is_marked_inferred(kind):
    rows = {r["key"]: r for r in smartcover.rows(kind, AREA)}
    for key in ("en_trimmer", "plan_speed"):
        assert rows[key]["note"] == smartcover.NESTED and "inferred" in rows[key]["note"], key
