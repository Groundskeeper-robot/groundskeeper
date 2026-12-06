"""Where Lawn conditions get their weather: the Tempest hub (app/tempest.py), Home Assistant sensors, or both.

Settings → Lawn conditions keeps `weather_sources`:
  station   Tempest serial to listen to (None = any station heard)
  units     "metric" | "us", for display only (everything is stored metric)
  ha        HA entity ids: rain (a rate, a running total, or an on/off rain sensor), temp, humidity, soil (a list);
            a weather.* entity can stand in for rain (its condition), temp and humidity. Snow (#154, ADR 0016), from
            HA only: snow_depth (a distance sensor at the yard: measured) and snowfall (an amount, a rate, an on/off
            sensor or a weather entity's snowy or not: an estimate, whatever it comes from)
  use       per input (rain, temp, humidity): "auto" (the Tempest while it reports, else HA), "tempest" or "ha"
  snow_default_mm  the depth drawn when nothing is measured (default 3 in); for drawing only, it never meets a rule
  snow_sensor_height_mm  null: the snow_depth entity gives the depth; a number: it gives the distance down to
            the surface (a raw laser or ultrasonic range) from this height above bare ground: depth = height − it

Both sources write rows to the same weather table, each only with the inputs it is the source for at that moment,
so rain is never counted twice. Soil moisture comes from HA only (Zigbee2MQTT sensors arrive there as entities)
and is stored as soil_pct: the wettest sensor's reading.
"""
import logging
import re
import time
from datetime import datetime

from .tempest import dew_point_c

log = logging.getLogger(__name__)

INPUTS = ("rain", "temp", "humidity")
TEMPEST_FRESH_S = 600                    # "auto" uses the Tempest while it has reported within this
RAIN_STALE_S = 900                       # a rain reading HA has not updated in this long counts as no reading
SOIL_STALE_S = 7200                      # ... a soil reading
ON_RAIN_MM_H = 1.0                       # an on/off rain sensor that is on counts as light rain
ENTITY = re.compile(r"[a-z_]+\.[a-z0-9_]+")
SNOW_INPUTS = ("snow_depth", "snowfall")
SNOW_STALE_S = 900                       # a snow reading HA has not updated in this long is not stored
SNOW_DEFAULT_MM = 76.2                   # 3 in
SNOW_DEFAULT_MAX_MM = 1000.0
SNOW_MAX_DEPTH_MM = 1000.0               # deeper than this is not a snow depth: a raw range, or the wrong entity
SNOW_HEIGHT_MM = (100.0, 5000.0)         # a sensor's height above bare ground
SNOW_HEIGHT_SLACK_MM = 50.0              # a range this much beyond the set height is noise over bare ground
SNOWING_HOLD_S = 1800                    # a running total that rose in this long still says snowing
DEFAULTS = {"station": None, "units": "metric",
            "ha": {"rain": None, "temp": None, "humidity": None, "soil": [], "snow_depth": None, "snowfall": None},
            "use": {k: "auto" for k in INPUTS}, "snow_default_mm": SNOW_DEFAULT_MM, "snow_sensor_height_mm": None}
TEMPEST_FIELDS = {"rain": ("rain_mm", "precip_type"), "temp": ("temp_c",), "humidity": ("rh",)}


def config(raw: dict | None) -> dict:
    """The stored setting merged over the defaults (always every key)."""
    raw = raw or {}
    ha = {**DEFAULTS["ha"], **(raw.get("ha") or {})}
    use = {**DEFAULTS["use"], **(raw.get("use") or {})}
    snow = raw.get("snow_default_mm", SNOW_DEFAULT_MM)
    return {"station": raw.get("station"), "units": raw.get("units") or "metric", "ha": ha, "use": use,
            "snow_default_mm": SNOW_DEFAULT_MM if snow is None else snow,
            "snow_sensor_height_mm": raw.get("snow_sensor_height_mm")}


