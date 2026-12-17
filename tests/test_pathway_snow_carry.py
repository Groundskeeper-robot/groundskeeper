"""A pathway reshaped in Map Studio is sent as a new pathway plus a delete of the old one, so the robot gives it a new
id. Its snow blower settings must go with it, as its mowing settings do: read before the send, saved onto the new
pathway, read back; refused rather than reset when they can't be read. Synthetic map and settings."""
import asyncio
import copy
import re
from pathlib import Path

import pytest

from app import mapstudio as ms, mapwrite as mw
from app.store import Store
from tests.test_mapstudio import REF, lonlat, sample_map
from tests.test_mapwrite import FakeRobot

# A pathway's snow settings record, flat as read_pathway_params answers it (values made up, in the app's ranges).
SNOW = {"roller_speed": 1800, "chute_0_angle": 0, "chute_180_angle": 175, "pitch_0_angle": 42, "pitch_45_angle": 10,
        "land_push_pod_place": 64, "rotate_push_pod_place": 20, "plan_speed": 0.6, "obs_avoid": True, "sensor_switch": 1}


class SnowRobot(FakeRobot):
    """FakeRobot that also keeps each pathway's snow settings: read_pathway_params answers id 0 (the robot's defaults)
    for a pathway never saved, save_pathway_params stores what it is sent."""

    # What the robot holds, for a pathway, for the keys the app's save leaves out (made up, unlike SNOW's).
    OWN = {"rotate_push_pod_place": 5, "sensor_switch": 0}

    def __init__(self, raw, snow=None, snow_fail=False, drop_snow_save=False, keep_saves=None, **kw):
        super().__init__(raw, **kw)
        self.snow = copy.deepcopy(snow or {})
        self.snow_fail, self.drop_snow_save = snow_fail, drop_snow_save
        self.keep_saves = keep_saves               # only this many snow saves stick (None: all)

    def _apply(self, cmd, payload):
        if cmd == "save_pathway_params" and cmd not in self.fail:
            stick = not self.drop_snow_save and (self.keep_saves is None or self.keep_saves > 0)
            if self.keep_saves is not None:
                self.keep_saves -= 1
            if stick:            # only what was sent; the left-out keys are the robot's own; a null its default
                kept = {**self.OWN, **copy.deepcopy(payload)}
                if kept.get("heavy_snow_mode", False) is None:
                    kept["heavy_snow_mode"] = False
                self.snow[payload["id"]] = kept
            return {"state": 0, "msg": "", "data": ""}
        return super()._apply(cmd, payload)

    async def read_snow(self, cmd, fid):
        assert cmd == "read_pathway_params"
        if self.snow_fail:
            raise TimeoutError("no answer in 15 s")
        rec = self.snow.get(fid)
        return {"state": 0, "data": copy.deepcopy(rec) if rec else {**SNOW, "plan_speed": 0.4, "id": 0}}


@pytest.fixture(autouse=True)
def carry_on(monkeypatch):
    """The carry as it works once replayed; the tests of the gate turn it off themselves."""
    monkeypatch.setattr(mw, "SNOW_CARRY_PROVED", True)


def writer(robot, tmp_path, snow=True):
    store = Store(str(tmp_path))
    return store, mw.MapWriter(store, robot.publish, robot.expect, robot.read_map, robot.read_params,
                               lambda: "user@example.com", read_snow=robot.read_snow if snow else None)


def reshaped():
    base = sample_map()
    ring = [lonlat(p["x"], p["y"]) for p in base["pathways"][0]["range"]]
    ring[1] = lonlat(30, 7)
    draft, _ = ms.apply_edit(base, {"op": "shape", "kind": "pathways", "id": 52, "coords": ring}, REF)
    return base, draft


def test_a_reshaped_pathway_keeps_its_snow_settings(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}})
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    cmds = [c for c, _ in robot.sent]
    assert cmds == ["save_pathway", "save_mower_pathway_params", "save_pathway_params", "del_pathway",
                    "upload_cloud_map_backup"]
    sent = dict(robot.sent[2][1])
    assert sent["id"] == 900 and sent["roller_speed"] == 1800 and sent["plan_speed"] == 0.6
    assert sent["land_push_pod_place"] == 64
    assert robot.snow[900]["roller_speed"] == 1800


def test_a_pathway_whose_snow_settings_were_never_saved_sends_none(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base)                                   # every read answers id 0: the robot's defaults
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    assert "save_pathway_params" not in [c for c, _ in robot.sent]


def test_snow_settings_that_cannot_be_read_refuse_the_send(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}}, snow_fail=True)
    _, w = writer(robot, tmp_path)
    try:
        asyncio.run(w.write(base, draft, REF))
    except mw.WriteRefused as exc:
        assert "snow settings of pathway 52" in str(exc) and "nothing was sent" in str(exc)
    else:
        raise AssertionError("the send went ahead")
    assert robot.sent == [] or all(c in mw.BOOKKEEPING for c, _ in robot.sent)


def test_snow_settings_with_a_field_the_panel_does_not_know_refuse_the_send(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52, "new_firmware_field": 3}})
    _, w = writer(robot, tmp_path)
    try:
        asyncio.run(w.write(base, draft, REF))
    except mw.WriteRefused as exc:
        assert "can't be saved back" in str(exc) and "new_firmware_field" in str(exc)
    else:
        raise AssertionError("the send went ahead")


