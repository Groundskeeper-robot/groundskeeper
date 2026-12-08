"""An area's mowing settings (app/areasettings.py): what a save carries, what is checked, and what happens when the
robot keeps something else. The fake robot stores settings per area, answers reads with id 0 for an area that never
had its settings saved (as this robot does), and re-links pathways on every area save."""
import asyncio
import copy
import tempfile
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import areasettings as aset, main, mapwrite as mw
from app.store import Store
from tests.test_area_writes import AreaRobot, writer
from tests.test_mapstudio import REF, sample_map

READ = {"auto_step_angle": 90, "avoidance_level": 1, "buffer_dis": 0.0, "clean_times": 1, "clean_times_dis": 0.0001,
        "contract_dis": 0.0254, "current_blade_height": 0, "current_index": 0,
        "double_clean_params": {"blade_height": 0, "blade_speed": 80, "land_push_pod_place": 50, "plan_speed": 0.5,
                                "route_angle": 90, "route_dis": 0.0, "turn_type": 1},
        "edge_area_first": True, "edge_bypass_sw": True, "edge_circles": 4, "edge_direction_mode": 0, "en_trimmer": True,
        "enable_clean_times_dis": False, "enable_explore": False,
        "first_clean_params": {"blade_height": 25, "blade_speed": 80, "land_push_pod_place": 50, "plan_speed": 0.7,
                               "route_angle": 30, "route_dis": 0.0, "turn_type": 1},
        "gap": 0.3, "id": 1, "m1pro_sensor_switch": 139, "move2area_max_offset": 2.0, "move2area_offset_count": {},
        "move2area_offset_enable": True, "move2area_step_offset": 0.1, "mower_ngz_edge_sw": True,
        "mower_target_height_count": 5, "ngz_expand_dis": 0.102, "parallel_angle_max": 90, "parallel_angle_min": -90,
        "parallel_offset_mode": 2, "route_order": 0, "sensor_switch": 8, "side_enable": True}


# What this fake robot reads for an area whose settings were never saved (or were restored): id 0, other values.
DEFAULTS = {**READ, "id": 0, "edge_circles": 2, "gap": 0.4,
            "first_clean_params": {**READ["first_clean_params"], "blade_height": 0, "route_angle": 0}}


class SettingsRobot(AreaRobot):
    def __init__(self, raw, defaults=False, ignore=(), extra_key=None, restore="defaults", **kw):
        super().__init__(raw, **kw)
        self.params = {} if defaults else {1: copy.deepcopy(READ)}
        self.ignore, self.extra_key, self.restore = set(ignore), extra_key, restore
        self.drop_saves = False                      # answers every settings save, keeps none

    def _apply(self, cmd, payload):
        if cmd == aset.RESTORE:
            assert payload == {"id": payload["id"]}
            if self.restore == "defaults":
                self.params.pop(payload["id"], None)
            elif self.restore == "odd":                  # changed, but not to the defaults
                self.params[payload["id"]]["edge_circles"] = 6
            elif self.restore == "error":                # done, but answered with an error
                self.params.pop(payload["id"], None)
                return {"state": 1, "msg": "busy", "data": ""}
            return {"state": 0, "msg": "", "data": ""}
        if cmd == aset.SAVE and self.drop_saves:
            return {"state": 0, "msg": "", "data": ""}
        if cmd == aset.SAVE:
            assert payload["mapping_module_type"] is None and "clean_times_dis" not in payload
            rec = copy.deepcopy(payload)
            rec.pop("mapping_module_type")
            old = self.params.get(rec["id"], DEFAULTS)
            for k in self.ignore:                    # the robot keeps its old value for these
                aset._put(rec, k, aset.get(old, k))
            self.params[rec["id"]] = {**rec, "clean_times_dis": 0.0001, "current_blade_height": 0, "move2area_offset_count": {}}
            return {"state": 0, "msg": "", "data": ""}
        return super()._apply(cmd, payload)

    async def read(self, aid):
        out = copy.deepcopy(self.params.get(aid) or DEFAULTS)
        if self.extra_key:
            out[self.extra_key] = 1
        return out


def run(robot, tmp_path, changes, **kw):
    store, w = writer(robot, tmp_path)
    return store, asyncio.run(aset.write(w, 1, changes, robot.read, REF, **kw))