def validate(value: dict) -> dict:
    """Clean a PUT body; raises ValueError with a message for the user."""
    if not isinstance(value, dict):
        raise ValueError("expected an object")
    out = config(value)
    if out["units"] not in ("metric", "us"):
        raise ValueError("units: metric or us")
    if out["station"] is not None and not (isinstance(out["station"], str) and re.fullmatch(r"[A-Za-z0-9-]{1,32}", out["station"])):
        raise ValueError("station: a Tempest serial like ST-00012345, or null for any")
    for k in INPUTS:
        if out["use"][k] not in ("auto", "tempest", "ha"):
            raise ValueError(f"use.{k}: auto, tempest or ha")
        if out["use"][k] == "ha" and not out["ha"][k]:
            raise ValueError(f"enter the Home Assistant entity for {k} before choosing HA only")
        e = out["ha"][k]
        if e is not None and not (isinstance(e, str) and ENTITY.fullmatch(e)):
            raise ValueError(f"ha.{k}: an entity id like sensor.backyard_rain_rate, or null")
    for k in SNOW_INPUTS:
        e = out["ha"][k]
        if e is not None and not (isinstance(e, str) and ENTITY.fullmatch(e)):
            raise ValueError(f"ha.{k}: an entity id like sensor.yard_snow_depth, or null")
    if out["ha"]["snow_depth"] and out["ha"]["snow_depth"].startswith(("weather.", "binary_sensor.")):
        raise ValueError("ha.snow_depth: a depth sensor (a number), not a weather entity or an on/off sensor")
    d = out["snow_default_mm"]
    if isinstance(d, bool) or not isinstance(d, (int, float)) or not 0 <= d <= SNOW_DEFAULT_MAX_MM:
        raise ValueError(f"snow_default_mm: 0 to {SNOW_DEFAULT_MAX_MM:g} mm")
    hgt = out["snow_sensor_height_mm"]
    if hgt is not None and (isinstance(hgt, bool) or not isinstance(hgt, (int, float))
                            or not SNOW_HEIGHT_MM[0] <= hgt <= SNOW_HEIGHT_MM[1]):
        raise ValueError(f"snow_sensor_height_mm: {SNOW_HEIGHT_MM[0]:g} to {SNOW_HEIGHT_MM[1]:g} mm, or null when "
                         "the sensor gives the depth itself")
    soil = out["ha"]["soil"]
    if not isinstance(soil, list) or len(soil) > 8 or not all(isinstance(e, str) and ENTITY.fullmatch(e) for e in soil):
        raise ValueError("ha.soil: up to 8 entity ids")
    return out


def source_for(cfg: dict, key: str, tempest_age_s: float | None) -> str | None:
    """Which source feeds an input right now: "tempest", "ha" or None (nothing configured for it)."""
    want = cfg["use"][key]
    has_ha = bool(cfg["ha"].get(key))
    fresh = tempest_age_s is not None and tempest_age_s <= TEMPEST_FRESH_S
    if want == "tempest":
        return "tempest"
    if want == "ha":
        return "ha" if has_ha else None
    return "tempest" if fresh or not has_ha else "ha"


def filter_tempest(row: dict, cfg: dict, tempest_age_s: float | None) -> dict:
    """A Tempest row without the inputs HA is the source for (dew follows temperature and humidity)."""
    out = dict(row)
    for key, fields in TEMPEST_FIELDS.items():
        if source_for(cfg, key, tempest_age_s) != "tempest":
            for f in fields:
                out.pop(f, None)
    if "temp_c" not in out or "rh" not in out:
        out.pop("dew_c", None)
    return out


# -- reading HA states --------------------------------------------------------------------------------------------
def _number(state: dict | None) -> float | None:
    try:
        v = float((state or {}).get("state"))
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _unit(state: dict | None) -> str:
    return str(((state or {}).get("attributes") or {}).get("unit_of_measurement") or "").strip().lower()


def _attrs(state: dict | None) -> dict:
    return (state or {}).get("attributes") or {}


