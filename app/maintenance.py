"""Maintenance timers (spec §15). Counters come from recorded telemetry. Each default item starts at Yarbo's own
recommended interval where Yarbo gives a number (RECOMMENDED, with its source); where Yarbo only says "regularly" the
interval starts empty. "Done" stores the counter value at that moment; progress is the distance since then.

An item belongs to a head (HEAD_OF, the item's `head`): the mower, the snow blower, or any. While the other of those
two heads is attached the item is paused: its count stands still (`paused_at`, `paused_base`), it is not due and no
reminder is sent. Any other report (no head attached, a blower, a number the panel doesn't know) pauses nothing, and
no report at all changes nothing. Yarbo gives no hour or distance interval for the snow blower, so its items are per
run, as needed, or once a season (when its head goes on or comes off)."""
import time
import uuid

from .scheduler import HEADS

UNITS = {
    "blade_hours": "blade-motor hours",
    "distance_km": "km of runs",
    "mows": "mower runs",
    "runs": "runs (any head)",
    "charge_cycles": "charge cycles",
    "days": "days",
    "head_change": "on head change",
    "snow_runs": "snow blower runs",
    "as_needed": "as needed (no count)",
    "head_on": "when its head goes on",
    "head_off": "when its head comes off",
}
HEAD_NAMES = {"any": "Any head", "mower": "Mower", "snow": "Snow blower"}
EVENT_UNITS = ("head_on", "head_off")          # due once each time the item's own head goes on, or comes off
RUN_UNITS = ("mows", "runs", "snow_runs")
# What an item paused for its head says, by the item's head (only the other of the two pauses it).
PAUSED_WHY = {"mower": "Paused while the snow blower is attached.", "snow": "Paused while the mower is attached."}

