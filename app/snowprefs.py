"""The snow blower's Work Preferences (#319): six of the robot's global settings, read and saved as the app does.

What the app does (docs/dev/map-writes.md → Global settings; ADR 0022): its Work Preference page reads
`read_global_params {"id": 1}` and saves with `save_global_params`, sending the record as its model holds it: the
keys of MODEL_KEYS, in that order, which is the read less the keys of LEFT_OUT (a docked capture of app 3.20.2; the
key list also a **[static read]** of that version). The six controls here, their keys, ranges and choices, and when
the app shows each, are a **[static read]** of app 3.20.2.

The panel changes these six keys and nothing else: every other key of the save goes back exactly as it was read,
among them the app's two snow schedule switches (ADR 0016), which the panel never changes. A write reads the record
fresh under the writer's lock, refuses a read it can't send back whole (a missing key, or one neither list knows),
saves, reads back and compares every key, the left-out ones too, and puts the previous record back on a mismatch."""
import time

from .mapwrite import WriteRefused, _same
from .robotbody import UNIVERSAL_BODY

READ, SAVE = "read_global_params", "save_global_params"
# The save's keys, in the order the app sends them (docked capture, app 3.20.2).
MODEL_KEYS = (
    "id", "max_rev", "min_rev", "max_roller_speed", "min_roller_speed", "stop_roller_speed", "chute_max_angle",
    "chute_min_angle", "pitch_max_angle", "pitch_min_angle", "push_pod_max_place", "push_pod_min_place",
    "recharge_battery", "recharge_battery_max", "recharge_battery_min", "resume_battery", "resume_battery_max",
    "resume_battery_min", "close_roller_battery", "standby_time", "stable_roller_current",
    "docking_station_clean_times", "plan_speed", "clean_mode", "docking_station_turn_mode", "enable_video_record",
    "enable_elec_fence", "enable_weather_schedule", "enable_no_notice", "default_plan_id",
    "docking_station_snow_throw_dir", "plan_roller_stop", "enable_snowbot_bypass", "enable_sam_bypass",
    "enable_blower_bypass", "anti_freeze_ctl", "tow_person_detect_status", "tow_obstacle_detect_status",
    "auto_linght_mode_inschdule", "rain_trigger_24_threshold", "rain_trigger_23_threshold", "trimmer_blade_speed",
    "trimming_moving_speed", "trimmer_line_feed_frequency", "enable_advanced_fusion", "rollover_tilt_detec",
    "lift_detec", "rain_temp_ntc_sensor_detec", "adaptive_resume", "dijkstra_path_enable", "slope_compensate_switch",
    "area_max_low_cfd_dis", "path_max_low_cfd_dis", "draw_path_max_low_cfd_dis", "en_trimmer",
    "new_low_battery_shutdown_enable")
# In the read, never in the app's save (same capture). A read after the app's saves still had them, unchanged.
LEFT_OUT = frozenset({
    "close_blade_battery", "close_blower_battery", "fence_mini_area", "low_battery_shutdown_enable",
    "max_blower_speed", "max_vel", "min_vel", "over_time", "push_pod_min_place_24", "stop_blower_speed",
    "tolerance_location", "use_global_low_cfd_dis"})
ENABLE_NULLABLE = "enable_charging_retry"        # new in app 3.20.2: bool or null, sent back as read when present

BATTERY = (10, 15)                               # Turn off Auger Battery Level: the app's slider, per cent
INTAKE = (30, 35, 40, 45, 50, 55)                # Snow Intake Effect: the app's slider, 30 to 55 in 5 steps (inferred)
CLEAN_TIMES = (0, 1, 2)                          # Docking Station Cleaning Times: the app's three choices (inferred)
# Docking Station Snow Throw Direction, Left / Front / Right: the values the app stores, by the robot's body.
THROW_UNIVERSAL, THROW_OTHER = (0, 90, 180), (10, 105, 200)
THROW_NAMES = ("Left", "Front", "Right")
KEYS = ("plan_roller_stop", "close_roller_battery", "stable_roller_current", "anti_freeze_ctl",
        "docking_station_clean_times", "docking_station_snow_throw_dir")

LABELS = {
    "plan_roller_stop": ("Auger in work plan", "Off: the robot does not run the auger during a plan. Yarbo "
                         "recommends switching it off only when there is no snow."),
    "close_roller_battery": ("Turn off auger at battery", "The robot stops the auger at this battery level, to be "
                             "sure it can get back to its charger."),
    "stable_roller_current": ("Snow intake effect", "The app's slider from Performance (30) to Efficiency (55)."),
    "anti_freeze_ctl": ("Auger anti-freeze", "On: the auger turns by itself for 2 seconds every 30 minutes, so it "
                        "does not freeze. Keep clear of the auger while this is on."),
    "docking_station_clean_times": ("Dock clearing passes", "How many times the robot clears the snow around its "
                                    "charger."),
    "docking_station_snow_throw_dir": ("Dock snow throw direction", "Where the snow goes while it clears around the "
                                       "charger. Front is the lower side of the slope."),
}


