"""The robot's sound (ADR 0024; docs/dev/protocol.md → Device settings): set_sound_param as the Yarbo app sends it,
{enable, vol, mode: 0} together or {voice_locale} alone, through the controller (a person only, the map-writing
switch, anywhere the robot is), read back from the robot's state and put back on a mismatch. All synthetic: a fake
robot stands in for the real one."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from app import control, devicesettings, main
from tests.test_phase2 import good_ctx, make_controller, run


class Robot:
    """The robot's sound and its state reports. keep: what it does with a pair: "keep" it, "ignore" it, or keep this
    volume instead (once; it keeps the next). quiet_after: it reports nothing more once it has had this many.
    late_poll: the answer to a read sent before the save lands while the save goes out, carrying the old values.
    refuse: it applies nothing it is sent (the test's reply says it refused)."""
    def __init__(self, enable=True, volume=0.4, voice="en_amanda", keep="keep"):
        self.values = {"enable_sound": enable, "volume": volume, "voice_locale": voice}
        self.keep, self.quiet, self.quiet_after, self.voice_refused = keep, False, None, False
        self.late_poll, self.refuse = False, False
        self.device: dict = {}
        self.sent: list = []
        self.report()

    # the recorder's side: a new (value, when) for each key the message carries, as the recorder stores it
    def report(self, values=None, late=0.0):
        now = time.time() + late
        for k, v in (self.values if values is None else values).items():
            self.device[k] = (v, now)

    def device_setting(self, name, now=None):
        value, at = self.device.get(name, (None, None))
        return (None, None) if at is None else (value, (now or time.time()) - at)

    async def read(self):
        if not self.quiet:
            self.report()

    # the cloud's side
    def publish(self, cmd, payload):
        self.sent.append((cmd, payload))
        if self.late_poll:
            self.report(dict(self.values), late=0.05)   # the old values, landing after the send went
            self.late_poll = False
        if self.refuse:
            pass
        elif "voice_locale" in payload:
            if not self.voice_refused:
                self.values["voice_locale"] = payload["voice_locale"]
        elif self.keep == "keep":
            self.values.update(enable_sound=payload["enable"], volume=payload["vol"])
        elif isinstance(self.keep, float):
            self.values.update(enable_sound=payload["enable"], volume=self.keep)
            self.keep = "keep"
        if self.quiet_after is not None and len(self.sent) >= self.quiet_after:
            self.quiet = True


def setup(tmp_path, robot=None, ctx=None, gate=None):
    robot = robot or Robot()
    store, cloud, c = make_controller(tmp_path, ctx=ctx,
                                      reply={"topic": "set_sound_param", "state": 0, "msg": "Sound settings updated"})
    cloud.publish = robot.publish
    c.device_gate = lambda: gate
    return robot, store, c


def in_save(coro):
    """Run a direct controller send as the sound save sends it (control.IN_DEVICE_SAVE)."""
    token = control.IN_DEVICE_SAVE.set(True)
    try:
        return run(coro)
    finally:
        control.IN_DEVICE_SAVE.reset(token)


def save(robot, c, changes, expect=None):
    return run(devicesettings.save(robot, c, asyncio.Lock(), changes, expect, robot.read, readback_s=0.05,
                                   read_every_s=0.01))


# -- what goes out ----------------------------------------------------------------------------------------------------
def test_a_volume_goes_with_sound_on_as_the_robot_has_it_and_is_read_back(tmp_path):
    robot, store, c = setup(tmp_path)
    r = save(robot, c, {"volume": 60}, {"volume": 40})
    assert r["ok"] and robot.sent == [("set_sound_param", {"enable": True, "vol": 0.6, "mode": 0})]
    assert {f["key"]: f["value"] for f in r["fields"]} == {"enable_sound": True, "volume": 60,
                                                           "voice_locale": "en_amanda"}
    assert store.control_log()[0]["cmd"] == "set_sound_param" and store.control_log()[0]["actor"] == "user"
    assert store.events(1)[0]["kind"] == "sound_written"


def test_sound_off_goes_with_the_volume_as_the_robot_has_it(tmp_path):
    robot, store, c = setup(tmp_path, Robot(volume=0.35))
    assert save(robot, c, {"enable_sound": False})["ok"]
    assert robot.sent == [("set_sound_param", {"enable": False, "vol": 0.35, "mode": 0})]


def test_the_voice_goes_alone_and_after_the_pair(tmp_path):
    robot, store, c = setup(tmp_path)
    assert save(robot, c, {"voice_locale": "japanese"})["ok"]
    assert robot.sent == [("set_sound_param", {"voice_locale": "japanese"})]
    robot.sent.clear()
    assert save(robot, c, {"voice_locale": "en", "volume": 100, "enable_sound": False})["ok"]
    assert robot.sent == [("set_sound_param", {"enable": False, "vol": 1.0, "mode": 0}),
                          ("set_sound_param", {"voice_locale": "en"})]


def test_nothing_changed_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path)
    r = save(robot, c, {"volume": 40, "voice_locale": "en_amanda"})
    assert r["ok"] and r["unchanged"] and robot.sent == []