def test_a_change_goes_out_as_the_full_record_then_the_unchanged_area_as_the_app_does(tmp_path):
    robot = SettingsRobot(sample_map())
    store, r = run(robot, tmp_path, {"edge_circles": 3, "first_clean_params.plan_speed": 0.5, "contract_dis": 0.0508})
    assert r["ok"], r
    cmds = [c for c, _ in robot.sent]
    assert cmds == [aset.SAVE, mw.AREA_SAVE, "upload_cloud_map_backup"]
    save = robot.sent[0][1]
    assert save["id"] == 1 and save["edge_circles"] == 3 and isinstance(save["edge_circles"], int)
    assert save["first_clean_params"]["plan_speed"] == 0.5 and save["first_clean_params"]["blade_height"] == 25
    assert save["contract_dis"] == 0.0508 and save["gap"] == 0.3                  # untouched fields go back as read
    assert set(robot.sent[1][1]) <= set(mw.AREA_KEYS) and robot.sent[1][1]["id"] == 1
    kept = sorted(store.version(v["id"])["json"]["settings"]["edge_circles"] for v in store.versions_like("area_params:1"))
    assert kept == [3, 4]                                                          # before and after, both kept


def test_an_area_on_its_defaults_gets_its_own_id(tmp_path):
    robot = SettingsRobot(sample_map(), defaults=True)
    _, r = run(robot, tmp_path, {"edge_circles": 3})
    assert r["ok"] and r["before"]["id"] == 0 and r["after"]["id"] == 1


def test_read_only_and_out_of_range_changes_are_refused_before_anything_is_sent(tmp_path):
    for bad in ({"first_clean_params.blade_height": 30}, {"gap": 0.2}, {"edge_circles": 2.5},
                {"first_clean_params.plan_speed": 0.9}, {"en_trimmer": 1}, {"contract_dis": -0.1}):
        robot = SettingsRobot(sample_map())
        with pytest.raises(ValueError):
            run(robot, tmp_path, bad)
        assert robot.sent == [], bad


def test_a_read_with_fields_this_panel_does_not_know_is_not_saved_back(tmp_path):
    robot = SettingsRobot(sample_map(), extra_key="new_firmware_switch")
    with pytest.raises(ValueError, match="does not know"):
        run(robot, tmp_path, {"edge_circles": 3})
    assert robot.sent == []


def test_a_value_the_robot_did_not_keep_puts_the_old_settings_back(tmp_path):
    robot = SettingsRobot(sample_map(), ignore={"edge_circles"})
    store, r = run(robot, tmp_path, {"edge_circles": 2, "en_trimmer": False})
    assert not r["ok"] and r["rollback_ok"] and "edge_circles" in r["error"], r
    assert robot.params[1]["en_trimmer"] is True                                   # the trimmer change went back too
    assert [e for e in store.events(5) if e["kind"] == "area_settings_failed"]


def test_nothing_is_sent_when_nothing_changes(tmp_path):
    robot = SettingsRobot(sample_map())
    _, r = run(robot, tmp_path, {"edge_circles": 4})
    assert r["ok"] and r["unchanged"] and robot.sent == []


def test_the_gate_is_checked_inside_the_lock(tmp_path):
    robot = SettingsRobot(sample_map())
    with pytest.raises(mw.WriteRefused, match="switched off"):
        run(robot, tmp_path, {"edge_circles": 3}, check=lambda: "map writing is switched off")
    assert robot.sent == []


def test_every_field_is_in_the_record_and_every_editable_one_has_a_range_or_choices():
    for f in aset.AREA_FIELDS:
        if f["control"] == "pending":
            assert f["key"] is None
            continue
        if f.get("derived"):                      # worked out from the record and the area's pattern (#14)
            assert aset.derived(READ, 0, aset.MOWER_PRO)[f["key"]] is not None, f["key"]
        else:
            assert aset.get(READ, f["key"]) is not None, f["key"]
        if f.get("editable") and f["type"] != "bool":
            assert f.get("strict") or f["min"] < f["max"], f["key"]


def test_speed_levels_are_inside_the_editable_range_and_the_sections_follow_the_app():
    speed = next(f for f in aset.AREA_FIELDS if f["key"] == "first_clean_params.plan_speed")
    assert all(speed["min"] <= v <= speed["max"] for v, _ in speed["levels"])
    assert [n for _, n in speed["levels"]] == ["Slowest", "Slow", "Medium", "Fast", "Fastest"]
    order = ["Area settings", "Advanced settings", "Not in the app"]
    secs = [order.index(f["section"]) for f in aset.AREA_FIELDS]
    assert secs == sorted(secs)