def record_of(reply) -> dict:
    """The record in a read_global_params reply. ValueError when the robot gave none. The reply's id is not checked:
    the app asks for id 1 and a robot whose settings were never saved answers 0 (docs/dev/protocol.md)."""
    data = reply.get("data") if isinstance(reply, dict) else None
    if not isinstance(reply, dict) or reply.get("state") not in (0, None) or not isinstance(data, dict) or not data:
        raise ValueError("the robot returned no global settings")
    return data


def read_problem(rec) -> str | None:
    """A read this panel can't save back as the app would: a key of the app's save is missing (the app would send a
    default for it), or the robot reports a key neither list knows (a save could reset it)."""
    if not isinstance(rec, dict):
        return "the robot returned no global settings"
    missing = [k for k in MODEL_KEYS if k not in rec]
    extra = sorted(set(rec) - set(MODEL_KEYS) - LEFT_OUT - {ENABLE_NULLABLE})
    if missing:
        return f"the robot's global settings lack {', '.join(missing[:4])}{' and more' if len(missing) > 4 else ''}"
    if extra:
        return f"the robot reports settings this panel does not know ({', '.join(extra[:4])}); a save could reset them"
    return None


def throw_choices(rec: dict, body: str | None) -> tuple | None:
    """The three values Left / Front / Right store on this robot: by its body when app.robotbody knows it, else the
    list the stored value belongs to; None when neither says."""
    if body:
        return THROW_UNIVERSAL if body == UNIVERSAL_BODY else THROW_OTHER
    v = rec.get("docking_station_snow_throw_dir")
    return next((t for t in (THROW_UNIVERSAL, THROW_OTHER) if any(_num(v) and _same(v, x) for x in t)), None)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def fields(rec: dict, body: str | None = None) -> list[dict]:
    """The six rows, in the app's order, each with its stored value and how it may be changed: `type` bool, int
    (min, max) or choice (options [[value, name]]); `invert` for the switch the robot stores the other way round;
    `why` when the row is read-only on this robot."""
    out = []
    for key in KEYS:
        label, help_ = LABELS[key]
        v = rec.get(key)
        row = {"key": key, "label": label, "help": help_, "value": v, "why": None}
        if key in ("plan_roller_stop", "anti_freeze_ctl"):
            row.update(type="bool", invert=key == "plan_roller_stop", confirm=key == "anti_freeze_ctl")
            if not isinstance(v, bool):
                row["why"] = "the robot does not report it"
        elif key == "close_roller_battery":
            row.update(type="int", min=BATTERY[0], max=BATTERY[1], unit="%")
            if not _num(v):
                row["why"] = "the robot does not report it"
        elif key == "stable_roller_current":
            row.update(type="choice", options=[[x, str(x)] for x in INTAKE])
            if not _num(v) or v <= 0:           # the app shows the slider only for a value above 0
                row["why"] = "this robot does not offer it"
        elif key == "docking_station_clean_times":
            row.update(type="choice", options=[[x, str(x)] for x in CLEAN_TIMES])
            if not _num(v):
                row["why"] = "the robot does not report it"
        else:
            choices = throw_choices(rec, body)
            row.update(type="choice", options=[[x, n] for x, n in zip(choices or (), THROW_NAMES)])
            times = rec.get("docking_station_clean_times")
            if not _num(v):
                row["why"] = "the robot does not report it"
            elif choices is None:
                row["why"] = "the panel can't tell which values this robot's body uses"
            elif not (_num(times) and times > 0):         # the app shows it only with dock clearing on
                row["why"] = "used only when dock clearing passes is above 0"
        out.append(row)
    return out


def payload(rec: dict, changes: dict, body: str | None = None) -> dict:
    """The save: the read's MODEL_KEYS in the app's order (and `enable_charging_retry` as read, when the robot has
    it), with the checked changes. ValueError for a read that can't be saved back, a key that is not one of the six
    or is read-only on this robot, or a value outside the app's range or choices."""
    why = read_problem(rec)
    if why:
        raise ValueError(why)
    out = {k: rec[k] for k in MODEL_KEYS}
    if ENABLE_NULLABLE in rec:
        out[ENABLE_NULLABLE] = rec[ENABLE_NULLABLE]
    rows = {f["key"]: f for f in fields(rec, body)}
    for k, v in changes.items():
        row = rows.get(k)
        if row is None:
            raise ValueError(f"{k} cannot be changed here")
        if row["why"]:
            raise ValueError(f"{row['label']}: {row['why']}")
        if row["type"] == "bool":
            if not isinstance(v, bool):
                raise ValueError(f"{row['label']}: true or false")
        elif row["type"] == "int":
            if not _num(v) or abs(v - round(v)) > 1e-9 or not row["min"] <= v <= row["max"]:
                raise ValueError(f"{row['label']}: a whole number from {row['min']} to {row['max']}")
            v = int(round(v))
        else:
            allowed = [o[0] for o in row["options"]]
            if not _num(v) or not any(_same(v, a) for a in allowed):
                raise ValueError(f"{row['label']}: one of {', '.join(str(o[1]) for o in row['options'])}")
            v = next(a for a in allowed if _same(v, a))
            if isinstance(rec[k], float):                # sent in the type the robot reports it in
                v = float(v)
        out[k] = v
    if "docking_station_snow_throw_dir" in changes and not out["docking_station_clean_times"] > 0:
        raise ValueError("Dock snow throw direction: used only when dock clearing passes is above 0")
    return out