def test_the_robot_changed_since_the_page_read_it_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path)
    with pytest.raises(devicesettings.Refused, match="changed since the page read them"):
        save(robot, c, {"volume": 60}, {"volume": 50})
    assert robot.sent == []


@pytest.mark.parametrize("changes", [{"volume": 101}, {"volume": -1}, {"volume": 50.5}, {"volume": True},
                                     {"volume": "60"}, {"enable_sound": 1}, {"voice_locale": "auto"},
                                     {"voice_locale": "English"}, {"voice_locale": []}, {"voice_locale": {}},
                                     {"voice_locale": None}, {"mode": 1}, {}, None, {"vol": 0.5}])
def test_anything_the_app_would_not_send_is_refused_before_anything_goes(tmp_path, changes):
    robot, store, c = setup(tmp_path)
    with pytest.raises(ValueError):
        save(robot, c, changes)
    assert robot.sent == []


def test_the_pair_waits_for_the_robot_to_report_both(tmp_path):
    robot = Robot()
    del robot.device["volume"]                          # never reported
    robot, store, c = setup(tmp_path, robot)
    rows = {f["key"]: f for f in devicesettings.fields(devicesettings.current(robot))}
    assert rows["volume"]["why"] == "the robot has not reported it"
    assert "saved together" in rows["enable_sound"]["why"] and rows["voice_locale"]["why"] is None
    robot.quiet = True                                  # and it reports nothing new
    with pytest.raises(devicesettings.Refused):
        save(robot, c, {"enable_sound": False})
    assert robot.sent == []


def test_an_old_report_is_not_a_value(tmp_path):
    robot = Robot()
    robot.device["volume"] = (0.4, time.time() - control.ONLINE_S - 1)
    assert devicesettings.current(robot)["volume"] is None


def test_a_voice_the_panel_does_not_know_is_shown_and_left_alone():
    rows = {f["key"]: f for f in devicesettings.fields({"enable_sound": True, "volume": 50, "voice_locale": "auto"})}
    assert "doesn't know (auto)" in rows["voice_locale"]["why"] and ["auto", "auto"] in rows["voice_locale"]["options"]


# -- read back, put back ----------------------------------------------------------------------------------------------
def test_a_volume_the_robot_did_not_keep_is_put_back(tmp_path):
    robot, store, c = setup(tmp_path, Robot(keep=0.5))
    r = save(robot, c, {"volume": 60})
    assert not r["ok"] and r["rollback_ok"] is True and "kept volume 50 instead of 60" in r["error"]
    assert robot.sent == [("set_sound_param", {"enable": True, "vol": 0.6, "mode": 0}),
                          ("set_sound_param", {"enable": True, "vol": 0.4, "mode": 0})]
    assert robot.values["volume"] == 0.4 and store.events(1)[0]["kind"] == "sound_failed"


def test_a_put_back_the_robot_does_not_report_says_so(tmp_path):
    robot = Robot(keep=0.5)
    robot.quiet_after = 2                               # silent after the put-back
    robot, store, c = setup(tmp_path, robot)
    r = save(robot, c, {"volume": 60})
    assert not r["ok"] and r["rollback_ok"] is False and r["fields"] is None


def test_a_robot_that_reports_nothing_after_the_save_is_not_checked(tmp_path):
    robot = Robot()
    robot.quiet_after = 1
    robot, store, c = setup(tmp_path, robot)
    r = save(robot, c, {"volume": 60})
    assert not r["ok"] and r["unverified"] and len(robot.sent) == 1
    assert store.events(1)[0]["kind"] == "sound_unverified"


