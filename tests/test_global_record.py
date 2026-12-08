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
    _, r = run(robot, tmp_path, halve, {"recharge_battery": 60})
    assert r["ok"] and robot.sent[0][1]["recharge_battery"] == 30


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


def test_two_callers_keep_their_own_whitelists_and_events(tmp_path):
    robot = Robot()
    a, b = toy(("recharge_battery",), event="first"), toy(("enable_elec_fence",), event="second")
    with pytest.raises(ValueError, match="cannot be changed here"):
        run(robot, tmp_path, b, {"recharge_battery": 31})
    store, _ = run(robot, tmp_path, a, {"recharge_battery": 30})
    _, r = run(robot, tmp_path, b, {"enable_elec_fence": not REC["enable_elec_fence"]})
    assert r["ok"] and robot.rec["recharge_battery"] == 30
    kinds = [e["kind"] for e in store.events(10)]
    assert "first_written" in kinds and "second_written" in kinds


def test_a_whitelist_handed_in_as_a_set_cannot_be_widened_later(tmp_path):
    keys = {"recharge_battery"}
    c = globalrecord.Caller(event="toy", keys=keys, label=str, check=lambda rec, ch: dict(ch))
    keys.add("enable_elec_fence")
    assert c.keys == {"recharge_battery"} and isinstance(c.keys, frozenset)
    with pytest.raises(ValueError, match="cannot be changed here"):
        run(Robot(), tmp_path, c, {"enable_elec_fence": True})


def test_a_check_that_changes_the_record_cannot_reach_the_put_back(tmp_path):
    def meddle(rec, changes):
        rec["enable_elec_fence"] = not REC["enable_elec_fence"]
        return dict(changes)
    robot = Robot(ignore={"recharge_battery"})                       # a mismatch: the old record goes back
    _, r = run(robot, tmp_path, toy(("recharge_battery", "resume_battery"), check=meddle),
               {"recharge_battery": 30, "resume_battery": 90}, vet=lambda before, ch: before.update(max_vel=99))
    assert not r["ok"] and r["rollback_ok"], r
    assert len(robot.sent) == 2 and all(sent["enable_elec_fence"] == REC["enable_elec_fence"] for _, sent in robot.sent)
    assert robot.rec == REC


def test_a_check_that_drops_a_change_is_refused(tmp_path):
    robot = Robot()
    with pytest.raises(ValueError, match="not for every change"):
        run(robot, tmp_path, toy(("recharge_battery", "resume_battery"), check=lambda rec, ch: {}),
            {"recharge_battery": 30, "resume_battery": 90})
    assert robot.sent == []


def test_each_outcome_is_an_event_named_after_the_caller(tmp_path):
    store, r = run(Robot(refuse=True), tmp_path, toy(), {"recharge_battery": 30})
    assert not r["ok"] and "refused" in r["error"]
    assert any(e["kind"] == "toy_failed" and "nothing changed" in e["detail"] for e in store.events(5))

    robot, reads = Robot(), []

    async def read():
        reads.append(1)
        if len(reads) > 1:
            raise TimeoutError("no reply")
        return await robot.read()
    store = Store(str(tmp_path / "b"))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    r = asyncio.run(globalrecord.write(w, toy(), {"recharge_battery": 30}, read))
    assert r["unverified"] and any(e["kind"] == "toy_unverified" for e in store.events(5))

    store, r = run(Robot(drop={"max_vel"}), tmp_path / "c", toy(), {"recharge_battery": 30})
    assert r["rollback_ok"] is False
    assert any(e["kind"] == "toy_failed" and "NOT restored" in e["detail"] for e in store.events(5))


def test_a_good_save_keeps_its_read_back_as_a_version_too(tmp_path):
    robot = Robot()
    store, r = run(robot, tmp_path, toy(), {"recharge_battery": REC["recharge_battery"] + 5})
    assert r["ok"], r
    kept = [store.version(v["id"])["json"]["settings"] for v in store.versions(globalrecord.VERSION)]
    assert kept[0] == r["after"] and kept[1] == r["before"]          # newest first: the read-back, then the read


# -- the control log keeps the caller's keys and its untested mark (ADR 0025) ----------------------------------------
def _log_args(store) -> list[dict]:
    import json
    return [json.loads(r["args"]) for r in store.control_log(10) if r["cmd"] == globalrecord.SAVE]


def test_the_control_log_keeps_the_callers_keys_and_never_the_rest_of_the_record(tmp_path):
    store, r = run(Robot(), tmp_path, toy(("recharge_battery", "resume_battery")), {"recharge_battery": 30})
    assert r["ok"]
    (args,) = _log_args(store)
    assert args == {"id": REC["id"], "caller": "toy", "recharge_battery": 30, "resume_battery": REC["resume_battery"]}


