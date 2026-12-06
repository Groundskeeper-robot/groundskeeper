"""Snow readings from Home Assistant (#154, ADR 0016): a depth sensor at the yard is the one measured reading; a
snowfall amount, rate, on/off sensor or weather entity is always an estimate; unknown stays unknown; the default
depth is for drawing only. No network: HA states are faked."""
import asyncio
from datetime import datetime, timezone

import pytest

from app import weather
from app.store import Store

from .test_weather import ent, states


def run(coro):
    return asyncio.run(coro)


def at(now, age_s=0):
    """HA's last_updated / last_reported for a reading `age_s` old at `now`."""
    stamp = datetime.fromtimestamp(now - age_s, timezone.utc).isoformat()
    return {"last_updated": stamp, "last_reported": stamp}


def st(state, unit=None, now=1000.0, age_s=0):
    return {"state": str(state), "attributes": {"unit_of_measurement": unit} if unit else {}, **at(now, age_s)}


SNOW = {"ha": {"snow_depth": "sensor.yard_snow_depth", "snowfall": "sensor.snow_amount"}}


def test_snow_settings_are_validated():
    c = weather.validate({})
    assert c["ha"]["snow_depth"] is None and c["ha"]["snowfall"] is None and c["snow_default_mm"] == 76.2
    assert weather.validate({**SNOW, "snow_default_mm": 50})["snow_default_mm"] == 50
    for bad in ({"ha": {"snow_depth": "not an entity"}}, {"ha": {"snowfall": 3}},
                {"ha": {"snow_depth": "weather.home"}}, {"ha": {"snow_depth": "binary_sensor.snow"}},
                {"snow_default_mm": -1}, {"snow_default_mm": 1001}, {"snow_default_mm": "3"},
                {"snow_default_mm": True}, {"snow_sensor_height_mm": 50}, {"snow_sensor_height_mm": 6000},
                {"snow_sensor_height_mm": "1200"}, {"snow_sensor_height_mm": True}):
        with pytest.raises(ValueError):
            weather.validate(bad)
    assert weather.validate({"ha": {"snowfall": "weather.home"}})["ha"]["snowfall"] == "weather.home"
    assert weather.validate({"snow_sensor_height_mm": 1200})["snow_sensor_height_mm"] == 1200
    assert weather.validate({})["snow_sensor_height_mm"] is None


@pytest.mark.parametrize("state,unit,mm", [(4, "in", 101.6), (10, "cm", 100.0), (0.1, "m", 100.0),
                                           (100, "mm", 100.0), (0.5, "ft", 152.4), (-3, "mm", 0.0)])
def test_a_depth_is_read_in_its_unit(state, unit, mm):
    assert weather.snow_depth_mm(st(state, unit)) == pytest.approx(mm)


def test_a_depth_in_an_unknown_unit_is_never_taken_for_one():
    for unit in ("%", "km", None):
        with pytest.raises(ValueError):
            weather.snow_depth_mm(st(10, unit))
    assert weather.snow_depth_mm({"entity_id": "weather.home", "state": "snowy"}) is None
    assert weather.snow_depth_mm(st("on")) is None and weather.snow_depth_mm(st("deep", "cm")) is None


def test_a_raw_range_is_never_read_as_a_depth():
    """An ESPHome ultrasonic sensor 1.2 m over bare lawn reports 1.2 m: that is the range, not 1.2 m of snow."""
    with pytest.raises(ValueError, match="not a snow depth"):
        weather.snow_depth_mm(st(1.2, "m"))
    assert weather.snow_depth_mm(st(1.2, "m"), height_mm=1200) == 0.0             # bare ground
    assert weather.snow_depth_mm(st(1.1, "m"), height_mm=1200) == pytest.approx(100.0)
    assert weather.snow_depth_mm(st(1.23, "m"), height_mm=1200) == 0.0            # noise over bare ground
    with pytest.raises(ValueError, match="farther"):
        weather.snow_depth_mm(st(2.0, "m"), height_mm=1200)                      # the wrong height, or not a range
    ha = weather.HAWeather(states(yard_snow_depth=st(1.0, "m", 0)))
    c = weather.config({"ha": {"snow_depth": "sensor.yard_snow_depth"}, "snow_sensor_height_mm": 1200})
    assert run(ha.read(c, None, now=0))["snow_depth_mm"] == pytest.approx(200.0)


