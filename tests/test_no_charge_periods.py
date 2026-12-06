"""The robot's no-charging periods (#246; read_no_charge_period, docs/dev/protocol.md): read and parsed tolerantly,
judged at their own UTC offset (cross-midnight too), the end of the one the robot is in, and "won't charge in time"
for a schedule window. Synthetic replies only."""
import asyncio
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import scheduler
from app.commands import READ_ONLY_COMMANDS
from app.ops import Ops
from app.store import Store
from tests.test_poses import _recorder

ROOT = Path(__file__).resolve().parent.parent
DAY = datetime(2030, 1, 1, tzinfo=timezone.utc).timestamp()      # a made-up day, midnight UTC


def at(hh: int, mm: int = 0, day: int = 0) -> float:
    return DAY + day * 86400 + hh * 3600 + mm * 60


def period(start="22:00:00", end="06:00:00", enable=True, tz="+0:00", pid=1) -> dict:
    return {"id": pid, "start_time": start, "end_time": end, "enable": enable, "timezone": tz}


def parsed(*items) -> list[dict]:
    return scheduler.no_charge_periods({"state": 0, "data": list(items)})


def test_it_is_a_read_request():
    assert "read_no_charge_period" in READ_ONLY_COMMANDS


def test_none_is_an_empty_list_and_a_failed_reply_is_no_answer():
    assert scheduler.no_charge_periods({"state": 0, "data": []}) == []
    assert scheduler.no_charge_periods({"state": 0, "data": {"data": []}}) == []
    assert scheduler.no_charge_periods({"state": -1, "msg": "failed"}) is None
    assert scheduler.no_charge_periods({"state": 0, "data": "nope"}) is None
    assert scheduler.no_charge_periods(None) is None


def test_a_period_is_parsed_to_minutes_and_its_offset():
    [p] = parsed(period("22:00:00", "06:00:00", tz="-5:00"))
    assert (p["start"], p["end"], p["enabled"], p["next_day"], p["utc_offset_min"], p["judged"]) == \
        ("22:00", "06:00", True, True, -300, True)
    assert parsed(period(tz="+5:30"))[0]["utc_offset_min"] == 330


def test_odd_fields_are_listed_but_never_judged():
    items = parsed({"id": 1, "start_time": "22:00:00", "end_time": "06:00:00"},       # no timezone, no enable
                   period(start="25:00:00"), period(end=None), period(start="08:00:00", end="08:00:00"),
                   period(tz="somewhere"), "not a period", period(enable=0))
    assert len(items) == 6                                                             # the string is dropped
    assert [p["judged"] for p in items] == [False, False, False, False, False, True]
    assert items[0]["enabled"] is True                                                 # the app's default
    assert items[5]["enabled"] is False
    assert scheduler.no_charge_until(items, at(23)) is None


def test_an_enable_of_another_type_is_not_known_and_never_judged():
    items = parsed(period(enable="true"), period(enable="1"), period(enable=1.0), period(enable=None),
                   period(enable=1))
    assert [p["enabled"] for p in items] == [None, None, None, True, True]          # null is the app's default
    assert [p["judged"] for p in items] == [False, False, False, True, True]
    assert scheduler.no_charge_until(items[:3], at(23)) is None


def test_a_cross_midnight_period_ends_the_next_morning():
    ps = parsed(period("22:00:00", "06:00:00"))
    assert scheduler.no_charge_until(ps, at(23)) == at(6, day=1)
    assert scheduler.no_charge_until(ps, at(5, 30)) == at(6)
    assert scheduler.no_charge_until(ps, at(6)) is None                                # the end is not inside
    assert scheduler.no_charge_until(ps, at(12)) is None


def test_a_disabled_period_is_not_a_no_charging_time():
    assert scheduler.no_charge_until(parsed(period(enable=False)), at(23)) is None