def _is_weather(state: dict | None) -> bool:
    return str((state or {}).get("entity_id") or "").startswith("weather.")


def _to_c(v: float, unit: str) -> float:
    unit = unit.strip().lower()
    if unit in ("°f", "f", "fahrenheit"):
        return round((v - 32) * 5 / 9, 2)
    if unit in ("k", "kelvin"):
        return round(v - 273.15, 2)
    return v


def temp_c(state: dict | None) -> float | None:
    if _is_weather(state):                                # a weather.* entity keeps it in its attributes
        v = _number({"state": _attrs(state).get("temperature")})
        return None if v is None else _to_c(v, str(_attrs(state).get("temperature_unit") or ""))
    v = _number(state)
    return None if v is None else _to_c(v, _unit(state))


def humidity(state: dict | None) -> float | None:
    if _is_weather(state):
        return _number({"state": _attrs(state).get("humidity")})
    return _number(state)


def soil_pct(state: dict | None) -> float | None:
    """A moisture % sensor, or an on/off moisture sensor as 100 % (wet) / 0 % (dry)."""
    if (state or {}).get("state") in ("on", "off"):
        return 100.0 if state["state"] == "on" else 0.0
    return _number(state)


def age_s(state: dict | None, now: float) -> float | None:
    """How long ago HA last heard from the sensor (last_updated), or None when it does not say."""
    ages = []
    for key in ("last_reported", "last_updated"):         # last_reported moves on every report, even unchanged
        try:
            ages.append(now - datetime.fromisoformat(str((state or {})[key]).replace("Z", "+00:00")).timestamp())
        except (KeyError, TypeError, ValueError):
            pass
    return min(ages) if ages else None


RAINY = ("rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail")


def rain_reading(state: dict | None) -> tuple[str, float | bool] | None:
    """("on", bool) for an on/off rain sensor, ("rate", mm/h), or ("total", mm) for a running total. Raises
    ValueError for a unit it cannot read (mm/d, cm, %...), so a probability is never taken for millimetres."""
    if not state:
        return None
    if _is_weather(state):
        return "on", state.get("state") in RAINY
    if state.get("state") in ("on", "off"):
        return "on", state["state"] == "on"
    v, unit = _number(state), _unit(state)
    if v is None:
        return None
    if unit in ("mm/h", "mm/hr"):
        return "rate", v
    if unit in ("in/h", "in/hr"):
        return "rate", v * 25.4
    if unit == "mm/d":
        return "rate", v / 24
    if unit == "in/d":
        return "rate", v * 25.4 / 24
    if unit == "in":
        return "total", v * 25.4
    if unit == "mm":
        return "total", v
    if unit == "cm":
        return "total", v * 10
    raise ValueError(f"unit {unit or 'none'}: use mm, in, cm, mm/h, in/h, mm/d or in/d")


SNOWY = ("snowy", "snowy-rainy")
DEPTH_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
SNOW_RATE_MM_H = {"mm/h": 1.0, "mm/hr": 1.0, "cm/h": 10.0, "cm/hr": 10.0, "in/h": 25.4, "in/hr": 25.4,
                  "mm/d": 1 / 24, "cm/d": 10 / 24, "in/d": 25.4 / 24}
SNOW_TOTAL_MM = {"mm": 1.0, "cm": 10.0, "in": 25.4}