def test_a_choice_takes_only_the_apps_values():
    robot = SettingsRobot(sample_map())
    with pytest.raises(ValueError, match="one of"):
        run(robot, tempfile.mkdtemp(), {"gap": 0.35})
    _, r = run(robot, tempfile.mkdtemp(), {"gap": 0.4, "move2area_step_offset": 0.2})
    assert r["ok"] and robot.params[1]["gap"] == 0.4 and robot.params[1]["move2area_step_offset"] == 0.2


def test_a_recording_lists_what_each_app_save_changed():
    before = {11: {**READ, "id": 11}}
    save1 = aset.params_payload({**READ, "id": 11}, 11)
    save1["first_clean_params"]["turn_type"] = 0
    save2 = copy.deepcopy(save1)
    save2["gap"] = 0.5
    entries = [{"ts": 1, "key": "app/save_mower_area_params", "data": save1}, {"ts": 2, "key": "app/save_clean_area", "data": {}},
               {"ts": 3, "key": "app/save_mower_area_params", "data": save2}]
    out = aset.settings_changes(entries, before, {11: "All Yard"})
    assert [c["key"] for c in out[0]["changes"]] == ["first_clean_params.turn_type"]
    assert out[0]["changes"][0]["from"] == 1 and out[0]["changes"][0]["to"] == 0 and out[0]["name"] == "All Yard"
    assert [(c["key"], c["to"]) for c in out[1]["changes"]] == [("gap", 0.5)]


def test_a_speed_between_the_levels_and_a_blade_speed_are_accepted(tmp_path):
    robot = SettingsRobot(sample_map())
    _, r = run(robot, tmp_path, {"first_clean_params.plan_speed": 0.55, "first_clean_params.blade_speed": 90})
    assert r["ok"] and robot.params[1]["first_clean_params"]["plan_speed"] == 0.55
    assert robot.params[1]["first_clean_params"]["blade_speed"] == 90


def test_the_preview_payload_is_the_apps_and_the_route_comes_back_as_a_line():
    record = {"algorithm_type": 0, "id": 11, "leaf_piles": [], "push_snow_dir": 9999.0, "slope_degrees": 9999.0,
              "snowPiles": [], "range": [{"x": 0, "y": 0, "phi": 0}], "ref": {"latitude": REF[0], "longitude": REF[1]},
              "area": 400.0, "name": "All Yard"}
    p = aset.preview_payload(record)
    assert set(p) == set(aset.PREVIEW_KEYS) and p["id"] == 11
    assert aset.preview_payload(record, [{"x": 1, "y": 1, "phi": 0}])["range"] == [{"x": 1, "y": 1, "phi": 0}]
    out = aset.route_summary({"path": [{"x": 0, "y": 0, "phi": 0}, {"x": 3, "y": 4, "phi": 0}, {"x": 3, "y": 10, "phi": 0}],
                              "total_time": 123.4}, record["ref"])
    assert out["length_m"] == 11.0 and out["points"] == 3 and out["total_time_s"] == 123.4
    assert out["route"]["geometry"]["type"] == "LineString" and len(out["route"]["geometry"]["coordinates"]) == 3


# -- areas labelled only for other heads (ADR 0009, #128) ----------------------------------------------------------
@pytest.mark.parametrize("labels", [[3], [1, 3], [3, 4], []])
def test_a_mowing_area_or_an_unlabelled_one_keeps_the_editor(labels):
    assert aset.other_head_block(labels) is None


@pytest.mark.parametrize("labels", [[1], [2], [1, 4], [9]])
def test_an_area_labelled_only_for_other_heads_is_read_only(labels):
    why = aset.other_head_block(labels)
    assert why and "Lawn Mower" in why


@pytest.mark.parametrize("labels", [None, "3", {"x": 3}, [None]])
def test_labels_that_cannot_be_read_keep_the_editor_closed(labels):
    assert aset.other_head_block(labels)


class LabelRec:
    """Just what the area settings routes read from the recorder; every write gate open."""
    def __init__(self, tmp_path, labels, records=None):
        self.store = Store(str(tmp_path / "t.db"))
        self.store.set_setting("map_write_enabled", True)
        area = {"id": 1, "name": "Drive", **({"labels": labels} if labels is not None else {})}
        self.map_raw = {"areas": [area]}
        self.snapshot_at = time.time()
        self.run_id = None
        self.t = {"charging": 2}
        self._records = records
        self.gps_ref = {"lat": 0.0, "lon": 0.0}

    def plan_active(self):
        return False

    async def read_area_records(self):
        if self._records is None:
            raise ValueError("no area records")
        return self._records

    async def read_area_params(self, aid):
        return copy.deepcopy(READ)


