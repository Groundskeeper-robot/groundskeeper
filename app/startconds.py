"""Start conditions for snow schedule windows (#156, ADR 0016): what a window waits for before it wants a start.

A window's `conditions` is {"mode": "all" | "any", "items": [{"reading": ..., "value": ...}]}. They only decide when
a scheduled start is wanted: every start check still applies, and a start from Live, an assistant or a token has
none. Only a fresh measured depth can let an auto-start window start by itself; a start that rests on an estimate
or on the snowing state asks a person to confirm. Unknown is unmet. "New snow" counts from the end of the last snow
run that finished its plan, no further back than LOOKBACK_S (and from LOOKBACK_S ago when no snow run has finished).

A depth sensor can glitch: one row of 0 (a reboot, a beam through a gap) or one of 600 mm (an animal under it) must
not start the robot. So every depth goes through a median of three rows (`_median3`), both the depth now and the
lowest depth since the clear that new snow counts from, and the scheduler wants an auto-start's conditions met
without a break for AUTO_HOLD_S before it starts by itself.
"""
import math
import statistics

from .weather import MEASURED_FRESH_S

LOOKBACK_S = 7 * 86400          # how far back "since the last clear" reaches when the last clear is older
MAX_ITEMS = 6
REPEAT_GAP_S = 3600             # a repeating window starts at most once an hour
AUTO_HOLD_S = 600               # an auto-start wants its conditions met this long without a break
MIN_MM = 10                     # a length condition below this would start on a sensor's noise
UNMET = "start conditions not met yet"
HOLDING = "start conditions met, holding before an automatic start"
REPEAT_WAIT = "started today; waiting for a finished clear and its conditions again"
# reading -> (words, unit of `value`, measured, value range). Lengths are mm, as everything is stored.
READINGS = {
    "new_snow": ("New snow since the last clear (measured)", "mm", True, (MIN_MM, 1000)),
    "depth": ("Snow on the ground (measured)", "mm", True, (MIN_MM, 1000)),
    "new_snow_estimate": ("New snow since the last clear (estimate)", "mm", False, (MIN_MM, 1000)),
    "stopped_snowing": ("Stopped snowing for at least", "min", False, (5, 720)),
    "snowing": ("Still snowing", None, False, None),
}


def validate(raw) -> dict | None:
    """Clean a window's conditions (None or no items = none). Raises ValueError with a message for the user."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("conditions: an object with mode and items, or null")
    items = raw.get("items") or []
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError(f"conditions.items: a list of up to {MAX_ITEMS}")
    mode = raw.get("mode", "all")
    if mode not in ("all", "any"):
        raise ValueError("conditions.mode: all or any")
    out = []
    for it in items:
        reading = it.get("reading") if isinstance(it, dict) else None
        if reading not in READINGS:
            raise ValueError(f"conditions: a reading is one of {', '.join(READINGS)}")
        lo_hi = READINGS[reading][3]
        if lo_hi is None:
            out.append({"reading": reading, "value": None})
            continue
        v = it.get("value")
        try:
            ok = (not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)
                  and lo_hi[0] <= v <= lo_hi[1])
        except OverflowError:                   # an int too large for a float
            ok = False
        if not ok:
            raise ValueError(f"conditions: {READINGS[reading][0].lower()} is {lo_hi[0]} to {lo_hi[1]} "
                             f"{READINGS[reading][1]}")
        out.append({"reading": reading, "value": float(v)})
    return {"mode": mode, "items": out} if out else None


def _median3(rows: list[dict]) -> list[tuple[float, float]]:
    """(ts, depth) for each depth row that has two before it, the depth being the median of the three: one bad row,
    high or low, never shows."""
    d = [(w["ts"], w["snow_depth_mm"]) for w in rows if w.get("snow_depth_mm") is not None]
    return [(d[i][0], statistics.median(x[1] for x in d[i - 2:i + 1])) for i in range(2, len(d))]


def readings(rows: list[dict], now: float, clear_end: float | None) -> dict:
    """Each reading's value now, or None when unknown, from weather rows (oldest first) that reach back to
    `clear_end` or LOOKBACK_S. A snowing state counts only while its newest row is fresh, a depth only while its
    three newest rows are (their median is the depth)."""
    rows = [w for w in rows if w["ts"] <= now]

    def fresh(field: str) -> dict | None:
        w = next((w for w in reversed(rows) if w.get(field) is not None), None)
        return w if w and now - w["ts"] <= MEASURED_FRESH_S else None

    snowing_row = fresh("snowing")
    since = max(clear_end or 0.0, now - LOOKBACK_S)
    # Each median is over that row and the two before it, so the depth now needs all three fresh.
    filtered = _median3(rows)
    depth_rows = [w for w in rows if w.get("snow_depth_mm") is not None][-3:]
    fresh3 = len(depth_rows) == 3 and now - depth_rows[0]["ts"] <= MEASURED_FRESH_S
    depth = filtered[-1][1] if fresh3 and filtered else None
    out = {"depth": depth, "snowing": None if snowing_row is None else bool(snowing_row["snowing"])}
    rows = [w for w in rows if w["ts"] >= since]
    # New snow: the rise above the lowest (filtered) depth since the clear ended (snow settles; a sensor over a spot
    # that is never cleared keeps the depth from before). Filtered over those rows alone, so no median mixes in a
    # depth from before the clear.
    base = [d for _, d in _median3(rows)]
    out["new_snow"] = max(0.0, depth - min(base)) if depth is not None and base else None
    est = [w for w in rows if w.get("snow_mm") is not None]
    out["new_snow_estimate"] = (round(sum(w["snow_mm"] for w in est), 1)
                                if est and now - est[-1]["ts"] <= MEASURED_FRESH_S else None)
    # Stopped snowing: minutes since the last row that said snowing, while the newest says it is not. It never
    # snowed since the clear: unknown, not "stopped".
    last_snow = next((w for w in reversed(rows) if w.get("snowing")), None)
    out["stopped_snowing"] = (round((now - last_snow["ts"]) / 60, 1)
                              if out["snowing"] is False and last_snow is not None else None)
    return out


def evaluate(conds: dict | None, values: dict) -> dict | None:
    """Whether a window's conditions are met now, and whether that rests on measured readings only (an auto-start
    window may start by itself only then)."""
    if not conds:
        return None
    items = []
    for it in conds["items"]:
        words, unit, measured, _ = READINGS[it["reading"]]
        v = values.get(it["reading"])
        met = (v is True) if it["reading"] == "snowing" else (v is not None and v >= it["value"])
        items.append({**it, "label": words, "unit": unit, "measured": measured, "now": v, "met": met})
    if conds["mode"] == "all":
        met = all(i["met"] for i in items)
        measured_only = met and all(i["measured"] for i in items)
    else:
        met = any(i["met"] for i in items)
        measured_only = any(i["met"] and i["measured"] for i in items)
    return {"mode": conds["mode"], "met": met, "measured_only": measured_only, "items": items}