def test_the_period_is_judged_at_its_own_offset():
    ps = parsed(period("22:00:00", "06:00:00", tz="-5:00"))     # 22:00 at UTC-5 is 03:00 UTC
    assert scheduler.no_charge_until(ps, at(2)) is None
    assert scheduler.no_charge_until(ps, at(3, 30)) == at(11)
    ps = parsed(period("10:00:00", "12:00:00", tz="+5:30"))     # 04:30 to 06:30 UTC
    assert scheduler.no_charge_until(ps, at(5)) == at(6, 30)


def test_periods_that_touch_are_joined():
    ps = parsed(period("22:00:00", "02:00:00"), period("02:00:00", "06:00:00", pid=2))
    assert scheduler.no_charge_until(ps, at(23)) == at(6, day=1)
    whole_day = parsed(period("00:00:00", "12:00:00"), period("12:00:00", "00:00:00", pid=2))
    assert scheduler.no_charge_until(whole_day, at(1)) > at(1)                         # ends, capped


def test_the_recorder_reads_them_and_keeps_them_when_no_answer_comes(tmp_path):
    r = _recorder(tmp_path)
    replies = [{"state": 0, "data": [period()]}, asyncio.TimeoutError(), {"state": -1}]

    async def fake_request(cmd, *a, **k):
        assert cmd == "read_no_charge_period"
        got = replies.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    r.request = fake_request
    first = asyncio.run(r.read_no_charge_periods())
    assert [p["start"] for p in first] == ["22:00"]
    assert asyncio.run(r.read_no_charge_periods()) == first                           # no reply
    assert asyncio.run(r.read_no_charge_periods()) == first                           # a failed reply


def test_entering_a_no_charging_period_reads_them_once(tmp_path):
    r = _recorder(tmp_path)
    asked = []

    async def fake_request(cmd, *a, **k):
        asked.append(cmd)
        return {"state": 0, "data": [period()]}
    r.request = fake_request

    async def go():
        r.loop = asyncio.get_running_loop()
        tasks = []
        for code in (2, 4, 4, 4, 2, 4):
            r.t = {"charging": code}
            tasks.append(r._read_on_no_charge())
            await asyncio.sleep(0)
        await asyncio.gather(*[t for t in tasks if t])
    asyncio.run(go())
    assert asked == ["read_no_charge_period"] * 2                                     # each time it enters 4
    assert r.no_charge_periods[0]["start"] == "22:00"


def test_the_status_says_when_the_period_it_is_in_ends(tmp_path, monkeypatch):
    r = _recorder(tmp_path)
    r.no_charge_periods = parsed(period("22:00:00", "06:00:00"))
    r._ingest({"StateMSG": {"charging_status": 4}, "BatteryMSG": {"capacity": 40}}, at(23), full=True)
    monkeypatch.setattr("app.recorder.time.time", lambda: at(23))
    robot = r.status()["robot"]
    assert robot["no_charge_until"] == at(6, day=1)
    assert robot["no_charge_periods"][0]["next_day"] is True
    monkeypatch.setattr("app.recorder.time.time", lambda: at(12))
    assert r.status()["robot"]["no_charge_until"] is None


def _ops(tmp_path, t, periods):
    o = Ops.__new__(Ops)
    o.store = Store(str(tmp_path))
    o.rec = SimpleNamespace(t=t, no_charge_periods=periods)
    return o


def test_a_window_inside_the_period_wont_be_charged_in_time(tmp_path):
    o = _ops(tmp_path, {"charging": 4, "battery": 20}, parsed(period("22:00:00", "06:00:00")))
    r = o.wont_charge(at(4, day=1), at(5, day=1), now=at(23))  # the whole window is inside the period
    assert r["code"] == "wont_charge" and r["until"] == at(6, day=1) and r["detail"] == "20% (minimum 30%)"
    assert r["title"] == "It won't charge in time" and r["severity"] == "warn"
    assert o.wont_charge(at(5, day=1), at(6, day=1), now=at(23))["code"] == "wont_charge"   # ends as it ends
    assert o.wont_charge(at(23), at(23, 30), now=at(23))["code"] == "wont_charge"            # a window open now
    assert o.wont_charge(at(7, day=1), at(9, day=1), now=at(23)) is None    # it can charge from 06:00
    assert o.wont_charge(None, None, now=at(23)) is None                     # no upcoming window