def _request(rec):
    ops = SimpleNamespace(link=SimpleNamespace(why_no_writes=lambda: None),
                          controller=SimpleNamespace(start_settling=lambda: None), map_writer=None)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=rec, ops=ops, store=rec.store)))


def _no_write(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("nothing may be written to this area")
    monkeypatch.setattr(aset, "write", boom)


def test_a_snow_area_shows_its_settings_read_only_and_refuses_a_save(tmp_path, monkeypatch):
    _no_write(monkeypatch)
    req = _request(LabelRec(tmp_path, [1]))
    got = asyncio.run(main.area_settings(req, 1))
    assert got["labels"] == ["Snow Blower"] and "Lawn Mower" in got["blocked"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_area_settings(req, 1, {"changes": {"edge_circles": 3}}))
    assert e.value.status_code == 409 and "Lawn Mower" in e.value.detail


def test_labels_from_the_area_record_count_when_the_map_leaves_them_out(tmp_path, monkeypatch):
    _no_write(monkeypatch)
    req = _request(LabelRec(tmp_path, None, records={1: {"id": 1, "labels": [1]}}))
    assert asyncio.run(main.area_settings(req, 1))["labels"] == ["Snow Blower"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_area_settings(req, 1, {"changes": {"edge_circles": 3}}))
    assert e.value.status_code == 409 and "Lawn Mower" in e.value.detail


@pytest.mark.parametrize("records, why", [
    (None, "could not read the area's labels"),                   # the read failed
    ({}, "no record of this area"),                               # no record for this id
    ({1: {"id": 1}}, "no labels this panel can read"),            # a record without labels
])
def test_a_save_is_refused_when_the_labels_cannot_be_read(tmp_path, monkeypatch, records, why):
    _no_write(monkeypatch)
    req = _request(LabelRec(tmp_path, None, records=records))
    got = asyncio.run(main.area_settings(req, 1))
    assert why in got["blocked"] and got["labels"] is None
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_area_settings(req, 1, {"changes": {"edge_circles": 3}}))
    assert e.value.status_code == 409 and why in e.value.detail


@pytest.mark.parametrize("labels", [[3], [1, 3], []])
def test_a_mowing_or_unlabelled_area_is_still_saved(tmp_path, monkeypatch, labels):
    sent = []

    async def fake_write(writer, aid, changes, *a, **k):
        sent.append((aid, changes))
        return {"ok": True}
    monkeypatch.setattr(aset, "write", fake_write)
    req = _request(LabelRec(tmp_path, labels))
    assert asyncio.run(main.area_settings(req, 1))["blocked"] is None
    assert asyncio.run(main.put_area_settings(req, 1, {"changes": {"edge_circles": 3}})) == {"ok": True}
    assert sent == [(1, {"edge_circles": 3})]


def test_the_write_checks_the_labels_again_under_its_lock(tmp_path):
    """Relabelled in the app between the route's check and the write: the record read inside the lock wins."""
    robot = SettingsRobot(sample_map())
    next(a for a in robot.map["areas"] if a["id"] == 1)["labels"] = [1]
    with pytest.raises(mw.WriteRefused, match="Lawn Mower"):
        run(robot, tmp_path, {"edge_circles": 3})
    assert not robot.sent


# -- Restore defaults and Put back (#235) ----------------------------------------------------------------------------
def restore(robot, tmp_path, **kw):
    store, w = writer(robot, tmp_path)
    return store, asyncio.run(aset.restore_defaults(w, 1, robot.read, REF, **kw))


def test_restore_defaults_sends_the_apps_command_and_reads_the_defaults_back(tmp_path):
    robot = SettingsRobot(sample_map())
    store, r = restore(robot, tmp_path)
    assert r["ok"] and r["after"]["id"] == 0 and r["before"]["edge_circles"] == 4, r
    assert (aset.RESTORE, {"id": 1}) in robot.sent
    assert any(e["kind"] == "area_settings_restored" for e in store.events(5))
    kept = [store.version(v["id"])["json"]["settings"] for v in store.versions_like("area_params:1")]
    assert any(k["id"] == 1 and k["edge_circles"] == 4 for k in kept)               # the area's own, for Put back