def test_an_untested_caller_is_marked_in_its_events_and_every_control_log_entry(tmp_path):
    marked = globalrecord.Caller(event="toy", keys=frozenset({"recharge_battery", "resume_battery"}), label=str,
                                 check=lambda rec, ch: dict(ch), untested=True)
    store, r = run(Robot(ignore={"recharge_battery"}), tmp_path, marked, {"recharge_battery": 30, "resume_battery": 90})
    assert not r["ok"] and r["rollback_ok"]
    logged = _log_args(store)
    assert len(logged) == 2 and all(a["untested"] == "untested on a robot" for a in logged)   # the save and put-back
    assert any(e["kind"] == "toy_failed" and "untested on a robot" in e["detail"] for e in store.events(5))
    store, _ = run(Robot(), tmp_path / "b", toy(), {"recharge_battery": 30})
    assert "untested" not in _log_args(store)[0]
    assert not any("untested" in e["detail"] for e in store.events(5))


def test_the_snow_and_geo_fence_callers_say_whether_they_are_untested():
    from app import control, geofence, heads, snowprefs
    assert snowprefs.caller().untested is False and heads.untested(heads.SNOW_BLOWER) is False
    assert geofence.CALLER.untested is ("enable_elec_fence" in control.UNPROVED)


# -- the identity replay (ADR 0025) -----------------------------------------------------------------------------------
def replay(robot, tmp_path, read=None, **kw):
    store = Store(str(tmp_path))
    w = mw.MapWriter(store, robot.publish, robot.expect, _none, lambda pid: None, lambda: "")
    return store, asyncio.run(globalrecord.replay(w, read or robot.read, **kw))


def test_the_replay_sends_the_record_back_exactly_as_read_and_reports_a_match(tmp_path):
    robot = Robot()
    store, r = replay(robot, tmp_path)
    assert r["ok"] and r["matched"] is True, r
    (cmd, sent), = robot.sent
    assert cmd == globalrecord.SAVE and sent == globalrecord.as_read(REC) and list(sent) == list(globalrecord.MODEL_KEYS)
    assert robot.rec == REC
    assert store.versions(globalrecord.VERSION)                          # the read was kept before the send
    (args,) = _log_args(store)
    assert args["caller"] == "global_replay" and args["untested"] == "untested on a robot"
    assert args["keys"] == len(globalrecord.MODEL_KEYS) and "recharge_battery" not in args
    assert any(e["kind"] == "global_replay_written" and "identity replay" in e["detail"] for e in store.events(5))


def test_a_replay_whose_read_back_differs_is_reported_and_put_back_as_read(tmp_path):
    robot = Robot(drop={"recharge_battery"})                              # a robot that resets a key on the save
    store, r = replay(robot, tmp_path)
    assert not r["ok"] and r["matched"] is False and "recharge_battery" in r["error"], r
    assert r["rollback_ok"] and robot.rec == REC
    assert [p for _, p in robot.sent] == [globalrecord.as_read(REC)] * 2
    assert any(e["kind"] == "global_replay_failed" for e in store.events(5))


def test_a_replay_that_is_not_read_back_is_unverified_not_a_match(tmp_path):
    robot, reads = Robot(), []

    async def read():
        reads.append(1)
        if len(reads) > 1:
            raise TimeoutError("no reply")
        return await robot.read()
    _, r = replay(robot, tmp_path, read=read)
    assert r["unverified"] and r["matched"] is None and len(robot.sent) == 1


def test_a_replay_the_robot_refused_is_not_a_proof_even_when_the_read_back_matches(tmp_path):
    """The record sent is the record held, so a refusal leaves a read-back that matches: the reply decides."""
    store, r = replay(Robot(refuse=True), tmp_path)
    assert not r["ok"] and r["matched"] is True and r["confirmed"] is False and "busy" in r["error"], r


@pytest.mark.parametrize("rec", [{k: v for k, v in REC.items() if k != "en_trimmer"}, {**REC, "brand_new": 1}])
def test_a_replay_of_a_read_that_cannot_go_back_whole_sends_nothing(tmp_path, rec):
    robot = Robot(rec)
    with pytest.raises(ValueError):
        replay(robot, tmp_path)
    assert robot.sent == []


def test_the_replay_asks_the_gate_again_under_the_lock(tmp_path):
    robot = Robot()
    with pytest.raises(mw.WriteRefused, match="charger"):
        replay(robot, tmp_path, check=lambda: "the robot must be on its charger")
    assert robot.sent == []