def test_snowfall_readings():
    assert weather.snowfall_reading({"entity_id": "weather.home", "state": "snowy"}) == ("on", True)
    assert weather.snowfall_reading({"entity_id": "weather.home", "state": "snowy-rainy"}) == ("on", True)
    assert weather.snowfall_reading({"entity_id": "weather.home", "state": "rainy"}) == ("on", False)
    assert weather.snowfall_reading(st("on")) == ("on", True)
    assert weather.snowfall_reading(st(1, "in/h")) == ("rate", pytest.approx(25.4))
    assert weather.snowfall_reading(st(2.4, "cm/d")) == ("rate", pytest.approx(1.0))
    assert weather.snowfall_reading(st(3, "cm")) == ("total", pytest.approx(30.0))
    with pytest.raises(ValueError):
        weather.snowfall_reading(st(40, "%"))                       # a chance of snow is never an amount


def test_the_ha_row_carries_depth_and_an_estimate():
    vals = {"yard_snow_depth": st(4, "in", 0), "snow_amount": st(1.0, "in", 0)}
    ha = weather.HAWeather(states(vals))
    c = weather.config(SNOW)
    row = run(ha.read(c, None, now=0))
    assert row["snow_depth_mm"] == 101.6 and "snow_mm" not in row and "snowing" not in row   # a baseline only
    vals["snow_amount"] = st(1.5, "in", 60)
    row = run(ha.read(c, None, now=60))
    assert row["snow_mm"] == pytest.approx(12.7) and row["snowing"] == 1
    vals["snow_amount"] = st(0, "in", 120)                                   # a reset is not snow
    row = run(ha.read(c, None, now=120))
    assert row["snow_mm"] == 0.0


