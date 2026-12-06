"""ADR 0016's cold floor outside control.check (test_head_rules.py has the check itself): the setting can only be
warmer, from a person or an assistant; the temperature it reads; and a snow window that runs with the Plower."""
import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

import pytest

from app import conditions, control, mcp_server, scheduler, weather
from app.ops import Ops
from app.store import Store
from .test_auth import client, signed_in  # noqa: F401 (client is a fixture)


@pytest.fixture
def panel(client):
    """test_auth's panel, signed in."""
    signed_in(client)
    return client


def test_the_default_is_the_robots_limit():
    assert control.GATE_DEFAULTS["snow_min_temp_c"] == control.COLD_FLOOR_C == -25


@pytest.mark.parametrize("value", [-25.5, -40, 10.5, "-10", True, None])
def test_a_coldest_start_below_the_limit_or_not_a_number_is_refused(panel, value):
    r = panel.c.put("/api/settings/gates", json={"snow_min_temp_c": value})
    assert r.status_code == 400
    assert control.gates(panel.store)["snow_min_temp_c"] == -25


@pytest.mark.parametrize("value", [-25, -10, -2.5, 0, 10])
def test_a_warmer_coldest_start_is_kept(panel, value):
    r = panel.c.put("/api/settings/gates", json={"snow_min_temp_c": value})
    assert r.status_code == 200 and r.json()["snow_min_temp_c"] == value


def test_an_assistant_may_only_make_the_coldest_start_warmer():
    now = {**control.GATE_DEFAULTS, "snow_min_temp_c": -10}
    assert mcp_server.tighter_gates(now, {"snow_min_temp_c": -5}) == []
    for v in (-15, -25, float("nan"), "0", True):
        assert mcp_server.tighter_gates(now, {"snow_min_temp_c": v}), f"{v!r} would loosen it"


def _ops(conditions):
    return SimpleNamespace(rec=SimpleNamespace(conditions=conditions))


def _temp(t, at):
    return {"inputs": {"temp_c": t, "temp_at": at}, "evaluated": time.time()}


def test_the_temperature_is_lawn_conditions_newest_reading_while_fresh():
    now = time.time()
    assert Ops.air_temp_c(_ops(_temp(-7.5, now - 60))) == -7.5
    assert Ops.air_temp_c(_ops(_temp(-7, now))) == -7.0
    for stale in (_temp(-7.5, now - control.TEMP_MAX_AGE_S - 1),
                  _temp(-7.5, now + 60),                                 # from the future: the clock went back
                  _temp(-7.5, None), _temp(-7.5, True), _temp(None, now), _temp(True, now),
                  _temp(float("nan"), now), {"inputs": {}, "evaluated": now}, {}, None):
        assert Ops.air_temp_c(_ops(stale)) is None, stale


def test_a_home_assistant_sensor_that_stopped_reporting_is_no_reading():
    """A sensor whose battery died keeps its last state in HA; the panel polls it every minute. The reading's age is
    the sensor's own last report, so the cold floor sees no reading, not a fresh one."""
    now = 1_000_000.0
    stamp = datetime.fromtimestamp(now - 2 * 3600, timezone.utc).isoformat()

    async def get(entity):
        return {"state": "-8", "attributes": {"unit_of_measurement": "°C"},
                "last_updated": stamp, "last_reported": stamp}
    row = asyncio.run(weather.HAWeather(get).read(weather.config({"ha": {"temp": "sensor.out"}}), None, now=now))
    assert row["ts"] == now and row["temp_ts"] == now - 2 * 3600
    c = conditions.evaluate(now, [row], None, None, None, None, conditions.ConditionsConfig())
    assert c["inputs"]["temp_c"] == -8 and c["inputs"]["temp_at"] == now - 2 * 3600
    with mock.patch("app.ops.time.time", return_value=now):
        assert Ops.air_temp_c(_ops(c)) is None


def test_a_tempest_reading_is_dated_by_its_own_row(tmp_path):
    store = Store(str(tmp_path))
    store.add_weather({"ts": 500.0, "temp_c": -3.0})
    c = conditions.evaluate(560.0, store.weather_since(0), None, None, None, None, conditions.ConditionsConfig())
    assert c["inputs"]["temp_at"] == 500.0


def _window_tick(tmp_path, head, head_type):
    store = Store(str(tmp_path))
    sched = scheduler.Scheduler(store)
    now = datetime(2026, 1, 5, 10, 0)                       # a Monday, inside the window
    sched.save_windows([scheduler.new_window(head=head, days=[now.weekday()], start="09:00", end="14:00",
                                             plan_id=1)])
    seen = []

    async def evaluate(w):
        seen.append(w["id"])
        return False, [], "held for the test"

    async def nothing(*a):
        return None

    asyncio.run(sched.tick(now, head_type, evaluate, nothing, nothing))
    return seen


def test_a_snow_window_runs_with_the_plower_and_the_snow_blower(tmp_path):
    for head_type in (1, 11):
        assert _window_tick(tmp_path / str(head_type), "snow", head_type), f"head {head_type}"


def test_the_plower_is_not_a_mower_and_stays_out_of_the_snow_blowers_counts(tmp_path):
    assert not _window_tick(tmp_path, "mower", 11)
    assert 11 not in scheduler.HEADS["snow"]                # runs, words and maintenance stay the Snow Blower's
