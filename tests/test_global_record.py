"""The shared writer of the robot's global settings (app/globalrecord.py, ADR 0022), on its own: a caller changes only
the keys of its whitelist, every other key goes back as read, and a value the robot didn't keep puts the old record
back. The snow preferences' own rules are in tests/test_snow_prefs.py."""
import asyncio

import pytest

from app import demo_robot, globalrecord
from app import mapwrite as mw
from app.store import Store
from tests.test_snow_prefs import Robot, _none

REC = demo_robot.global_params()


def toy(keys=("recharge_battery",), check=None, event="toy"):
    """A caller standing in for a feature (the fence switch, a head's settings) that changes `keys`."""
    return globalrecord.Caller(event=event, keys=frozenset(keys), label=lambda k: k.replace("_", " "),
                               check=check or (lambda rec, changes: dict(changes)))


def run(robot, tmp_path, caller, changes, **kw):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    return store, asyncio.run(globalrecord.write(w, caller, changes, robot.read, **kw))


@pytest.mark.parametrize("key", ["enable_weather_schedule", "max_vel", "id", "not_a_key"])
def test_a_key_outside_the_callers_whitelist_is_refused_before_anything_is_sent(tmp_path, key):
    robot = Robot()
    with pytest.raises(ValueError, match="cannot be changed here"):
        run(robot, tmp_path, toy(), {key: 1})
    assert robot.sent == []


def test_a_check_that_answers_with_another_key_is_refused(tmp_path):
    robot = Robot()
    sneaky = toy(check=lambda rec, changes: {**changes, "enable_elec_fence": True})
    with pytest.raises(ValueError, match="enable_elec_fence cannot be changed here"):
        run(robot, tmp_path, sneaky, {"recharge_battery": 30})
    assert robot.sent == []


@pytest.mark.parametrize("keys", [("id",), ("max_vel",), ("enable_charging_retry",), ("brand_new",), ()])
def test_a_whitelist_may_hold_only_keys_of_the_apps_save(keys):
    with pytest.raises(ValueError):
        toy(keys)


def test_every_other_key_goes_back_as_read_in_the_apps_order(tmp_path):
    robot = Robot()
    store, r = run(robot, tmp_path, toy(), {"recharge_battery": 30})
    assert r["ok"] and not r.get("unchanged"), r
    (cmd, sent), = robot.sent
    assert cmd == globalrecord.SAVE and list(sent) == list(globalrecord.MODEL_KEYS)
    assert sent["recharge_battery"] == 30
    assert {k: v for k, v in sent.items() if k != "recharge_battery"} == \
        {k: REC[k] for k in globalrecord.MODEL_KEYS if k != "recharge_battery"}
    assert any(e["kind"] == "toy_written" for e in store.events(5))
    assert store.versions("global_params")                           # the read was kept before the send


def test_the_check_decides_the_value_sent(tmp_path):
    robot = Robot()
    halve = toy(check=lambda rec, changes: {k: v // 2 for k, v in changes.items()})
    run(robot, tmp_path, halve, {"recharge_battery": 60})
    assert robot.sent[0][1]["recharge_battery"] == 30


def test_a_check_that_refuses_sends_nothing(tmp_path):
    def no(rec, changes):
        raise ValueError("not that")
    robot = Robot()
    with pytest.raises(ValueError, match="not that"):
        run(robot, tmp_path, toy(check=no), {"recharge_battery": 30})
    assert robot.sent == []


def test_vet_runs_after_the_check_and_can_refuse(tmp_path):
    def vet(before, changes):
        raise ValueError("confirm first")
    robot = Robot()
    with pytest.raises(ValueError, match="confirm first"):
        run(robot, tmp_path, toy(), {"recharge_battery": 30}, vet=vet)
    assert robot.sent == []


def test_a_mismatch_puts_the_old_record_back(tmp_path):
    robot = Robot(ignore={"recharge_battery"})
    store, r = run(robot, tmp_path, toy(("recharge_battery", "resume_battery")),
                   {"recharge_battery": 30, "resume_battery": 90})
    assert not r["ok"] and r["rollback_ok"] and "recharge_battery" in r["error"], r
    assert robot.rec["resume_battery"] == REC["resume_battery"]        # the other change went back
    assert [c for c, _ in robot.sent] == [globalrecord.SAVE] * 2
    assert robot.sent[1][1] == globalrecord.as_read(REC)
    assert any(e["kind"] == "toy_failed" and "restored" in e["detail"] for e in store.events(5))


def test_expect_counts_only_the_callers_keys(tmp_path):
    robot = Robot()
    _, r = run(robot, tmp_path, toy(), {"recharge_battery": 30}, expect={"max_vel": "anything"})
    assert r["ok"]
    with pytest.raises(mw.WriteRefused, match="changed since"):
        run(Robot(), tmp_path, toy(), {"recharge_battery": 31}, expect={"recharge_battery": -1})


def test_an_unchanged_value_sends_nothing(tmp_path):
    robot = Robot()
    _, r = run(robot, tmp_path, toy(), {"recharge_battery": REC["recharge_battery"]})
    assert r["ok"] and r["unchanged"] and robot.sent == []


def test_two_callers_keep_their_own_events_and_whitelists(tmp_path):
    robot = Robot()
    a, b = toy(("recharge_battery",), event="first"), toy(("enable_elec_fence",), event="second")
    store, _ = run(robot, tmp_path, a, {"recharge_battery": 30})
    with pytest.raises(ValueError, match="cannot be changed here"):
        run(robot, tmp_path, b, {"recharge_battery": 31})
    kinds = [e["kind"] for e in store.events(5)]
    assert "first_written" in kinds and not any(k.startswith("second") for k in kinds)
