"""The robot's own settings as it reports them (ADR 0024; docs/dev/protocol.md → Device settings): Sentry Mode, the
child lock, person detection and sound, read from StateMSG (Sentry also from the top of DeviceMSG), each from the
last message that carried it, typed as the Yarbo app reads it; anything else is unknown, never off. All synthetic."""
import math
import time

import pytest

from app import telemetry
from tests.test_phase2 import _ops


def state(**fields) -> dict:
    return {"StateMSG": fields}


@pytest.mark.parametrize("name, key, good, bad", [
    ("sentry", "sentry_mode_status", [True, False], [1, 0, "true", None, 1.0, []]),
    ("child_lock", "child_lock_status", [True, False], [1, "false", None]),
    ("person_detect", "person_detect_status", [1, 0, 2], [True, "1", 1.5, math.nan, None]),
    ("enable_sound", "enable_sound", [True, False], [1, "on", None]),
    ("volume", "volume", [0.0, 0.6, 1.0, 1], [True, -0.1, 1.5, 60, math.nan, "0.6", None]),
    ("voice_locale", "voice_locale", ["en", "en_amanda", "japanese", "auto"], ["", "  ", 3, None]),
])
def test_each_setting_is_typed_as_the_app_reads_it_and_anything_else_is_no_value(name, key, good, bad):
    for v in good:
        got = telemetry.device_settings(state(**{key: v}))[name]
        assert got == v and got is not None
    for v in bad:
        assert telemetry.device_settings(state(**{key: v})) == {name: None}


def test_a_message_without_a_setting_says_nothing_about_it():
    assert telemetry.device_settings({"BatteryMSG": {"capacity": 80}}) == {}
    assert telemetry.device_settings(state(working_state=1)) == {}


def test_sentry_also_comes_at_the_top_of_the_device_message_and_state_msg_wins():
    assert telemetry.device_settings({"sentry_mode_status": True}) == {"sentry": True}
    assert telemetry.device_settings({"sentry_mode_status": True, **state(sentry_mode_status=False)}) == \
        {"sentry": False}


def test_the_recorder_keeps_each_from_the_last_message_that_carried_it(tmp_path, monkeypatch):
    r = _ops(tmp_path, monkeypatch).rec
    now = time.time()
    assert r.device_setting("sentry") == (None, None)
    r._ingest(state(sentry_mode_status=True, enable_sound=True, volume=0.4), now - 10, full=True)
    value, age = r.device_setting("sentry", now)
    assert value is True and age == pytest.approx(10)
    r._ingest(state(working_state=1), now - 5, full=False)              # without it: nothing changes
    assert r.device_setting("sentry", now) == (True, pytest.approx(10))
    r._ingest(state(sentry_mode_status="off"), now - 2, full=False)     # not a bool: no value, never off
    assert r.device_setting("sentry", now) == (None, pytest.approx(2))
    assert r.device_setting("volume", now) == (0.4, pytest.approx(10))


def test_a_new_robot_forgets_the_last_ones_settings(tmp_path, monkeypatch):
    r = _ops(tmp_path, monkeypatch).rec
    r._ingest(state(sentry_mode_status=False), time.time(), full=True)
    r._forget_robot_state()                # a different serial: the live state is the next robot's
    assert r.device_setting("sentry") == (None, None)


def test_the_demo_robot_reports_them():
    from app.demo_robot import DemoRobot
    now = time.time()
    got = telemetry.device_settings(DemoRobot(now).snapshot(now, full=False))
    assert got["sentry"] is False and got["child_lock"] is False and got["person_detect"] == 1
    assert got["enable_sound"] is True and got["volume"] == 0.6 and got["voice_locale"] == "en_amanda"


# -- Robot → Settings → Security reads them (the panel sends none of these) ------------------------------------------
def _security(tmp_path, monkeypatch, sn, reply):
    import asyncio
    from types import SimpleNamespace

    from app import main
    o = _ops(tmp_path, monkeypatch)
    o.rec.can_read = lambda: True
    o.rec.sn = sn

    async def request(cmd, timeout=15, payload=None, replies=()):
        assert cmd == "get_device_msg"                                 # a read, and nothing else
        o.rec._ingest(reply, time.time(), full=True)
        return {"state": 0}

    o.rec.request = request
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=o.rec, ops=o)), state=SimpleNamespace())
    return asyncio.run(main.robot_security(req))


def test_security_shows_what_the_robot_reports_and_unknown_as_unknown(tmp_path, monkeypatch):
    got = _security(tmp_path, monkeypatch, "YB0000DEMO0001",
                    state(sentry_mode_status=True, child_lock_status=False, person_detect_status=1))
    assert got["sentry"] is True and got["child_lock"] is False and got["person_detect"] == 1
    assert got["mini"] is None                                        # the demo serial names no body
    assert got["find_blocked"].startswith("map writing is switched off")
    got = _security(tmp_path / "b", monkeypatch, "YB001701X0000001", state(working_state=1))
    assert got["sentry"] is None and got["child_lock"] is None and got["person_detect"] is None
    assert got["mini"] is True and "YB00" not in str(got)              # whether it is a Mini, never the serial


def test_a_robot_that_does_not_answer_gets_what_it_last_reported(tmp_path, monkeypatch):
    """Asleep, say: the read times out, and Security and Sound show what the robot last reported, with its age, rather
    than an error. Past the Robot online limit those values are unknown on their own."""
    import asyncio
    from types import SimpleNamespace

    from app import control, main
    o = _ops(tmp_path, monkeypatch)
    o.rec.can_read = lambda: True
    o.rec.sn = "YB0000DEMO0001"

    async def request(cmd, timeout=15, payload=None, replies=()):
        raise asyncio.TimeoutError()

    o.rec.request = request
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(rec=o.rec, ops=o)), state=SimpleNamespace())
    got = asyncio.run(main.robot_security(req))
    assert got["answered"] is False and got["age_s"] is None and got["sentry"] is None     # nothing heard yet
    o.rec._ingest(state(sentry_mode_status=False, child_lock_status=True, person_detect_status=1, enable_sound=True,
                        volume=0.5, voice_locale="en"), time.time() - 30, full=True)
    got = asyncio.run(main.robot_security(req))
    assert got["answered"] is False and 29 <= got["age_s"] <= 40
    assert got["sentry"] is False and got["child_lock"] is True and got["person_detect"] == 1
    sound = asyncio.run(main.robot_sound(req))
    assert sound["answered"] is False and 29 <= sound["age_s"] <= 40
    assert [f["value"] for f in sound["fields"]] == [True, 50, "en"]
    o.rec.device = {k: (v, time.time() - control.ONLINE_S - 5) for k, (v, _) in o.rec.device.items()}
    got = asyncio.run(main.robot_security(req))
    assert got["answered"] is False and got["sentry"] is None and got["child_lock"] is None    # aged into unknown
