"""Work Preferences of heads nobody here owns (#328, #332; app/headprefs.py, ADR 0025): the Leaf Blower's obstacle
avoidance mode and the trimmer module's settings are callers of the shared global-record writer, each untested on a
robot, for a person only, after the danger confirm, docked with no plan or recharge, and only with the head (and the
trimmer) reported. Also the identity replay's route and its mark. All synthetic."""
import asyncio
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import control, demo_robot, globalrecord, headprefs, heads, telemetry
from app import mapwrite as mw
from app.store import Store
from tests.test_snow_prefs import Robot, _none

REC = demo_robot.global_params()
ROOT = Path(__file__).resolve().parent.parent


def run(robot, tmp_path, which, changes, confirmed=True, **kw):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    return store, asyncio.run(headprefs.write(w, which, changes, robot.read, confirmed=confirmed, **kw))


def rows(which, rec=REC):
    return {f["key"]: f for f in headprefs.FIELDS[which](rec)}


# -- the rows ---------------------------------------------------------------------------------------------------------
def test_every_row_that_can_change_is_marked_untested_on_a_robot():
    for which in ("blower", "trimmer"):
        assert all(f["untested"] for f in headprefs.FIELDS[which](REC) if f["key"] in headprefs.CALLERS[which].keys)
        assert headprefs.CALLERS[which].untested
    assert rows("trimmer")["trimmer_blade_speed"]["untested"] is False      # read-only: never changed here


def test_the_blower_has_one_switch_and_none_of_the_keys_the_app_never_writes():
    assert list(rows("blower")) == ["enable_blower_bypass"]
    assert headprefs.BLOWER.keys == {"enable_blower_bypass"}
    for key in ("max_blower_speed", "stop_blower_speed", "close_blower_battery"):
        assert key in globalrecord.LEFT_OUT and key not in headprefs.BLOWER.keys


def test_the_trimmer_rows_follow_the_app_and_the_blade_speed_is_read_only():
    r = rows("trimmer")
    assert list(r) == ["en_trimmer", "trimming_moving_speed", "trimmer_line_feed_frequency", "trimmer_blade_speed"]
    assert headprefs.TRIMMER.keys == {"en_trimmer", "trimming_moving_speed", "trimmer_line_feed_frequency"}
    assert [o[0] for o in r["trimming_moving_speed"]["options"]] == [0.1, 0.2, 0.3]
    assert (r["trimmer_line_feed_frequency"]["min"], r["trimmer_line_feed_frequency"]["max"]) == (1, 30)
    assert r["trimmer_blade_speed"]["why"] and not any(r[k]["why"] for k in headprefs.TRIMMER_KEYS)
    assert "6500" not in r["trimmer_blade_speed"]["help"]                 # the robot holds the app's 6500
    other = rows("trimmer", {**REC, "trimmer_blade_speed": 5000})["trimmer_blade_speed"]
    assert "6500" in other["help"] and other["value"] == 5000


@pytest.mark.parametrize("speed, why", [(0.0, None), (0.2, None), (0.2004, None), (0.25, "not one of"),
                                        (None, "does not report")])
def test_a_moving_speed_off_the_apps_choices_is_read_only_except_nothing_picked(speed, why):
    row = rows("trimmer", {**REC, "trimming_moving_speed": speed})["trimming_moving_speed"]
    assert (row["why"] is None) if why is None else (why in row["why"])
    assert row["unlisted"] == "not set"


@pytest.mark.parametrize("feed, why", [(1, None), (30, None), (0, "outside"), (31, "outside"), (5.5, "whole"),
                                       (None, "whole"), (True, "whole")])
def test_a_line_feed_frequency_outside_the_panels_range_is_read_only(feed, why):
    row = rows("trimmer", {**REC, "trimmer_line_feed_frequency": feed})["trimmer_line_feed_frequency"]
    assert (row["why"] is None) if why is None else (why in row["why"])


# -- the writes -------------------------------------------------------------------------------------------------------
def test_the_blower_switch_saves_the_whole_record_with_one_key_changed(tmp_path):
    robot = Robot({**REC, "enable_blower_bypass": False})
    store, r = run(robot, tmp_path, "blower", {"enable_blower_bypass": True})
    assert r["ok"], r
    (cmd, sent), = robot.sent
    assert cmd == globalrecord.SAVE and list(sent) == list(globalrecord.MODEL_KEYS)
    assert sent == {**globalrecord.as_read({**REC, "enable_blower_bypass": False}), "enable_blower_bypass": True}
    assert any(e["kind"] == "blower_prefs_written" and e["detail"].startswith("untested on a robot")
               for e in store.events(5))