# Yarbo's recommendations (wiki.yarbo.com/maintenance/*, forum.yarbo.com staff posts; read 2026-10-09).
# key -> (name, unit, interval or None when Yarbo gives no number, what Yarbo says, source)
RECOMMENDED = {
    "blades": ("Blades: replace", "days", 90,
               "Yarbo: every three months, sooner in thick grass; disc blades can be flipped once",
               "https://wiki.yarbo.com/maintenance/guide"),
    "track_grease": ("Tracks: grease", "days", 14, "Yarbo: grease the tracks every two weeks",
                     "https://forum.yarbo.com/t/how-often-do-you-grease-the-tracks/5474"),
    "deck": ("Deck cleaning", "mows", None, "Yarbo: inspect the cutting disc area regularly for grass and debris",
             "https://wiki.yarbo.com/maintenance/guide"),
    "tracks": ("Wheels and treads: clean and check", "distance_km", None,
               "Yarbo: clean the underside of the tracks regularly; check for cracks and loose axles",
               "https://wiki.yarbo.com/maintenance/guide"),
    "lenses": ("Camera and lidar lenses", "days", None, "Yarbo: wipe the lenses to keep obstacle detection working",
               "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    "battery": ("Battery health review", "charge_cycles", 500, "Yarbo: rated for 500 cycles at 80 % capacity",
                "https://www.yarbo.com/products/yarbo-battery"),
    "season": ("Season service (head change)", "head_change", 1, "Yarbo: a system check before each season",
               "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    # Snow blower (read 2026-12-05). Yarbo gives no hours or distance for it: per run, as needed, or once a season.
    "snow_chute": ("Chute: check for clogs", "snow_runs", 1,
                   "Yarbo: before and after every run; clear a clog with the tool, never a hand",
                   "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    "snow_auger": ("Auger, impeller and shear pins: inspect", "snow_runs", 1,
                   "Yarbo: inspect the auger, housing, impeller and shear pins before and after every run",
                   "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    "snow_shear_pins": ("Shear pins: replace", "as_needed", None, "Yarbo: replace a broken shear pin",
                        "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    "snow_scraper": ("Scraper bar and skid shoes: replace", "as_needed", None,
                     "Yarbo: replace them when they show excessive wear",
                     "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    "snow_preseason": ("Pre-winter check", "head_on", 1, "Yarbo: a quick system check before winter",
                       "https://wiki.yarbo.com/maintenance/routine-maintenance"),
    "snow_lubricate": ("Auger shaft and gearbox: lubricate", "head_on", 1,
                       "Yarbo: keep them lubricated to spare the shear pins (no interval given)",
                       "https://www.yarbo.com/blogs/all/"
                       "what-is-a-shear-pin-and-its-application-tools-you-need-to-know"),
    "snow_storage": ("Off-season storage", "head_off", 1,
                     "Yarbo: store it properly and charge the battery regularly in the off-season",
                     "https://wiki.yarbo.com/maintenance/routine-maintenance"),
}
# The head a default belongs to; one not listed is for any head.
HEAD_OF = {"blades": "mower", "deck": "mower", **{k: "snow" for k in RECOMMENDED if k.startswith("snow_")}}
FIRST_DEFAULTS = ("blades", "track_grease", "deck", "tracks", "lenses", "battery", "season")   # defaults version 1
# Names the first defaults had (before RECOMMENDED), so an install from then is matched to its key.
OLD_NAMES = {"Blades: inspect or replace": "blades", "Deck cleaning": "deck", "Wheels and treads": "tracks",
             "Camera and lidar lenses": "lenses", "Battery health review": "battery",
             "Season service (head change)": "season"}
DEFAULTS_VERSION = 2            # 2: items carry a head, and the snow blower has its own


def _baseline(unit: str, counters: dict, done_at: float) -> float:
    return round(done_at / 86400, 3) if unit == "days" else counters.get(unit, 0)


def _default(key: str, counters: dict, now: float) -> dict:
    name, unit, interval, _, _ = RECOMMENDED[key]
    return {"id": uuid.uuid4().hex[:8], "key": key, "name": name, "unit": unit, "interval": interval, "done_at": now,
            "baseline": _baseline(unit, counters, now), "note": "", "head": HEAD_OF.get(key, "any")}


def default_items(counters: dict) -> list[dict]:
    now = time.time()
    return [_default(key, counters, now) for key in RECOMMENDED]


def upgrade(items: list[dict], counters: dict) -> list[dict]:
    """Bring an install made before the recommendations up to them, once: a default item whose interval was never
    set takes Yarbo's (and its unit); one with the user's own interval keeps it; missing defaults are added. Items
    the user made are untouched."""
    out, seen = [], set()
    for it in items:
        key = it.get("key") or OLD_NAMES.get(it.get("name"))
        if key in RECOMMENDED and key not in seen:
            seen.add(key)
            name, unit, interval, _, _ = RECOMMENDED[key]
            it = {**it, "key": key}
            if it.get("interval") is None:
                it.update(name=name, interval=interval)
                if unit != it.get("unit"):                   # a new count: from now, not from install day
                    now = time.time()
                    it.update(unit=unit, done_at=now, baseline=_baseline(unit, counters, now))
        out.append(it)
    now = time.time()
    for key in FIRST_DEFAULTS:
        if key not in seen:
            name, unit, interval, _, _ = RECOMMENDED[key]
            out.append({"id": uuid.uuid4().hex[:8], "key": key, "name": name, "unit": unit, "interval": interval,
                        "done_at": now, "baseline": _baseline(unit, counters, now), "note": ""})
    return out


def add_heads(items: list[dict], counters: dict) -> list[dict]:
    """Bring an install made before items had a head up to them, once (defaults version 2). Every stored item keeps
    its id, interval, count and note and gains a head: the mower for the mower defaults and for anything counted in
    blade-motor hours or mower runs, any head for the rest. The snow blower defaults are added, counting from now.
    A default the user deleted earlier is not brought back."""
    def head(it):
        return HEAD_OF.get(it.get("key")) or ("mower" if it.get("unit") in ("blade_hours", "mows") else "any")
    out = [it if it.get("head") in HEAD_NAMES else {**it, "head": head(it)} for it in items]
    have, now = {it.get("key") for it in out}, time.time()
    return out + [_default(key, counters, now) for key in RECOMMENDED if key not in FIRST_DEFAULTS and key not in have]


def head_group(head_type):
    """The head an item can belong to: "mower" or "snow"; "other" for any other report (no head attached, a blower, a
    number the panel doesn't know); None when the robot has not reported a head."""
    if type(head_type) is not int:
        return None
    return next((g for g in ("mower", "snow") if head_type in HEADS[g]), "other")


def apply_head(items: list[dict], counters: dict, head_type, now: float | None = None) -> tuple[list[dict], bool]:
    """Pause and resume items for the head the robot reports; returns the items and whether any changed (then they
    are saved). An item is paused only while the other of mower and snow blower is attached: any other report pauses
    nothing, so an item is never hidden by a head the panel can't place. No report (None) changes nothing: what the
    last report set stands, which keeps a panel restart from waking the other head's items. A paused item's count
    stands still; on resume its baseline moves by what passed meanwhile. An item due when its head goes on or comes
    off (EVENT_UNITS) is set due by that change, never by the first report the item sees."""
    group = head_group(head_type)
    if group is None:
        return items, False
    now = time.time() if now is None else now
    out, changed = [], False
    for old in items:
        it, head = dict(old), old.get("head")
        if head in ("mower", "snow"):
            unit = it["unit"]
            if group != "other":
                on, was = group == head, it.get("head_was")
                if was is not None and (was == "on") != on:
                    if unit == "head_on" and on:
                        it["due_since"] = now
                    elif unit == "head_off":
                        it["due_since"] = None if on else now
                it["head_was"] = "on" if on else "off"
            # An item for when its head comes off is never paused: its head being off is its time.
            pause = group not in (head, "other") and unit != "head_off"
            if pause and it.get("paused_at") is None:
                it.update(paused_at=now, paused_base=counters.get(unit, 0))
            elif not pause and it.get("paused_at") is not None:
                it["baseline"] = (it.get("baseline") or 0) + counters.get(unit, 0) - (it.get("paused_base") or 0)
                it["paused_at"] = it["paused_base"] = None
        changed = changed or it != old
        out.append(it)
    return (out, True) if changed else (items, False)


def mark_done(it: dict, counters: dict, note: str = "", now: float | None = None) -> None:
    """The job was done now: the count starts again (a paused item's too, so it resumes from zero)."""
    it["baseline"] = counters.get(it["unit"], 0)
    it["done_at"] = time.time() if now is None else now
    it["note"] = str(note)[:200]
    if it.get("paused_at") is not None:
        it["paused_base"] = it["baseline"]


def clean_items(body: list, stored: list[dict], counters: dict) -> list[dict]:
    """The items a client sent, checked (ValueError says what is wrong) and joined with what the panel holds for the
    same id: an item sent without a head keeps the one it had, and the pause state is the panel's, never the
    client's. Changing an item's head starts it afresh for the next head report."""
    have, clean = {i.get("id"): i for i in stored}, []
    for it in body:
        if not isinstance(it, dict) or it.get("unit") not in UNITS or not str(it.get("name", "")).strip():
            raise ValueError("each item needs a name and a known unit")
        interval, old = it.get("interval"), have.get(it.get("id")) or {}
        if interval is not None and not (isinstance(interval, (int, float)) and interval > 0):
            raise ValueError("interval must be a positive number or null")
        head = it.get("head") or old.get("head") or "any"
        if head not in HEAD_NAMES:
            raise ValueError("head must be one of " + ", ".join(HEAD_NAMES))
        if it["unit"] in EVENT_UNITS and head == "any":
            raise ValueError("an item due when its head goes on or comes off needs a head: mower or snow")
        new = {"id": it.get("id") or uuid.uuid4().hex[:8],
               "key": it["key"] if isinstance(it.get("key"), str) and it["key"] in RECOMMENDED else None,
               "name": str(it["name"]).strip(), "unit": it["unit"], "interval": interval,
               "done_at": it.get("done_at") or time.time(), "baseline": it.get("baseline", 0),
               "note": str(it.get("note", ""))[:200], "head": head}
        if old.get("head") == head:
            new.update({k: old[k] for k in ("head_was", "due_since", "paused_at", "paused_base") if k in old})
            if new.get("paused_at") is not None and old.get("unit") != new["unit"]:
                new["paused_base"] = counters.get(new["unit"], 0)      # a new count stands still from here
        elif old.get("paused_at") is not None and old.get("unit") == new["unit"]:
            new["baseline"] = (new["baseline"] or 0) + counters.get(new["unit"], 0) - (old.get("paused_base") or 0)
        clean.append(new)
    return clean


def counters_from(store, head_changes: int) -> dict:
    db = store.db
    blade_s = 0.0
    prev = None
    for ts, run_id, rpm_l, rpm_r in db.execute(
            "SELECT ts, run_id, blade_rpm_l, blade_rpm_r FROM telemetry WHERE run_id IS NOT NULL ORDER BY ts"):
        if prev and prev[1] == run_id and ts - prev[0] <= 5 and ((prev[2] or 0) > 0 or (prev[3] or 0) > 0):
            blade_s += ts - prev[0]
        prev = (ts, run_id, rpm_l, rpm_r)
    distance = db.execute("SELECT COALESCE(SUM(distance_m), 0) FROM runs").fetchone()[0] or 0
    mows = db.execute("SELECT COUNT(*) FROM runs WHERE head_type IN (3, 5)").fetchone()[0]
    runs = db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    snow_runs = db.execute(f"SELECT COUNT(*) FROM runs WHERE head_type IN ({', '.join('?' * len(HEADS['snow']))})",
                           sorted(HEADS["snow"])).fetchone()[0]
    cycles, last = 0, None
    for (charging,) in db.execute("SELECT charging FROM telemetry WHERE charging IS NOT NULL ORDER BY ts"):
        on = charging > 0
        if on and last is False:
            cycles += 1
        last = on
    return {"blade_hours": round(blade_s / 3600, 2), "distance_km": round(distance / 1000, 2), "mows": mows,
            "runs": runs, "snow_runs": snow_runs, "charge_cycles": cycles, "days": round(time.time() / 86400, 3),
            "head_change": head_changes}


def status(items: list[dict], counters: dict) -> list[dict]:
    out = []
    for it in items:
        unit, paused = it["unit"], it.get("paused_at") is not None
        used = (it.get("paused_base") or 0 if paused else counters.get(unit, 0)) - (it.get("baseline") or 0)
        interval = it.get("interval")
        pct = None if not interval else round(100 * used / interval, 1)
        due = "set an interval" if not interval else "overdue" if pct >= 100 else "due soon" if pct >= 85 else "ok"
        if interval == 1 and unit in RUN_UNITS:              # every run: due after one, not "overdue"
            due = "due" if used >= 1 else "ok"
        if unit == "head_change":
            pct, due = (100.0, "due") if used >= 1 else (0.0, "ok")
        elif unit in EVENT_UNITS:
            used = 1 if (it.get("due_since") or 0) > (it.get("done_at") or 0) else 0
            pct, due = (100.0, "due") if used else (0.0, "ok")
        elif unit == "as_needed":
            used, pct, due = 0, None, "as needed"
        if paused:
            due = "paused"
        rec = RECOMMENDED.get(it.get("key"))
        recommended = None if not rec else {"unit": rec[1], "interval": rec[2], "says": rec[3], "source": rec[4]}
        head = it.get("head") if it.get("head") in HEAD_NAMES else "any"
        out.append({**it, "used": round(used, 2), "pct": pct, "due": due, "unit_label": UNITS.get(unit, unit),
                    "recommended": recommended, "head": head, "head_label": HEAD_NAMES[head], "paused": paused,
                    "paused_why": PAUSED_WHY.get(head) if paused else None})
    return out