def test_every_area_is_read_and_kept_before_a_settings_write(tmp_path):
    robot = SettingsRobot(sample_map())
    store, r = run(robot, tmp_path, {"edge_circles": 3})
    snap = store.version(store.versions_like("area_params:all")[0]["id"])["json"]
    ids = sorted(str(a["id"]) for a in robot.map["areas"])
    assert sorted(snap["settings"]) == ids and snap["unread"] == {} and "edge_circles" in snap["for"]
    assert snap["settings"]["1"]["edge_circles"] == 4                                # as it was before the save
    assert r["kept"]["areas"] == len(ids)


def test_restore_on_an_area_already_on_its_defaults_sends_nothing(tmp_path):
    robot = SettingsRobot(sample_map(), defaults=True)
    _, r = restore(robot, tmp_path)
    assert r["ok"] and r["unchanged"] and robot.sent == []


def test_a_restore_the_robot_ignores_changes_nothing_and_says_so(tmp_path):
    robot = SettingsRobot(sample_map(), restore="ignore")
    _, r = restore(robot, tmp_path)
    assert not r["ok"] and "kept" in r["error"] and robot.params[1]["edge_circles"] == 4
    assert [c for c, _ in robot.sent if c == aset.SAVE] == []                         # nothing to put back


def test_a_restore_that_changes_something_else_puts_the_old_settings_back(tmp_path):
    robot = SettingsRobot(sample_map(), restore="odd")
    _, r = restore(robot, tmp_path)
    assert not r["ok"] and r["rollback_ok"] and robot.params[1]["edge_circles"] == 4, r


def test_a_restore_is_done_only_when_two_read_backs_say_defaults(tmp_path):
    robot = SettingsRobot(sample_map())
    reads = []
    real = robot.read

    async def flaky(aid):                       # the read right after the restore is a late id-0 reply; the robot kept its own
        reads.append(aid)
        out = await real(aid)
        if len(reads) == len(robot.map["areas"]) + 2:
            return {**out, "id": 0}
        return out
    robot.restore = "ignore"
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.restore_defaults(w, 1, flaky, REF))
    assert not r["ok"] and r["unverified"] and r["put_back"], r


def test_restore_is_gated_inside_the_lock(tmp_path):
    robot = SettingsRobot(sample_map())
    with pytest.raises(mw.WriteRefused, match="charger"):
        restore(robot, tmp_path, check=lambda: "the robot must be on its charger")
    assert robot.sent == []


def test_undo_restore_saves_the_copy_the_panel_kept_whole(tmp_path):
    robot = SettingsRobot(sample_map())
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.restore_defaults(w, 1, robot.read, REF))
    assert isinstance(r["put_back"], int)
    back = asyncio.run(aset.write(w, 1, None, robot.read, REF, put_back=r["put_back"]))
    assert back["ok"] and back["after"]["id"] == 1 and back["after"]["edge_circles"] == 4, back
    assert robot.params[1]["first_clean_params"]["blade_height"] == 25


def test_undo_restore_takes_only_a_copy_kept_before_a_restore_of_this_area(tmp_path):
    robot = SettingsRobot(sample_map())
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.restore_defaults(w, 1, robot.read, REF))
    sent = len(robot.sent)
    plain = store.save_version("area_params:1", {"at": 1, "settings": {**READ, "edge_circles": 6}})
    plain_id = store.versions_like("area_params:1")[0]["id"]
    for bad in (plain_id, 99999, "7", True):                            # a save's copy, unknown, not an id
        with pytest.raises(ValueError, match="before a restore"):
            asyncio.run(aset.write(w, 1, None, robot.read, REF, put_back=bad))
    with pytest.raises(ValueError, match="before a restore"):          # another area's id
        asyncio.run(aset.write(w, 2, None, robot.read, REF, put_back=r["put_back"]))
    assert len(robot.sent) == sent and plain


def test_undo_restore_is_refused_once_the_area_has_changed_since(tmp_path):
    robot = SettingsRobot(sample_map())
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.restore_defaults(w, 1, robot.read, REF))
    robot.params[1] = {**DEFAULTS, "id": 1, "edge_circles": 3}                # set again in the app since
    with pytest.raises(mw.WriteRefused, match="changed after the restore"):
        asyncio.run(aset.write(w, 1, None, robot.read, REF, put_back=r["put_back"]))