def snow_depth_mm(state: dict | None, height_mm: float | None = None) -> float | None:
    """The snow depth in mm from a depth sensor, or from a range sensor `height_mm` above bare ground (depth = height
    − the range). A small negative over bare ground is 0. Raises ValueError for a unit it cannot read and for a depth
    no snow reaches, so a raw range read as a depth (1.2 m over bare lawn) is never taken for a measurement."""
    if not state or _is_weather(state) or state.get("state") in ("on", "off"):
        return None
    v, unit = _number(state), _unit(state)
    if v is None:
        return None
    if unit not in DEPTH_MM:
        raise ValueError(f"unit {unit or 'none'}: use mm, cm, m, in or ft")
    mm = v * DEPTH_MM[unit]
    if height_mm is not None:
        if mm > height_mm + SNOW_HEIGHT_SLACK_MM:
            raise ValueError(f"reads {mm:.0f} mm down, farther than the sensor's set height ({height_mm:.0f} mm)")
        mm = height_mm - mm
    if mm > SNOW_MAX_DEPTH_MM:
        raise ValueError(f"{mm:.0f} mm is not a snow depth: if the sensor gives the distance down to the surface, "
                         "set its height above bare ground")
    return max(0.0, mm)


def snowfall_reading(state: dict | None) -> tuple[str, float | bool] | None:
    """Like rain_reading, for snow (as snow, not its water): ("on", bool) for a weather entity's snowy or not or an
    on/off sensor, ("rate", mm/h) or ("total", mm). Raises ValueError for a unit it cannot read."""
    if not state:
        return None
    if _is_weather(state):
        return "on", state.get("state") in SNOWY
    if state.get("state") in ("on", "off"):
        return "on", state["state"] == "on"
    v, unit = _number(state), _unit(state)
    if v is None:
        return None
    if unit in SNOW_RATE_MM_H:
        return "rate", max(0.0, v * SNOW_RATE_MM_H[unit])
    if unit in SNOW_TOTAL_MM:
        return "total", v * SNOW_TOTAL_MM[unit]
    raise ValueError(f"unit {unit or 'none'}: use mm, cm, in, mm/h, cm/h, in/h, mm/d, cm/d or in/d")