def test_a_total_that_steps_every_few_minutes_keeps_saying_snowing():
    vals = {"snow_amount": st(10, "mm", 0)}
    ha = weather.HAWeather(states(vals))
    c = weather.config({"ha": {"snowfall": "sensor.snow_amount"}})
    run(ha.read(c, None, now=0))                                            # the baseline
    flags = []
    for minute in range(1, 71):
        total = 10 + (minute // 5) * 2 if minute <= 30 else 22                  # a step every 5 min, then it stops
        vals["snow_amount"] = st(total, "mm", minute * 60)
        flags.append(run(ha.read(c, None, now=minute * 60))["snowing"])
    by_minute = dict(zip(range(1, 71), flags))
    assert all(by_minute[m] for m in range(5, 61))       # between steps, and for 30 min after the last rise
    assert not any(by_minute[m] for m in range(61, 71))


def test_a_total_that_went_stale_keeps_its_baseline():
    vals = {"snow_amount": st(100, "mm", 0)}
    ha = weather.HAWeather(states(vals))
    c = weather.config({"ha": {"snowfall": "sensor.snow_amount"}})
    run(ha.read(c, None, now=0))
    vals["snow_amount"] = st(100, "mm", 0)                                    # no report for 40 min (a lull)
    run(ha.read(c, None, now=2400))
    vals["snow_amount"] = {"state": "unavailable"}
    run(ha.read(c, None, now=2460))
    vals["snow_amount"] = st(120, "mm", 2520)                                 # it snows again
    assert run(ha.read(c, None, now=2520))["snow_mm"] == pytest.approx(20.0)


def test_a_rate_is_summed_over_the_minute_and_a_weather_entity_only_says_snowing():
    ha = weather.HAWeather(states(snow_amount=st(6, "mm/h", 0)))
    row = run(ha.read(weather.config({"ha": {"snowfall": "sensor.snow_amount"}}), None, now=0))
    assert row["snow_mm"] == pytest.approx(0.1) and row["snowing"] == 1
    ha = weather.HAWeather(states(home={"entity_id": "weather.home", "state": "snowy"}))
    row = run(ha.read(weather.config({"ha": {"snowfall": "weather.home"}}), None, now=0))
    assert row["snowing"] == 1 and "snow_mm" not in row                     # no amount from a condition


def test_a_stale_or_unreadable_snow_sensor_is_not_stored():
    now = 10_000.0
    vals = {"yard_snow_depth": st(4, "in", now, age_s=16 * 60), "snow_amount": st(5, "%", now)}
    ha = weather.HAWeather(states(vals))
    assert run(ha.read(weather.config(SNOW), None, now=now)) is None
    assert "15 min" in ha.status()["errors"]["sensor.yard_snow_depth"]
    assert "%" in ha.status()["errors"]["sensor.snow_amount"]
    vals["yard_snow_depth"] = {"state": "4", "attributes": {"unit_of_measurement": "in"}}   # HA gives no time
    assert run(ha.read(weather.config(SNOW), None, now=now)) is None
    vals["yard_snow_depth"] = {"state": "unavailable"}
    assert run(ha.read(weather.config(SNOW), None, now=now)) is None


def test_snow_rows_are_stored_and_summed_per_bucket(tmp_path):
    store = Store(str(tmp_path))
    for i in range(4):
        store.add_weather({"ts": 100 + i * 60, "snow_depth_mm": 10.0 + i, "snow_mm": 0.5, "snowing": 1})
    rows = store.weather_since(0)
    assert [r["snow_depth_mm"] for r in rows] == [10.0, 11.0, 12.0, 13.0] and rows[0]["snowing"] == 1
    assert sum(v for _, v in store.weather_series("snow_mm", 0, max_points=2)) == pytest.approx(2.0)


def test_snow_now_measured_only_while_fresh():
    now = 100_000.0
    rows = [{"ts": now - 600, "snow_depth_mm": 80.0, "snowing": 1, "snow_mm": 2.0},
            {"ts": now - 60, "temp_c": -4.0}]
    sn = weather.snow_now(rows, now, 76.2)
    assert sn["measured_mm"] == 80.0 and sn["last_depth_mm"] == 80.0 and sn["depth_age_s"] == 600
    assert sn["drawn_mm"] == 80.0 and sn["drawn_from"] == "measured"
    assert sn["snowing"] is True and sn["estimate_mm"] == 2.0 and sn["estimate_since"] == now - 600
    for later in (now + 301, now + 3600):                    # past 15 min: still drawn, never "measured"
        sn = weather.snow_now(rows, later, 76.2)
        assert sn["measured_mm"] is None and sn["drawn_from"] == "last measured" and sn["drawn_mm"] == 80.0
    assert weather.snow_now(rows, now + 3600, 76.2)["snowing"] is None
    sn = weather.snow_now(rows, now + 3 * 3600, 76.2)        # over 2 h: the default depth, for drawing only
    assert sn["last_depth_mm"] is None and sn["measured_mm"] is None
    assert sn["drawn_mm"] == 76.2 and sn["drawn_from"] == "default"


def test_unknown_is_never_zero():
    sn = weather.snow_now([{"ts": 0, "temp_c": -2.0}], 60, 76.2)
    assert sn["last_depth_mm"] is None and sn["snowing"] is None and sn["estimate_mm"] is None
    assert sn["measured_mm"] is None and sn["estimate_since"] is None and sn["drawn_from"] == "default"
    future = [{"ts": 1000, "snow_depth_mm": 50.0}]                   # the clock went back: not a fresh reading
    assert weather.snow_now(future, 0, 76.2)["measured_mm"] is None


def test_candidates_for_snow_by_device_class():
    out = weather.candidates([
        ent("sensor.lds01_current_depth", 120, "mm", "distance", "Snow depth"),
        ent("sensor.garage_door_distance", 2.1, "m", "distance", "Garage door"),
        ent("sensor.snow_accumulation", 1.2, "in", "precipitation", "Snow accumulation"),
        ent("sensor.precip_intensity", 0.4, "mm/h", "precipitation_intensity", "Precipitation intensity"),
        ent("sensor.trip", 12, "km", "distance"),                     # a unit no depth comes in
        ent("weather.home", "snowy", temperature=28, temperature_unit="°F"),
    ])
    assert [x["entity"] for x in out["snow_depth"]] == ["sensor.lds01_current_depth", "sensor.garage_door_distance"]
    assert out["snow_depth"][0]["likely"] and not out["snow_depth"][1]["likely"]
    assert [x["entity"] for x in out["snowfall"]] == ["sensor.precip_intensity", "sensor.snow_accumulation",
                                                      "weather.home"]
    assert all("estimate" in x["why"] or x["why"].startswith("weather") for x in out["snowfall"])
    assert "sensor.snow_accumulation" in [x["entity"] for x in out["rain"]]   # a rain total too: the owner picks