def test_a_save_reports_what_it_changed_with_it_for_the_undo(tmp_path):
    robot = SettingsRobot(sample_map())
    robot.params[1]["current_index"] = 1
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"first_clean_params.blade_height": 22}, robot.read, REF, head=aset.MOWER_PRO))
    assert r["ok"] and set(r["changed"]) == {"first_clean_params.blade_height", "current_index"}
    ev = next(e for e in store.events(5) if e["kind"] == "area_settings_written")
    assert "current_index 1 -> 0" in ev["detail"]
    undo = {k: aset.get(r["before"], k) for k in r["changed"]}               # what the page sends back
    back = asyncio.run(aset.write(w, 1, undo, robot.read, REF, head=aset.MOWER_PRO))
    assert back["ok"] and robot.params[1]["current_index"] == 1 and robot.params[1]["first_clean_params"]["blade_height"] == 25


# -- fields settled by a static read of the app (#14) ---------------------------------------------------------------
def test_the_avoidance_mode_sets_the_area_vision_bits_and_keeps_the_rest():
    out = aset.payload(READ, {"avoidance_level": 0}, 1)                     # Sensitive bypass: vision level 3
    assert out["avoidance_level"] == 0
    assert out["sensor_switch"] == 12 and out["m1pro_sensor_switch"] == 143   # 139: only bits 2-3 moved
    out = aset.payload(READ, {"avoidance_level": 2}, 1)                     # Gentle contact: vision level 1
    assert out["sensor_switch"] == 4 and out["m1pro_sensor_switch"] == 135
    assert aset.payload(READ, {"edge_circles": 3}, 1)["m1pro_sensor_switch"] == 139


def test_the_avoidance_mode_is_locked_when_the_bits_dont_match_the_level():
    odd = {**READ, "sensor_switch": 12}                                      # Sensitive bits with the Moderate level
    with pytest.raises(ValueError, match="sensor_switch"):
        aset.payload(odd, {"avoidance_level": 0}, 1)
    assert aset.avoidance_lock(READ) is None


def test_mowing_height_uses_the_mower_heads_table_and_switches_target_height_off():
    with pytest.raises(ValueError):                                          # no mower head known: read-only
        aset.payload(READ, {"first_clean_params.blade_height": 22}, 1)
    on = {**READ, "current_index": 1}
    out = aset.payload(on, {"first_clean_params.blade_height": 22}, 1, head=aset.MOWER_PRO)      # 3.4 in
    assert out["first_clean_params"]["blade_height"] == 22 and out["current_index"] == 0
    with pytest.raises(ValueError):
        aset.payload(READ, {"first_clean_params.blade_height": 22}, 1, head=aset.MOWER)           # not on its table
    assert aset.payload(READ, {"first_clean_params.blade_height": 24}, 1, head=aset.MOWER)["first_clean_params"]["blade_height"] == 24
    assert aset.payload(on, {"edge_circles": 3}, 1, head=aset.MOWER_PRO)["current_index"] == 1    # height untouched


def test_the_height_tables_run_in_tenths_of_an_inch_from_the_lowest_cut():
    pro = next(f for f in aset.fields_for(aset.MOWER_PRO) if f["key"] == "first_clean_params.blade_height")
    assert pro["editable"] and pro["options"][0] == [100, "0.8 in"] and pro["options"][-1] == [0, "4.0 in"]
    assert dict(pro["options"])[25] == "3.3 in" and len(pro["options"]) == 33
    mower = next(f for f in aset.fields_for(aset.MOWER) if f["key"] == "first_clean_params.blade_height")
    assert mower["options"][0] == [100, "1.2 in"] and dict(mower["options"])[24] == "3.3 in"
    none = next(f for f in aset.fields_for(1) if f["key"] == "first_clean_params.blade_height")
    assert not none["editable"]


def test_in_metric_the_fields_show_cm_and_m_and_us_leaves_them_as_the_app_has_them():
    fields = aset.fields_for(aset.MOWER_PRO)
    assert aset.in_units(fields, "us") is fields
    metric = {f["key"]: f for f in aset.in_units(fields, "metric")}
    height = metric["first_clean_params.blade_height"]
    assert dict(height["options"])[25] == "8.4 cm" and height["options"][0] == [100, "2 cm"]
    assert height["low_unit"] == "cm" and height["low_below"] == round(aset.LOW_CUT_IN * 2.54, 1)
    shows = {f["show"]["unit"] for f in metric.values() if f.get("show")}
    assert shows and not shows & {"in", "ft"}
    assert all(f.get("show", {}).get("unit") != "cm" for f in fields)          # the original fields are untouched