class HAWeather:
    """Polls the configured HA entities and turns them into weather rows. `get(entity)` returns HA's state dict
    (or None); it is injected so tests need no HA."""

    def __init__(self, get):
        self.get = get
        self.prev_total: dict[str, float] = {}               # entity -> its running total at the last read
        self.prev_snow: dict[str, float] = {}                # the same for the snowfall entity
        self.snow_rose_at: float | None = None               # when that total last rose
        self.last: dict = {}
        self.errors: dict[str, str] = {}
        self.last_at: float | None = None

    async def _state(self, entity: str) -> dict | None:
        try:
            st = await self.get(entity)
        except Exception as exc:
            self.errors[entity] = str(exc)[:120]
            return None
        if st is None or st.get("state") in ("unavailable", "unknown", None):
            self.errors[entity] = "unavailable"
            return None
        self.errors.pop(entity, None)
        return st

    async def read(self, cfg: dict, tempest_age_s: float | None, now: float | None = None) -> dict | None:
        """One row for the inputs HA is the source for now (plus soil), or None when there is nothing to read."""
        now = time.time() if now is None else now
        ha = cfg["ha"]
        row: dict = {"ts": round(now)}
        if ha.get("temp") and source_for(cfg, "temp", tempest_age_s) == "ha":
            st = await self._state(ha["temp"])
            row["temp_c"] = temp_c(st)
            if row["temp_c"] is not None:
                # When the sensor itself last reported (the row is stamped with the poll): a sensor that stopped
                # (a flat battery in the cold) keeps its last state in HA, and the cold floor must see its real age.
                age = age_s(st, now)
                row["temp_ts"] = round(now - max(0.0, age)) if age is not None else round(now)
        if ha.get("humidity") and source_for(cfg, "humidity", tempest_age_s) == "ha":
            row["rh"] = humidity(await self._state(ha["humidity"]))
        if "temp_c" in row and "rh" in row:
            row["dew_c"] = dew_point_c(row["temp_c"], row["rh"])
        if ha.get("rain"):
            # A running total is read every time, whichever source feeds rain now, so the step from the last read
            # is always just the last minute's rain: never the whole time the Tempest was the source.
            ent, feeds = ha["rain"], source_for(cfg, "rain", tempest_age_s) == "ha"
            st = await self._state(ent)
            try:
                reading = rain_reading(st)
            except ValueError as exc:
                self.errors[ent], reading = str(exc), None
            if reading and reading[0] == "rate" and (age_s(st, now) or 0) > RAIN_STALE_S:     # on/off holds its state
                self.errors[ent], reading = "no update from the sensor in 15 min", None
            dt = min(now - self.last_at, 600) if self.last_at else 60
            if reading:
                kind, v = reading
                if kind == "total":
                    prev = self.prev_total.get(ent)
                    self.prev_total = {ent: v}                # only the configured entity; a new one starts afresh
                    mm = max(0.0, v - prev) if prev is not None else 0.0     # a reset to 0 is not rain
                else:
                    rate = (ON_RAIN_MM_H if v else 0.0) if kind == "on" else v
                    mm = rate * dt / 3600
                if feeds:
                    row["rain_mm"] = round(mm, 3)
                    row["precip_type"] = 1 if (v if kind == "on" else mm > 0) else 0
            else:
                self.prev_total.pop(ent, None)
        dt = min(now - self.last_at, 600) if self.last_at else 60
        await self._read_snow(cfg, row, now, dt)
        soil = []
        for e in ha.get("soil") or []:
            st = await self._state(e)
            v = soil_pct(st)
            if v is not None and (st or {}).get("state") not in ("on", "off") and (age_s(st, now) or 0) > SOIL_STALE_S:
                self.errors[e], v = "no update from the sensor in 2 h", None
            if v is not None:
                soil.append({"entity": e, "pct": v})
        if soil:
            row["soil_pct"] = max(s["pct"] for s in soil)
        self.last, self.last_at = {"row": row, "soil": soil}, now
        return row if len(row) > 1 else None

    async def _read_snow(self, cfg: dict, row: dict, now: float, dt: float) -> None:
        """snow_depth_mm (measured), and snow_mm / snowing from the snowfall entity (an estimate). A depth or rate HA
        has not updated in SNOW_STALE_S is left out (an on/off state holds), so a stored row is at most that old. A
        running total is not: the step between two totals is right however long apart they were read."""
        ha = cfg["ha"]
        if ha.get("snow_depth"):
            ent = ha["snow_depth"]
            st = await self._state(ent)
            try:
                v = snow_depth_mm(st, cfg.get("snow_sensor_height_mm"))
            except ValueError as exc:
                self.errors[ent], v = str(exc), None
            if v is not None and (age_s(st, now) is None or age_s(st, now) > SNOW_STALE_S):
                self.errors[ent], v = "no update from the sensor in 15 min", None
            if v is not None:
                row["snow_depth_mm"] = round(v, 1)
        if ha.get("snowfall"):
            ent = ha["snowfall"]
            st = await self._state(ent)
            try:
                reading = snowfall_reading(st)
            except ValueError as exc:
                self.errors[ent], reading = str(exc), None
            if reading and reading[0] == "rate" and (age_s(st, now) is None or age_s(st, now) > SNOW_STALE_S):
                self.errors[ent], reading = "no update from the sensor in 15 min", None
            if ent not in self.prev_snow:
                self.prev_snow, self.snow_rose_at = {}, None        # only the configured entity
            if not reading:
                return                                              # a total keeps its last value to step from
            kind, v = reading
            if kind == "on":
                row["snowing"] = 1 if v else 0
            elif kind == "rate":
                row["snow_mm"], row["snowing"] = round(v * dt / 3600, 3), 1 if v > 0 else 0
            else:
                prev = self.prev_snow.get(ent)
                self.prev_snow = {ent: v}
                if prev is None:
                    return                                          # the first total is the baseline, not snow
                mm = max(0.0, v - prev)                             # a reset to 0 is not snow
                if mm > 0:
                    self.snow_rose_at = now
                row["snow_mm"] = round(mm, 3)
                # A service's total steps every few minutes: it is snowing until it has not risen for a while.
                row["snowing"] = 1 if self.snow_rose_at is not None and now - self.snow_rose_at <= SNOWING_HOLD_S else 0

    def status(self) -> dict:
        return {"last_at": self.last_at, "soil": self.last.get("soil", []), "errors": dict(self.errors)}