def test_the_trimmer_settings_save_and_go_back_as_the_robot_reported_the_blade_speed(tmp_path):
    robot = Robot({**REC, "trimming_moving_speed": 0.0, "trimmer_blade_speed": 5000})
    _, r = run(robot, tmp_path, "trimmer", {"en_trimmer": False, "trimming_moving_speed": 0.2,
                                            "trimmer_line_feed_frequency": 12})
    assert r["ok"], r
    sent = robot.sent[0][1]
    assert (sent["en_trimmer"], sent["trimming_moving_speed"], sent["trimmer_line_feed_frequency"]) == (False, 0.2, 12)
    assert sent["trimmer_blade_speed"] == 5000                               # as read, never the app's 6500
    assert isinstance(sent["trimmer_line_feed_frequency"], int)


@pytest.mark.parametrize("which, changes", [
    ("blower", {"enable_blower_bypass": 1}), ("blower", {"enable_blower_bypass": "on"}),
    ("trimmer", {"en_trimmer": None}), ("trimmer", {"trimming_moving_speed": 0.15}),
    ("trimmer", {"trimming_moving_speed": 0.0}), ("trimmer", {"trimming_moving_speed": True}),
    ("trimmer", {"trimmer_line_feed_frequency": 0}), ("trimmer", {"trimmer_line_feed_frequency": 31}),
    ("trimmer", {"trimmer_line_feed_frequency": 2.5}), ("trimmer", {"trimmer_line_feed_frequency": True})])
def test_a_value_outside_the_apps_choices_or_the_panels_range_is_refused(tmp_path, which, changes):
    robot = Robot()
    with pytest.raises(ValueError):
        run(robot, tmp_path, which, changes)
    assert robot.sent == []


@pytest.mark.parametrize("which, key", [
    ("blower", "max_blower_speed"), ("blower", "en_trimmer"), ("blower", "enable_snowbot_bypass"),
    ("trimmer", "trimmer_blade_speed"), ("trimmer", "enable_blower_bypass"), ("trimmer", "close_roller_battery"),
    ("trimmer", "id")])
def test_only_the_callers_own_keys_can_change(tmp_path, which, key):
    robot = Robot()
    with pytest.raises(ValueError, match="cannot be changed here"):
        run(robot, tmp_path, which, {key: 1})
    assert robot.sent == []


def test_a_read_only_row_cannot_be_written(tmp_path):
    robot = Robot({**REC, "trimmer_line_feed_frequency": 45})
    with pytest.raises(ValueError, match="outside"):
        run(robot, tmp_path, "trimmer", {"trimmer_line_feed_frequency": 10})
    assert robot.sent == []


@pytest.mark.parametrize("which, changes", [("blower", {"enable_blower_bypass": False}),
                                            ("trimmer", {"en_trimmer": False})])
def test_every_change_needs_the_danger_confirm(tmp_path, which, changes):
    robot = Robot()
    with pytest.raises(ValueError, match="confirm"):
        run(robot, tmp_path, which, changes, confirmed=False)
    assert robot.sent == []


def test_a_value_the_robot_did_not_keep_puts_the_record_back_and_is_logged_untested(tmp_path):
    robot = Robot(ignore={"trimmer_line_feed_frequency"})
    store, r = run(robot, tmp_path, "trimmer", {"en_trimmer": False, "trimmer_line_feed_frequency": 9})
    assert not r["ok"] and r["rollback_ok"] and robot.rec == REC, r
    logged = [json.loads(x["args"]) for x in store.control_log(10) if x["cmd"] == globalrecord.SAVE]
    assert len(logged) == 2 and all(a["untested"] == "untested on a robot" and a["caller"] == "trimmer_prefs"
                                    for a in logged)
    assert set(logged[0]) == {"id", "caller", "untested", *headprefs.TRIMMER_KEYS}      # never the whole record
    assert any(e["kind"] == "trimmer_prefs_failed" and e["detail"].startswith("untested on a robot")
               for e in store.events(5))


# -- who, when and with which head --------------------------------------------------------------------------------------
@pytest.mark.parametrize("head, age, why", [
    (2, 5.0, None), (1, 5.0, "leaf blower"), (None, 5.0, "leaf blower"), (2, 99999.0, "leaf blower"),
    (2, -3.0, "leaf blower"), (True, 5.0, "leaf blower")])
def test_the_blower_needs_the_leaf_blower_by_a_fresh_report(head, age, why):
    got = headprefs.attached("blower", head, age)
    assert got is None if why is None else why in got


@pytest.mark.parametrize("head, comm, comm_age, why", [
    (3, 1, 5.0, None), (5, 1, 5.0, None), (4, 1, 5.0, None),
    (99, 1, 5.0, "Mower, Mower Pro or Smart Cover"), (10, 1, 5.0, "Mower, Mower Pro or Smart Cover"),
    (1, 1, 5.0, "Mower, Mower Pro or Smart Cover"), (5, 0, 5.0, "no trimmer fitted"),
    (5, None, None, "not reported a trimmer"), (5, 1, 99999.0, "not reported a trimmer"),
    (5, True, 5.0, "not reported a trimmer")])