def test_in_metric_pathway_offsets_keep_the_robots_tenth_of_a_metre_grid():
    fields = aset.with_heights(mw.PATHWAY_FIELDS, "blade_height", aset.MOWER_PRO)
    metric = {f["key"]: f for f in aset.in_units(fields, "metric")}
    for key in ("offset_range.0", "offset_range.1", "offset_step"):
        show = metric[key]["show"]
        assert show["unit"] == "cm" and show["per"] == 0.01
        assert show["step"] == show["adv_step"] == show["fine"] == 10 and show["digits"] == 0, key
    us = {f["key"]: f for f in aset.in_units(fields, "us")}
    assert us["offset_step"]["show"]["unit"] == "in"                                  # US: the app's inch steps


def test_the_settings_routes_follow_the_units_setting(tmp_path, monkeypatch):
    _no_write(monkeypatch)
    rec = LabelRec(tmp_path, [3])
    rec.head_type = aset.MOWER_PRO
    words = lambda: [o[1] for f in asyncio.run(main.area_settings(_request(rec), 1))["fields"]   # noqa: E731
                     for o in f.get("options") or [] if isinstance(o[1], str)]
    assert any(w.endswith(" cm") for w in words()) and not any(w.endswith(" in") for w in words())   # metric default
    rec.store.set_setting("weather_sources", {"units": "us"})
    assert any(w.endswith(" in") for w in words()) and not any(w.endswith(" cm") for w in words())


@pytest.mark.parametrize("changes", [{"first_clean_params.turn_type": 3}, {"edge_direction_mode": 2},
                                     {"first_clean_params.land_push_pod_place": 10}, {"current_index": 1},
                                     {"side_enable": False}])
def test_the_static_read_fields_save(changes):
    out = aset.payload(READ, changes, 1)
    for k, v in changes.items():
        assert aset.get(out, k) == v


@pytest.mark.parametrize("changes", [{"first_clean_params.turn_type": 4}, {"edge_direction_mode": 3},
                                     {"first_clean_params.land_push_pod_place": 20}, {"current_index": 2},
                                     {"avoidance_level": 3}, {"enable_clean_times_dis": True}])
def test_values_the_app_does_not_offer_are_refused(changes):
    with pytest.raises(ValueError):
        aset.payload(READ, changes, 1)


def test_the_mower_head_is_the_one_on_the_robot_or_the_last_seen_mowing(tmp_path):
    r = LabelRec(tmp_path, [3])
    assert main._mower_head(r) == (None, None)
    r.store.start_run(time.time() - 100, aset.MOWER_PRO, None)
    r.store.start_run(time.time() - 50, 1, None)                             # a snow run since: not a mower
    assert main._mower_head(r) == (aset.MOWER_PRO, "the last one the panel saw mowing")
    r.head_type = aset.MOWER
    assert main._mower_head(r) == (aset.MOWER, "on the robot")


def test_a_height_save_is_refused_when_the_mower_head_changed_since_the_page_read(tmp_path, monkeypatch):
    _no_write(monkeypatch)
    rec = LabelRec(tmp_path, [3])
    rec.head_type = aset.MOWER                                                # the page showed the Pro's heights
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.put_area_settings(_request(rec), 1, {"changes": {"first_clean_params.blade_height": 28},
                                                              "mower_head": aset.MOWER_PRO}))
    assert e.value.status_code == 409 and "mower head" in e.value.detail


def test_the_page_shows_the_avoidance_mode_locked_when_its_bits_disagree(tmp_path, monkeypatch):
    _no_write(monkeypatch)
    rec = LabelRec(tmp_path, [3])

    async def odd(aid):
        return {**READ, "sensor_switch": 12}
    rec.read_area_params = odd
    got = asyncio.run(main.area_settings(_request(rec), 1))
    assert "sensor_switch" in got["locks"]["avoidance_level"]
    (tmp_path / "b").mkdir()
    plain = LabelRec(tmp_path / "b", [3], records={1: {"id": 1, "labels": [3], "algorithm_type": 0}})
    assert asyncio.run(main.area_settings(_request(plain), 1))["locks"] == {}


# -- review fixes ----------------------------------------------------------------------------------------------------
def test_a_restore_whose_second_read_shows_other_changes_puts_the_old_settings_back(tmp_path):
    robot = SettingsRobot(sample_map(), restore="odd")
    reads = []
    real = robot.read

    async def late(aid):                        # the first read after the restore is a late id-0 reply
        reads.append(aid)
        out = await real(aid)
        return {**out, "id": 0} if len(reads) == len(robot.map["areas"]) + 2 else out
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.restore_defaults(w, 1, late, REF))
    assert not r["ok"] and r["rollback_ok"] and robot.params[1]["edge_circles"] == 4, r