# -- snow now -----------------------------------------------------------------------------------------------------
MEASURED_FRESH_S = 900          # a depth row this new was a reading under 30 min old (it is stored within SNOW_STALE_S)
DRAWN_S = 7200                  # a depth reading is drawn on the map for up to 2 h, then the default depth is
ESTIMATE_S = 12 * 3600


def snow_now(rows: list[dict], now: float, default_mm: float) -> dict:
    """What the panel knows about snow now, from weather rows (oldest first). Only `measured_mm` is a measurement
    (ADR 0016), and it is None unless fresh; `last_depth_mm` is drawn for up to 2 h but is not one, nor is an
    estimate, a snowing state or the default depth. Unknown stays None, never 0. The estimate is summed since its
    oldest row in the last 12 h (`estimate_since`), not over hours it has no rows for."""
    def newest(field: str, max_age_s: float) -> dict | None:
        return next((w for w in reversed(rows) if w.get(field) is not None and 0 <= now - w["ts"] <= max_age_s), None)

    depth, snowing = newest("snow_depth_mm", DRAWN_S), newest("snowing", MEASURED_FRESH_S)
    fresh = bool(depth and now - depth["ts"] <= MEASURED_FRESH_S)
    est = [w for w in rows if w.get("snow_mm") is not None and 0 <= now - w["ts"] <= ESTIMATE_S]
    return {
        "measured_mm": depth["snow_depth_mm"] if fresh else None,
        "last_depth_mm": depth["snow_depth_mm"] if depth else None,
        "depth_age_s": round(now - depth["ts"]) if depth else None,
        "drawn_mm": depth["snow_depth_mm"] if depth else default_mm,
        "drawn_from": ("measured" if fresh else "last measured") if depth else "default",
        "snowing": None if snowing is None else bool(snowing["snowing"]),
        "estimate_mm": round(sum(w["snow_mm"] for w in est), 1) if est else None,
        "estimate_since": est[0]["ts"] if est else None,
    }


# -- picking entities ---------------------------------------------------------------------------------------------
# Which HA entities fit each input, by HA's device classes (the sensor and binary_sensor docs). The units are the
# ones the readers above understand, so anything offered here can be read.
RAIN_RATE_UNITS = ("mm/h", "mm/hr", "in/h", "in/hr", "mm/d", "in/d")
RAIN_TOTAL_UNITS = ("mm", "in", "cm")
TEMP_UNITS = ("°c", "°f", "c", "f", "k")
OUTDOOR = ("outdoor", "outside", "exterior", "yard", "garden", "weather", "tempest", "station")
LIKELY = {"rain": ("rain", "precip"), "temp": OUTDOOR, "humidity": OUTDOOR,
          "soil": ("soil", "lawn", "grass", "garden", "yard", "plant"), "snow_depth": ("snow", "depth"),
          "snowfall": ("snow",)}