def test_a_period_that_ends_inside_the_window_may_start_it_late(tmp_path):
    o = _ops(tmp_path, {"charging": 4, "battery": 20}, parsed(period("22:00:00", "06:00:00")))
    r = o.wont_charge(at(5, day=1), at(9, day=1), now=at(23))  # it keeps trying each minute until 09:00
    assert r["code"] == "charge_late" and r["until"] == at(6, day=1) and r["detail"] == "20% (minimum 30%)"
    assert r["title"] == "It may start late" and r["severity"] == "info"


def test_charging_started_from_the_app_inside_a_period_is_not_said(tmp_path):
    ps = parsed(period("22:00:00", "06:00:00"))
    assert _ops(tmp_path, {"charging": 2, "battery": 20}, ps).wont_charge(at(4, day=1), at(5, day=1),
                                                                         now=at(23)) is None
    for odd in (4.5, "4", True, None):
        assert _ops(tmp_path, {"charging": odd, "battery": 20}, ps).wont_charge(at(4, day=1), at(5, day=1),
                                                                               now=at(23)) is None
    assert _ops(tmp_path, {"charging": 4.0, "battery": 20}, ps).wont_charge(at(4, day=1), at(5, day=1),
                                                                           now=at(23))["code"] == "wont_charge"


def test_enough_charge_off_the_dock_or_outside_a_period_is_not_said(tmp_path):
    ps = parsed(period("22:00:00", "06:00:00"))
    window = (at(4, day=1), at(5, day=1))
    assert _ops(tmp_path, {"charging": 4, "battery": 30}, ps).wont_charge(*window, now=at(23)) is None
    assert _ops(tmp_path, {"charging": 0, "battery": 20}, ps).wont_charge(*window, now=at(23)) is None
    assert _ops(tmp_path, {"charging": 4, "battery": None}, ps).wont_charge(*window, now=at(23)) is None
    assert _ops(tmp_path, {"charging": 4, "battery": 20}, ps).wont_charge(*window, now=at(12)) is None
    assert _ops(tmp_path, {"charging": 4, "battery": 20}, None).wont_charge(*window, now=at(23)) is None
    off = parsed(period(enable=False))
    assert _ops(tmp_path, {"charging": 4, "battery": 20}, off).wont_charge(*window, now=at(23)) is None


def test_the_schedule_gives_each_window_the_end_of_its_next_occurrence(tmp_path):
    s = scheduler.Scheduler(Store(str(tmp_path)))
    s.save_windows([scheduler.new_window(days=[0, 1, 2, 3, 4, 5, 6], start="09:00", end="14:00")])
    [u] = s.upcoming(datetime(2030, 1, 1, 10, 30))
    assert u["next"] == datetime(2030, 1, 1, 10, 30).timestamp()
    assert u["next_end"] == datetime(2030, 1, 1, 14, 0).timestamp()
    [u] = s.upcoming(datetime(2030, 1, 1, 15, 0))                           # today's has ended: tomorrow's
    assert u["next_end"] == datetime(2030, 1, 2, 14, 0).timestamp()


@pytest.mark.node
def test_live_says_when_the_period_ends():
    out = json.loads(subprocess.run([shutil.which("node"), str(ROOT / "tests" / "charging_text_flow.cjs")],
                                    capture_output=True, encoding="utf-8", timeout=60, check=True).stdout)
    assert out == {"withEnd": "No-charging period until t1000", "noEnd": "No-charging period",
                   "hot": "Charging delayed",
                   "sameOffset": "23:00–06:00 next day · on",                  # at this browser's offset
                   "otherOffset": "23:00–06:00 next day · UTC-5:00 · on",
                   "halfHour": "23:00–06:00 · UTC+5:30 · on",
                   "noOffset": "23:00–06:00 next day · UTC? · on",
                   "offUnknown": ["23:00–06:00 next day · off", "23:00–06:00 next day · ?"]}