def test_a_restore_the_robot_answers_with_an_error_is_not_reported_as_done(tmp_path):
    robot = SettingsRobot(sample_map(), restore="error")
    store, r = restore(robot, tmp_path)
    assert not r["ok"] and r["unverified"] and r["after"]["id"] == 0 and r["put_back"], r
    assert "state 1" in r["error"] and "defaults" in r["error"]
    ev = next(e for e in store.events(5) if e["kind"] == "area_settings_unverified")
    assert "state 1" in ev["detail"]


def test_undo_restore_of_settings_equal_to_the_defaults_needs_the_areas_own_record_back(tmp_path):
    robot = SettingsRobot(sample_map())
    robot.params[1] = {**DEFAULTS, "id": 1}                  # its own record, holding the defaults' values
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.restore_defaults(w, 1, robot.read, REF))
    assert r["ok"] and 1 not in robot.params
    robot.drop_saves = True                                  # the robot answers the save but keeps the defaults
    back = asyncio.run(aset.write(w, 1, None, robot.read, REF, put_back=r["put_back"]))
    assert not back["ok"] and "id" in back["error"] and back["rollback_ok"], back
    assert 1 not in robot.params                             # still on the defaults: no record was made for it


def test_a_failed_save_of_an_area_on_its_defaults_goes_back_to_the_defaults(tmp_path):
    robot = SettingsRobot(sample_map(), defaults=True, ignore={"edge_circles"})
    _, r = run(robot, tmp_path, {"edge_circles": 3, "en_trimmer": False})
    assert not r["ok"] and r["rollback_ok"], r
    assert (aset.RESTORE, {"id": 1}) in robot.sent and 1 not in robot.params


def test_undo_takes_back_a_height_off_todays_table_from_the_copy_kept_before_the_save(tmp_path):
    robot = SettingsRobot(sample_map())
    robot.params[1]["first_clean_params"]["blade_height"] = 24             # the legacy mower's 3.3 in, under a Pro
    store, w = writer(robot, tmp_path)
    r = asyncio.run(aset.write(w, 1, {"first_clean_params.blade_height": 25}, robot.read, REF, head=aset.MOWER_PRO))
    assert r["ok"] and isinstance(r["undo"], int)
    with pytest.raises(ValueError):                                         # not one of the Pro's choices
        asyncio.run(aset.write(w, 1, {"first_clean_params.blade_height": 24}, robot.read, REF, head=aset.MOWER_PRO))
    back = asyncio.run(aset.write(w, 1, {"first_clean_params.blade_height": 24}, robot.read, REF, head=aset.MOWER_PRO,
                                  undo=r["undo"]))
    assert back["ok"] and robot.params[1]["first_clean_params"]["blade_height"] == 24, back
    with pytest.raises(ValueError):                                         # only the kept value, not any other
        asyncio.run(aset.write(w, 1, {"first_clean_params.blade_height": 23}, robot.read, REF, head=aset.MOWER_PRO,
                                      undo=r["undo"]))
    with pytest.raises(ValueError, match="kept"):                           # another area's copy
        asyncio.run(aset.write(w, 2, {"first_clean_params.blade_height": 24}, robot.read, REF, head=aset.MOWER_PRO,
                                      undo=r["undo"]))


def test_the_mower_head_is_asked_again_under_the_writers_lock(tmp_path, monkeypatch):
    rec = LabelRec(tmp_path, [3])
    rec.head_type = aset.MOWER_PRO
    seen = {}

    async def fake(writer, aid, changes, read, ref, check=None, **kw):
        seen["before"] = check()
        rec.head_type = aset.MOWER                                           # swapped while the write waited
        seen["after"] = check()
        return {"ok": True}
    monkeypatch.setattr(aset, "write", fake)
    asyncio.run(main.put_area_settings(_request(rec), 1, {"changes": {"first_clean_params.blade_height": 28},
                                                          "mower_head": aset.MOWER_PRO}))
    assert seen["before"] is None and "mower head changed" in seen["after"]
    rec.head_type = aset.MOWER_PRO                                           # a change without a height: no head check
    asyncio.run(main.put_area_settings(_request(rec), 1, {"changes": {"edge_circles": 3}}))
    rec.head_type = aset.MOWER
    assert seen["after"] is None