def test_the_trimmer_needs_a_host_head_and_the_trimmer_reported(head, comm, comm_age, why):
    got = headprefs.attached("trimmer", head, 5.0, comm, comm_age)
    assert got is None if why is None else why in got


@pytest.mark.parametrize("value, why", [(0, None), (-1, None), (4, None), (1, "under way"), (2, "under way"),
                                        (None, "unknown"), (1.5, "unknown"), (True, "unknown")])
def test_a_recharge_under_way_refuses_as_the_apps_busy_check_reads_it(value, why):
    got = headprefs.recharge_busy(value)
    assert got is None if why is None else why in got


def test_the_trimmer_report_is_read_from_the_robots_running_status():
    got = telemetry.device_settings({"RunningStatusMSG": {"trimmer_comm_status": 1}})
    assert got == {"trimmer_comm": 1}
    assert telemetry.device_settings({"RunningStatusMSG": {"trimmer_comm_status": "1"}}) == {"trimmer_comm": None}


# -- the routes -------------------------------------------------------------------------------------------------------
def _request(tmp_path, head=2, t=None, head_age=5.0, comm=(None, None), who=None, rec=REC):
    """A request whose settings gate is open (docked, idle, map writing on) with `head` on the robot."""
    robot = Robot(rec)
    store = Store(str(tmp_path))
    store.set_setting("map_write_enabled", True)
    writer = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")

    async def request(cmd, timeout=15, payload=None):
        assert (cmd, payload) == ("read_global_params", {"id": 1})
        return await robot.read()
    r = SimpleNamespace(store=store, t={"charging": 2, "planning": 0, "recharging": 0} if t is None else t,
                        snapshot_at=time.time(), run_id=None, plan_active=lambda: False, can_read=lambda: True,
                        request=request, sn="YB0000DEMO0001", head_type=head, head_at=time.time() - head_age,
                        device_setting=lambda name, now=None: comm if name == "trimmer_comm" else (None, None))
    ops = SimpleNamespace(link=SimpleNamespace(why_no_writes=lambda: None), map_writer=writer,
                          controller=SimpleNamespace(start_settling=lambda: None))
    app = SimpleNamespace(state=SimpleNamespace(rec=r, ops=ops, store=store))
    return SimpleNamespace(app=app, state=SimpleNamespace(who=who)), robot


def _put(req, path_fn, body):
    return asyncio.run(path_fn(req, body))


def test_the_blower_page_gets_its_row_marked_untested_and_no_block_with_the_leaf_blower_docked(tmp_path):
    from app import main
    req, _ = _request(tmp_path)
    d = asyncio.run(main.blower_preferences(req))
    assert [f["key"] for f in d["fields"]] == ["enable_blower_bypass"] and d["blocked"] is None
    assert d["untested"] is True and "YB0000DEMO0001" not in str(d)


def test_a_blower_save_through_the_route_needs_confirm_true(tmp_path):
    from app import main
    req, robot = _request(tmp_path)
    with pytest.raises(HTTPException) as e:
        _put(req, main.put_blower_preferences, {"changes": {"enable_blower_bypass": False}, "confirm": "yes"})
    assert e.value.status_code == 400 and robot.sent == []
    r = _put(req, main.put_blower_preferences, {"changes": {"enable_blower_bypass": False},
                                                "expect": {"enable_blower_bypass": True}, "confirm": True})
    assert r["ok"] and robot.rec["enable_blower_bypass"] is False and r["fields"][0]["value"] is False


@pytest.mark.parametrize("who", ["token", "internal"], ids=["an API token", "an assistant"])
def test_only_a_person_saves_a_heads_preferences(tmp_path, who):
    from app import main
    req, robot = _request(tmp_path, who=who)
    with pytest.raises(HTTPException) as e:
        _put(req, main.put_blower_preferences, {"changes": {"enable_blower_bypass": False}, "confirm": True})
    assert e.value.status_code == 403 and robot.sent == []


@pytest.mark.parametrize("t, why", [
    ({"charging": 0, "planning": 0, "recharging": 0}, "charger"),
    ({"charging": 2, "planning": 1, "recharging": 0}, "plan"),
    ({"charging": 2, "recharging": 0}, "planning flag"),
    ({"charging": 2, "planning": 0, "recharging": 2}, "recharge is under way"),
    ({"charging": 2, "planning": 0}, "recharge state is unknown")])