def test_a_robot_that_refuses_changes_nothing_and_nothing_more_is_sent(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.refuse = True                                 # a refused message changes nothing on the robot
    c._expect = lambda cmd: _done({"topic": cmd, "state": 1, "msg": "busy"})
    r = save(robot, c, {"volume": 60, "voice_locale": "en"})
    assert not r["ok"] and "refused" in r["error"] and len(robot.sent) == 1
    assert robot.values == {"enable_sound": True, "volume": 0.4, "voice_locale": "en_amanda"}


def test_a_voice_refused_after_the_pair_puts_the_pair_back(tmp_path):
    robot, store, c = setup(tmp_path)
    robot.voice_refused = True
    replies = iter([{"state": 0}, {"state": 1, "msg": "no such voice"}, {"state": 0}])
    c._expect = lambda cmd: _done({"topic": cmd, **next(replies)})
    r = save(robot, c, {"volume": 60, "voice_locale": "en"})
    assert not r["ok"] and r["rollback_ok"] is True and "no such voice" in r["error"]
    assert robot.sent[-1] == ("set_sound_param", {"enable": True, "vol": 0.4, "mode": 0})


def test_pair_taken_voice_refused_robot_quiet_is_not_called_put_back(tmp_path):
    robot = Robot()
    robot.voice_refused, robot.quiet_after = True, 1   # says nothing more once the pair has gone
    robot, store, c = setup(tmp_path, robot)
    replies = iter([{"state": 0}, {"state": 1, "msg": "no such voice"}])
    c._expect = lambda cmd: _done({"topic": cmd, **next(replies)})
    r = save(robot, c, {"volume": 60, "voice_locale": "en"})
    assert not r["ok"] and r["unverified"] and r["rollback_ok"] is False and r["fields"] is None
    assert "no such voice" in r["error"] and "is not known" in r["error"] and "put back" not in r["error"]
    assert len(robot.sent) == 2                         # nothing sent as a put-back: nothing was reported to undo
    event = store.events(1)[0]
    assert event["kind"] == "sound_unverified" and "were put back" not in event["detail"]


class Unreadable(Robot):
    """After the save it still reports, but the recorder can't read `keys` (stored as None)."""
    def __init__(self, keys, **kw):
        super().__init__(**kw)
        self.unreadable = keys

    async def read(self):
        if self.sent:
            self.report({k: None if k in self.unreadable else v for k, v in self.values.items()})
        else:
            self.report()


@pytest.mark.parametrize("changes, key, label", [({"volume": 60}, "volume", "volume"),
                                                 ({"enable_sound": False}, "enable_sound", "sound"),
                                                 ({"voice_locale": "en"}, "voice_locale", "voice")])
def test_a_read_back_the_recorder_could_not_read_is_unreported_not_put_back(tmp_path, changes, key, label):
    robot, store, c = setup(tmp_path, Unreadable({key}))
    r = save(robot, c, changes)
    assert not r["ok"] and r["unverified"] and r["rollback_ok"] is False and r["fields"] is None
    assert r["error"] == f"the robot did not report {label} after the save, so what it has is not known"
    assert len(robot.sent) == 1                         # no put-back: a None says nothing about what it has
    event = store.events(1)[0]
    assert event["kind"] == "sound_unverified" and event["detail"] == r["error"]


def test_a_real_mismatch_beside_an_unreadable_value_is_still_put_back(tmp_path):
    """Volume kept at another value is a mismatch and goes back; the voice it couldn't read stays unreported."""
    robot, store, c = setup(tmp_path, Unreadable({"voice_locale"}, keep=0.5))
    r = save(robot, c, {"volume": 60, "voice_locale": "en"})
    assert not r["ok"] and r["unverified"] and "kept volume 50 instead of 60" in r["error"]
    assert "did not report voice" in r["error"]
    assert robot.sent[-1] == ("set_sound_param", {"enable": True, "vol": 0.4, "mode": 0})


def test_an_old_poll_answered_during_the_save_is_not_the_read_back(tmp_path):
    robot = Robot()
    robot.late_poll, robot.quiet_after = True, 1        # the stale answer lands mid-send, then nothing more
    robot, store, c = setup(tmp_path, robot)
    r = save(robot, c, {"volume": 60})
    assert not r["ok"] and r["unverified"] and len(robot.sent) == 1   # not taken as "kept 40": no put-back sent
    robot2 = Robot()
    robot2.late_poll = True                             # the same, but the robot answers the read-back
    robot2, store2, c2 = setup(tmp_path / "b", robot2)
    assert save(robot2, c2, {"volume": 60})["ok"] and len(robot2.sent) == 1


def _done(reply):
    fut = asyncio.get_running_loop().create_future()
    fut.set_result(reply)
    return fut


# -- who, when, where -------------------------------------------------------------------------------------------------
def test_map_writing_off_sends_nothing(tmp_path):
    robot, store, c = setup(tmp_path, gate="map writing is switched off (Settings → Safety)")
    with pytest.raises(devicesettings.Refused, match="map writing is switched off"):
        save(robot, c, {"volume": 60})
    assert robot.sent == []


def test_it_goes_anywhere_the_robot_is_and_while_sentry_is_on(tmp_path):
    ctx = good_ctx(running=True, on_charger=False, sentry=True, battery=10)
    robot, store, c = setup(tmp_path, ctx=ctx)
    assert save(robot, c, {"volume": 60})["ok"]


@pytest.mark.parametrize("actor", ["scheduler", "guard", "mcp", "token"])
def test_only_a_person_sends_it(tmp_path, actor):
    robot, store, c = setup(tmp_path)
    r = in_save(c.send("set_sound_param", {"enable": True, "vol": 0.5}, actor=actor))
    assert not r["sent"] and "People only" in r["refused"] and robot.sent == []


@pytest.mark.parametrize("args, problem", [
    ({"enable": True, "vol": 0.5}, None), ({"enable": False, "vol": 0}, None), ({"enable": True, "vol": 1}, None),
    ({"voice_locale": "en"}, None), ({"voice_locale": "en_amanda"}, None), ({"voice_locale": "japanese"}, None),
    ({"enable": True, "vol": 0.555}, "hundredths"), ({"enable": True, "vol": 1.01}, "0 to 1"),
    ({"enable": True, "vol": float("nan")}, "0 to 1"), ({"enable": 1, "vol": 0.5}, "true or false"),
    ({"enable": True, "vol": 0.5, "mode": 0}, "as the Yarbo app"), ({"enable": True}, "as the Yarbo app"),
    ({"enable": True, "vol": 0.5, "voice_locale": "en"}, "as the Yarbo app"), ({"voice_locale": "auto"}, "not one"),
    ({}, "as the Yarbo app")])
def test_the_controller_sends_only_the_two_shapes_the_app_sends(tmp_path, args, problem):
    robot, store, c = setup(tmp_path)
    r = in_save(c.send("set_sound_param", args))
    if problem is None:
        mode = {} if "voice_locale" in args else {"mode": 0}
        assert r["sent"] and robot.sent == [("set_sound_param", {**args, **mode})]
    else:
        assert not r["sent"] and problem in r["refused"] and robot.sent == []


def test_a_save_is_not_a_person_taking_over_a_run(tmp_path):
    robot, store, c = setup(tmp_path, ctx=good_ctx(running=True))
    assert save(robot, c, {"volume": 60})["ok"] and c.last_human_cmd_at == 0.0


# -- the routes -------------------------------------------------------------------------------------------------------
def _request(tmp_path, monkeypatch, who=None):
    from tests.test_phase2 import FakeCloud, _ops
    o = _ops(tmp_path, monkeypatch)
    o.link.cloud = FakeCloud()
    o.store.set_setting("map_write_enabled", True)
    o.rec.can_read = lambda: True
    o.rec._ingest({"StateMSG": {"enable_sound": True, "volume": 0.4, "voice_locale": "en"}}, time.time(), full=True)

    async def request(cmd, timeout=15, payload=None, replies=()):
        assert cmd == "get_device_msg"
        return {"state": 0}

    o.rec.request = request
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=o.rec, ops=o)),
                           state=SimpleNamespace(who=who)), o