def test_snow_settings_that_do_not_read_back_undo_the_send(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}}, drop_snow_save=True)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and any("snow settings did not carry over" in p for p in r["problems"]), r
    assert 900 not in [f["id"] for f in robot.map["pathways"]]          # the new one removed
    assert mw._same_shapes(base, robot.map, REF)                       # the old one put back (under a new id)


def test_an_undo_that_puts_a_pathway_back_restores_its_snow_settings(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}}, fail={"upload_cloud_map_backup"})
    _, w = writer(robot, tmp_path)
    # the delete lands but its reply says it failed, so the pathway is put back under a new id
    robot.fail = {"del_pathway"}
    real = robot._apply

    def landed(cmd, payload):
        if cmd == "del_pathway" and "del_pathway" in robot.fail:
            robot.fail.discard(cmd)
            FakeRobot._apply(robot, cmd, payload)
            return {"state": -1, "msg": "refused"}
        return real(cmd, payload)
    robot._apply = landed
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"]
    saves = [p for c, p in robot.sent if c == "save_pathway_params"]
    assert len(saves) == 2 and all(p["roller_speed"] == 1800 for p in saves)     # the new one, then the put-back
    assert r["rollback_ok"] is True and r["after_rollback"] == [], r          # and the put-back read back clean


def test_a_record_without_heavy_snow_mode_reads_back_with_the_default_and_passes(tmp_path):
    """An old record lacking heavy_snow_mode is saved with null for it; the robot keeps its default (False). That is
    no mismatch, forward or after an undo's put-back."""
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}})
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    sent = next(p for c, p in robot.sent if c == "save_pathway_params")
    assert "heavy_snow_mode" in sent and sent["heavy_snow_mode"] is None
    new_id = max(robot.snow)
    assert robot.snow[new_id]["heavy_snow_mode"] is False
    assert asyncio.run(w._snow_carried(new_id, {**SNOW, "id": 52})) is None


def test_left_out_keys_that_differ_do_not_fail_the_send(tmp_path):
    """rotate_push_pod_place and sensor_switch aren't in the app's save: the new pathway has the robot's own values."""
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52, "rotate_push_pod_place": 33, "sensor_switch": 9}})
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    sent = next(p for c, p in robot.sent if c == "save_pathway_params")
    assert "rotate_push_pod_place" not in sent and "sensor_switch" not in sent


def test_a_put_back_whose_snow_settings_did_not_stick_says_so(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}}, keep_saves=1)
    real = robot._apply

    def landed(cmd, payload):                       # the delete lands but its reply says it failed
        if cmd == "del_pathway" and not getattr(robot, "_done", False):
            robot._done = True
            FakeRobot._apply(robot, cmd, payload)
            return {"state": -1, "msg": "refused"}
        return real(cmd, payload)
    robot._apply = landed
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert not r["ok"] and r["rollback_ok"] is False, r
    assert any("snow settings were not put back" in x for x in r["after_rollback"]), r


def test_a_writer_without_a_snow_read_still_writes(tmp_path):
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}})
    _, w = writer(robot, tmp_path, snow=False)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"], r
    assert "save_pathway_params" not in [c for c, _ in robot.sent]


def test_the_carry_stays_off_until_map_writes_md_has_its_replayed_on_a_robot_line():
    text = (Path(__file__).resolve().parents[1] / "docs" / "dev" / "map-writes.md").read_text(encoding="utf-8")
    part = re.search(r"\n### Carrying a pathway's snow settings\n(.*?)(?=\n##)", text, re.S)
    assert part, "docs/dev/map-writes.md lacks its part on carrying a pathway's snow settings"
    src = Path(mw.__file__).read_text(encoding="utf-8")       # the module's own value, not this file's fixture
    value = re.search(r"^SNOW_CARRY_PROVED = (True|False)$", src, re.M)
    assert value, "app/mapwrite.py sets SNOW_CARRY_PROVED to a plain True or False"
    assert (value.group(1) == "True") is ("**Replayed on a robot**" in part.group(1))


def test_while_off_a_reshape_that_would_reset_snow_settings_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "SNOW_CARRY_PROVED", False)
    base, draft = reshaped()
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}})
    _, w = writer(robot, tmp_path)
    try:
        asyncio.run(w.write(base, draft, REF))
        raise AssertionError("not refused")
    except mw.WriteRefused as exc:
        assert "would go back to the robot's defaults" in str(exc) and "Nothing was sent" in str(exc)
    assert robot.sent == []


def test_while_off_a_pathway_on_the_defaults_is_reshaped_with_no_snow_save(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "SNOW_CARRY_PROVED", False)
    base, draft = reshaped()
    robot = SnowRobot(base)
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"] and r["verified"], r
    assert not [c for c, _ in robot.sent if c == "save_pathway_params"]


def test_while_off_a_plain_pathway_delete_reads_no_snow_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "SNOW_CARRY_PROVED", False)
    base = sample_map()
    draft, _ = ms.apply_edit(base, {"op": "delete", "kind": "pathways", "id": 52}, REF)
    robot = SnowRobot(base, snow={52: {**SNOW, "id": 52}}, snow_fail=True)    # a read would refuse
    _, w = writer(robot, tmp_path)
    r = asyncio.run(w.write(base, draft, REF))
    assert r["ok"], r                                            # snow_fail: a snow read would have refused it
    assert "del_pathway" in [c for c, _ in robot.sent] and "save_pathway_params" not in [c for c, _ in robot.sent]