def test_a_heads_preferences_are_refused_off_the_charger_or_while_a_plan_or_recharge_runs(tmp_path, t, why):
    from app import main
    req, robot = _request(tmp_path, t=t)
    assert why in asyncio.run(main.blower_preferences(req))["blocked"]
    with pytest.raises(HTTPException) as e:
        _put(req, main.put_blower_preferences, {"changes": {"enable_blower_bypass": False}, "confirm": True})
    assert e.value.status_code == 409 and why in e.value.detail and robot.sent == []


def test_map_writing_off_refuses(tmp_path):
    from app import main
    req, robot = _request(tmp_path)
    req.app.state.store.set_setting("map_write_enabled", False)
    with pytest.raises(HTTPException) as e:
        _put(req, main.put_blower_preferences, {"changes": {"enable_blower_bypass": False}, "confirm": True})
    assert e.value.status_code == 409 and "switched off" in e.value.detail and robot.sent == []


def test_the_trimmer_route_needs_the_trimmer_reported_on_a_host_head(tmp_path):
    from app import main
    req, robot = _request(tmp_path, head=5, comm=(0, 3.0))
    assert "no trimmer fitted" in asyncio.run(main.trimmer_preferences(req))["blocked"]
    with pytest.raises(HTTPException) as e:
        _put(req, main.put_trimmer_preferences, {"changes": {"en_trimmer": False}, "confirm": True})
    assert e.value.status_code == 409 and robot.sent == []
    req, robot = _request(tmp_path / "b", head=5, comm=(1, 3.0))
    d = asyncio.run(main.trimmer_preferences(req))
    assert d["blocked"] is None and all(f["untested"] for f in d["fields"] if f["key"] in headprefs.TRIMMER_KEYS)
    r = _put(req, main.put_trimmer_preferences, {"changes": {"trimming_moving_speed": 0.1}, "confirm": True})
    assert r["ok"] and robot.rec["trimming_moving_speed"] == 0.1


# -- the identity replay's route ----------------------------------------------------------------------------------------
def test_the_replay_route_sends_the_record_back_and_reports_the_match(tmp_path):
    from app import main
    req, robot = _request(tmp_path, head=1)
    with pytest.raises(HTTPException) as e:
        _put(req, main.replay_snow_preferences, {})
    assert e.value.status_code == 400 and robot.sent == []
    r = _put(req, main.replay_snow_preferences, {"confirm": True})
    assert r["ok"] and r["matched"] is True and r["untested"] is True, r
    assert robot.sent == [(globalrecord.SAVE, globalrecord.as_read(REC))] and "before" not in r


@pytest.mark.parametrize("who", ["token", "internal"])
def test_only_a_person_replays(tmp_path, who):
    from app import main
    req, robot = _request(tmp_path, head=1, who=who)
    with pytest.raises(HTTPException) as e:
        _put(req, main.replay_snow_preferences, {"confirm": True})
    assert e.value.status_code == 403 and robot.sent == []


@pytest.mark.parametrize("head, t, why", [
    (1, {"charging": 0, "planning": 0}, "charger"), (5, None, "snow blower"),
    (1, {"charging": 2}, "planning flag")])
def test_the_replay_is_gated_as_the_snow_preferences_save(tmp_path, head, t, why):
    from app import main
    req, robot = _request(tmp_path, head=head, t=t)
    with pytest.raises(HTTPException) as e:
        _put(req, main.replay_snow_preferences, {"confirm": True})
    assert e.value.status_code == 409 and why in e.value.detail and robot.sent == []


def test_the_replay_stays_marked_until_protocol_md_has_its_replayed_on_a_robot_line():
    """ADR 0025: the mark comes off with the first proof. control.UNPROVED names the replay exactly while the docs'
    section for it has no **Replayed on a robot** line."""
    text = (ROOT / "docs" / "dev" / "protocol.md").read_text(encoding="utf-8")
    section = re.search(r"\n## Work Preferences of heads nobody here owns\n(.*?)(?=\n## )", text, re.S)
    assert section, "docs/dev/protocol.md lacks its section on the replay and the unowned heads"
    replay = re.search(r"\n### The identity replay\n(.*?)(?=\n### |\Z)", section.group(1), re.S)
    assert replay, "the section has no identity replay part"
    proved = "**Replayed on a robot**" in replay.group(1)
    assert (globalrecord.REPLAY in control.UNPROVED) is not proved


def test_the_direct_motor_commands_stay_never_sent():
    from app.commands import READ_ONLY_COMMANDS, ReadOnlyViolation, check_command
    for cmd in ("blower_speed", "cmd_trimmer"):
        assert cmd not in control.CATALOGUE and cmd not in mw.WRITE_COMMANDS and cmd not in READ_ONLY_COMMANDS
        with pytest.raises(ReadOnlyViolation):
            check_command(cmd)
    assert heads.untested(heads.BLOWER) and heads.untested(heads.MOWER_PRO, trimmer=True)