def differs(after: dict, before: dict, sent: dict) -> list[str]:
    """The keys of a read-back that are wrong: a key of the save must hold what was sent; a key the save leaves out
    must hold what it held before. `id` is not compared: a first save turns the robot's 0 into 1."""
    wrong = [k for k in sent if k != "id" and not _same(after.get(k), sent[k])]
    wrong += [k for k in sorted(set(before) - set(sent)) if not _same(after.get(k), before.get(k))]
    return wrong


async def _read(read) -> tuple[dict | None, str | None]:
    try:
        return record_of(await read()), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def _what(before: dict, new: dict, changes: dict) -> str:
    return ", ".join(f"{LABELS[k][0]} {before.get(k)} -> {new.get(k)}" for k in changes
                     if not _same(before.get(k), new.get(k)))


async def write(writer, changes: dict, read, check=None, expect: dict | None = None, body: str | None = None,
                confirmed: bool = False) -> dict:
    """Change snow blower preferences. read: async () -> the raw read_global_params reply. expect: {key: value} the
    page showed for the keys it changes; a fresh read that differs refuses the write. confirmed: the person agreed to
    the auger turning by itself (needed to switch anti-freeze on). Raises WriteRefused before anything is sent and
    ValueError for bad input; after the send it returns what happened. Every outcome is an event."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("send {changes: {key: value}}")
    async with writer.lock:
        why = check() if check else None            # the gate again, now that no other write can run
        if why:
            raise WriteRefused(why)
        before, err = await _read(read)
        if before is None:
            raise WriteRefused(f"could not read the robot's settings first ({err})")
        moved = [k for k, v in (expect or {}).items() if k in KEYS and not _same(before.get(k), v)]
        if moved:
            raise WriteRefused("the robot's settings changed since the page read them; reload and check them")
        new = payload(before, changes, body)        # ValueError on bad input or a read unsafe to save
        if changes.get("anti_freeze_ctl") is True and before.get("anti_freeze_ctl") is not True and not confirmed:
            raise ValueError("Auger anti-freeze: confirm that the auger may turn by itself")
        what = _what(before, new, changes)
        if not what:
            return {"ok": True, "unchanged": True, "before": before, "after": before}
        writer.store.save_version("global_params", {"at": time.time(), "settings": before})    # kept before any send
        sent = await writer._send(SAVE, new)
        if not sent["sent"]:
            writer.store.event("snow_prefs_failed", f"not sent ({sent.get('error')})")
            return {"ok": False, "error": f"not sent ({sent.get('error')})", "before": before}
        note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
        after, err = await _read(read)
        if after is not None and differs(after, before, new) and not differs(after, before, payload(before, {})):
            again, _ = await _read(read)            # a late reply can hand back the old record: look again
            after = again or after
        if after is None:
            writer.store.event("snow_prefs_unverified", f"{what}; sent, but the read-back failed ({err})")
            return {"ok": False, "unverified": True, "before": before,
                    "error": f"sent, but could not read it back ({err}); reload to see what the robot has"}
        wrong = differs(after, before, new)
        if not wrong:
            writer.store.event("snow_prefs_written", f"{what}{note}")
            return {"ok": True, "before": before, "after": after, "at": time.time()}
        old = payload(before, {})
        if not differs(after, before, old):         # the robot kept its record: nothing to put back
            why = sent.get("error") or sent.get("msg")
            error = f"the robot refused the save ({why})" if why and not sent["ok"] else "the robot did not take the change"
            writer.store.event("snow_prefs_failed", f"{what}; {error}, nothing changed")
            return {"ok": False, "error": error, "before": before, "after": after}
        await writer._send(SAVE, old, rollback=True)
        restored, _ = await _read(read)             # the read-back decides, as it does for the save itself
        rollback_ok = restored is not None and not differs(restored, before, old)
        writer.store.event("snow_prefs_failed", f"read back differs ({', '.join(wrong)}); previous settings "
                                                f"{'restored' if rollback_ok else 'NOT restored - check the app'}")
        return {"ok": False, "error": f"the robot kept different values for {', '.join(wrong)}", "before": before,
                "after": restored or after, "rejected": after, "rollback_ok": rollback_ok}