def _fits(state: dict) -> dict[str, tuple[int, str]]:
    """{input: (rank, why)} for the inputs an entity can feed; a lower rank is a better kind of source."""
    domain = str(state.get("entity_id") or "").split(".", 1)[0]
    a, unit = _attrs(state), _unit(state)
    dc = str(a.get("device_class") or "").lower()
    out: dict[str, tuple[int, str]] = {}
    if domain == "weather":                               # the last resort for each input it has
        if a.get("temperature") is not None:
            out["temp"] = (3, "weather entity")
        if a.get("humidity") is not None:
            out["humidity"] = (3, "weather entity")
        out["rain"] = (4, "weather entity: rainy or not, no amount")
        out["snowfall"] = (4, "weather entity: snowy or not, no amount")
    elif domain == "binary_sensor" and dc == "moisture":
        out["rain"] = (2, "on/off: wet")
        out["soil"] = (2, "on/off: wet")
    elif domain == "sensor":
        if dc == "precipitation_intensity" and unit in SNOW_RATE_MM_H:
            out["snowfall"] = (0, "rate: an estimate; check it is snow, not rain or its water")
        elif dc == "precipitation" and unit in SNOW_TOTAL_MM:
            out["snowfall"] = (1, "running total: an estimate; check it is snow, not rain or its water")
        elif dc == "distance" and unit in DEPTH_MM:
            out["snow_depth"] = (0, "distance: a depth, or a range with the sensor's height set")
        if dc == "precipitation_intensity" and unit in RAIN_RATE_UNITS:
            out["rain"] = (0, "rain rate")
        elif dc == "precipitation" and unit in RAIN_TOTAL_UNITS:
            out["rain"] = (1, "running total")
        elif dc == "temperature" and unit in TEMP_UNITS:
            out["temp"] = (0, "temperature")
        elif dc == "humidity" and unit == "%":
            out["humidity"] = (0, "humidity")
        elif dc == "moisture" and unit == "%":
            out["soil"] = (0, "moisture %")
    return out


def _value(state: dict, key: str) -> str:
    st, a = state.get("state"), _attrs(state)
    if _is_weather(state):
        if key == "temp":
            return f"{a.get('temperature')} {a.get('temperature_unit') or ''}".strip()
        if key == "humidity":
            return f"{a.get('humidity')} %"
        return str(st)
    unit = a.get("unit_of_measurement")
    return f"{st} {unit}" if unit else str(st)


def _modelled(state: dict, forecasts: set[str]) -> bool:
    """A sensor that is most likely a weather service's model, not a measurement in the yard: weather and forecast
    integrations set an `attribution` (their data source), and their sensors are named after their weather entity
    (`weather.home` → `sensor.home_snow_depth`)."""
    if _attrs(state).get("attribution"):
        return True
    obj = str(state.get("entity_id") or "").split(".", 1)[-1]
    return any(obj.startswith(f"{f}_") for f in forecasts if f)


def candidates(states: list[dict]) -> dict:
    """Per input, the entities that fit it, likely ones first (an outdoor / rain / soil name, or a weather
    station), plus `all`: every sensor and binary sensor with a number or an on/off state, for integrations that
    set no device class. Each entry: entity, name, value (as HA shows it), why (what kind of source), likely."""
    picks: dict[str, list] = {k: [] for k in (*INPUTS, "soil", *SNOW_INPUTS)}
    every = []
    forecasts = {str(st.get("entity_id"))[len("weather."):] for st in states or [] if _is_weather(st)}
    for st in states or []:
        ent = str(st.get("entity_id") or "")
        if not ENTITY.fullmatch(ent) or st.get("state") in ("unavailable", "unknown"):
            continue
        name = str(_attrs(st).get("friendly_name") or ent)
        text = f"{ent} {name}".lower()
        for key, (rank, why) in _fits(st).items():
            likely = not _is_weather(st) and any(w in text for w in LIKELY[key])     # a weather entity is the last resort
            modelled = key == "snow_depth" and _modelled(st, forecasts)
            if modelled:                # only a sensor in the yard counts as measured (ADR 0016)
                likely, why = False, "a weather service's model, not a sensor in the yard: not measured"
            picks[key].append({"entity": ent, "name": name, "value": _value(st, key), "why": why, "likely": likely,
                               **({"modelled": True} if modelled else {}),
                               "_rank": (rank, not likely, name.lower())})
        if ent.split(".", 1)[0] in ("sensor", "binary_sensor") and (st.get("state") in ("on", "off") or _number(st) is not None):
            every.append({"entity": ent, "name": name, "value": _value(st, "")})
    for key in picks:
        picks[key].sort(key=lambda x: x.pop("_rank"))
    every.sort(key=lambda x: x["name"].lower())
    return {**picks, "all": every}