def test_the_sound_section_reads_the_robot_and_says_why_it_is_read_only(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch)
    got = asyncio.run(main.robot_sound(req))
    assert got["blocked"] is None and [f["value"] for f in got["fields"]] == [True, 40, "en"]
    o.store.set_setting("map_write_enabled", False)
    assert asyncio.run(main.robot_sound(req))["blocked"].startswith("map writing is switched off")


def test_the_save_route_refuses_a_token_and_map_writing_off_before_anything_goes(tmp_path, monkeypatch):
    from app import auth
    assert ("PUT", "/api/robot/sound") not in auth.TOKEN_WRITES
    req, o = _request(tmp_path, monkeypatch, who="token")
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(main.put_robot_sound(req, {"changes": {"volume": 60}}))
    assert e.value.status_code == 403 and o.link.cloud.sent == []
    req.state.who = None
    o.store.set_setting("map_write_enabled", False)
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(main.put_robot_sound(req, {"changes": {"volume": 60}}))
    assert e.value.status_code == 409 and o.link.cloud.sent == []
    o.store.set_setting("map_write_enabled", True)
    with pytest.raises(main.HTTPException) as e:
        asyncio.run(main.put_robot_sound(req, {"changes": {"volume": 150}}))
    assert e.value.status_code == 400 and o.link.cloud.sent == []


def test_control_send_refuses_sound_which_only_the_save_sends(tmp_path, monkeypatch):
    req, o = _request(tmp_path, monkeypatch)
    o.store.set_setting("control_enabled", True)
    got = asyncio.run(main.control_send(req, {"confirm": True, "cmd": "set_sound_param",
                                              "args": {"enable": True, "vol": 0.5}}))
    assert not got["sent"] and got["refused"] == control.saved_elsewhere("set_sound_param") and o.link.cloud.sent == []
    robot, store, c = setup(tmp_path / "b")
    r = run(c.send("set_sound_param", {"voice_locale": "en"}))
    assert not r["sent"] and "Robot → Settings → Sound" in r["refused"] and robot.sent == []
    assert save(robot, c, {"voice_locale": "en"})["ok"]          # the save itself still sends it
