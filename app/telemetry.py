"""Turn the robot's snapshot (get_device_msg / DeviceMSG) into flat, typed values.

Ingestion is tolerant by design: firmware updates rename and drop fields, so a missing or non-numeric value
becomes None and never an error.
"""
import math

from . import heads

FIELDS = {
    "x": "CombinedOdom.x",
    "y": "CombinedOdom.y",
    "phi": "CombinedOdom.phi",
    "odom_ts": "CombinedOdom.timestamp",             # the robot's time for this pose (ms; stored in s)
    "rtk_status": "RTKMSG.status",
    "sats": "RTKMSG.sat_num",
    "heading_dop": "RTKMSG.heading_dop",
    "rtk_lat": "RTKMSG.lan",
    "rtk_lon": "RTKMSG.lon",
    "rtcm_age": "rtcm_age",
    "battery": "BatteryMSG.capacity",
    "battery_health": "BatteryMSG.health",
    "voltage_mv": "BatteryMSG.voltage",
    "current_ma": "BatteryMSG.current",
    "charging": "StateMSG.charging_status",
    "working_state": "StateMSG.working_state",
    "planning": "StateMSG.on_going_planning",
    "recharging": "StateMSG.on_going_recharging",
    "planning_paused": "StateMSG.planning_paused",   # 0 none, 1 paused, 2 parked on the charger mid-plan
    "car_controller": "StateMSG.car_controller",     # True while the plan drives the wheels
    # ADR 0028, [static read] app 3.20.2 (StateMSG tags 35 and 36): a waypoint drive started in the app (1 while it
    # runs), and Follow Me (a bool in the robot's reports; the SDK calls it Follow Mode). Read only: the panel never
    # starts either. A bool becomes 1 or 0 here.
    "mul_points": "StateMSG.on_mul_points",
    "follow": "StateMSG.robot_follow_state",
    "odom_conf": "combined_odom_confidence",         # 0-1 position confidence; below 0.5 = dead reckoning (wiki: PPVS)
    "heading_obs": "RTKMSG.heading_obs",             # satellites seen by the heading antenna pair
    "heading_multi": "RTKMSG.heading_multi",         # ...shared by both antennas (probably the app's "L2" count)
    "hgt": "RTKMSG.hgt",                             # RTK height in metres (about 279 at the dock; cm-grade on a fix)
    "error_code": "StateMSG.error_code",
    "stuck": "StateMSG.stuck",
    "obstacle": "StateMSG.obstacle",
    "speed_l": "WheelSpeedMSG.left",
    "speed_r": "WheelSpeedMSG.right",
    "wheel_cur_l": "EletricMSG.lwheel_current",
    "wheel_cur_r": "EletricMSG.rwheel_current",
    "pitch": "RunningStatusMSG.gyro_pitch",
    "roll": "RunningStatusMSG.gyro_roll",
    "halow": "halow_status.strength",
    "rain": "RunningStatusMSG.rain_sensor_data",
    "head_type": "HeadMsg.head_type",
    "chute_angle": "RunningStatusMSG.chute_angle",
    # #132: the snow blower's auger and chute readings, recorded raw under the robot's own names. [static read] app
    # 3.20.4: the app parses them and shows them only on its debug page; what each is was inferred from a run with
    # the auger on (docs/dev/robot-states.md, "Snow blower readings"). Nothing in the panel acts on them.
    "snow_roller_motor": "RunningStatusMSG.snow_roller_motor",
    "snow_roller_motor_err": "RunningStatusMSG.snow_roller_motor_err",
    "brushless_motor_current": "EletricMSG.brushless_motor_current",
    "current_chute": "EletricMSG.current_chute",
    "chute_steering_engine_info": "RunningStatusMSG.chute_steering_engine_info",
    "blade_rpm_l": "mower_head_info03.left_blade_motor_rpm",
    "blade_rpm_r": "mower_head_info04.right_blade_motor_rpm",
    "blade_cur_l": "mower_head_info03.left_blade_motor_current",
    "blade_cur_r": "mower_head_info04.right_blade_motor_current",
    "blade_temp_l": "mower_head_info03.left_blade_motor_temp",
    "blade_temp_r": "mower_head_info04.right_blade_motor_temp",
    "cpu_temp": "system_info.cpu.Temperature",
    "cpu_usage": "system_info.cpu.Usage",                      # percent, 0-100 for the whole CPU
    "mem_available_kb": "system_info.mem.MemAvailable",         # kB, as in /proc/meminfo
    "mem_free_kb": "system_info.mem.MemFree",
    "mem_cached_kb": "system_info.mem.Cached",
    "disk_available_b": "system_info.userdata.disk.availableSize",   # bytes, the robot's user-data partition
    "disk_used_b": "system_info.userdata.disk.usedSize",
    "odo_l": "WheelSpeedMSG.dist_left",
    "odo_r": "WheelSpeedMSG.dist_right",
}

# StateMSG code tables, from the official integration (YarboInc/YarboHA sensor.py) and yarbo-local codes.yaml
# (research 2026-10-06, docs/dev/robot-states.md). Negative values are errors. -25 is not in those tables: it is
# named from the official app's dialog for it and a recorded snow blower session (docs/dev/robot-states.md §1).
# The codes after "app 3.19.10" are named from the official app's own texts (a static read, docs/dev/robot-states.md);
# so is -44, where the app shows a collision and has no WP017.
PLAN_ERRORS = {
    -2: ("WP002", "Create plan history failed"), -10: ("WP003", "Plan not found"), -11: ("WP004", "Failed to read plan"),
    -12: ("WP005", "Failed to calculate route"), -20: ("WP006", "Outside mapped area"), -21: ("WP007", "Area data error"),
    -22: ("WP008", "Route data error"), -23: ("", "In a no-go zone"), -88: ("", "In a no-go zone"),
    -24: ("", "Low battery"), -25: ("", "No throw or blow direction set"), -26: ("WP012", "Module position failure"),
    -30: ("WP013", "Location data exception"), -31: ("WP014", "Docking station exception"),
    -40: ("", "Obstacle mark failed"), -42: ("", "Out of boundary"),
    -43: ("WP016", "Unable to navigate obstacle"), -44: ("", "Collision: obstacle in front"),
    -47: ("", "Out of boundary by more than 1.5 m"), -92: ("WP025", "Out of boundary"),
    # app 3.19.10
    -9: ("", "Track slippage: may be stuck at the dock"), -13: ("", "Head does not support this plan"),
    -27: ("", "Plan has no work area"), -28: ("", "Tow route planning failed"),
    -29: ("", "Manual action needed at a pathway entrance"), -32: ("", "Tow mode needs at least 1,000 sq ft"),
    -33: ("", "Tow mode allows at most 2 no-go zones"), -34: ("", "Obstacle in front (tow mode)"),
    -35: ("", "Tow mode not available on a pathway or at the dock"), -41: ("", "Track slippage"),
    -46: ("", "Collision while returning to charge"), -48: ("", "Charging failed: obstacle on the way back"),
    -49: ("", "Pathway blocked by an obstacle"), -50: ("", "Obstacle too close (ultrasonic)"),
    -51: ("", "Unstable GPS, positioning unavailable"), -52: ("WP030", "IMU data anomaly"),
    -53: ("", "Route calculation failed"), -54: ("WP032", "Route cut off by a no-go zone"),
    -55: ("", "Obstacle on the pathway (ultrasonic)"), -56: ("", "Obstacle on the way to charge (ultrasonic)"),
    -57: ("", "Blocked at a pathway intersection"), -58: ("", "Blocked at a pathway connection, cannot reach the dock"),
    -59: ("", "Out of bounds"), -89: ("WP022", "Head would leave the boundary, obstacle behind"),
    -90: ("WP023", "Rear would leave the boundary, obstacle at the head"),
    -91: ("WP024", "Dead corner: obstacles front and rear"), -96: ("", "Docking station within an area"),
    -97: ("", "Charging point on a pathway"), -98: ("", "Sidewalk crosses the docking station"),
    -99: ("", "Patrol line crosses the docking station"), -100: ("", "Dead end crosses the docking station"),
    -101: ("L004", "Linear actuator reset failed"), -102: ("", "Pathway end point in a no-go zone"),
    -103: ("", "Trimmer angle limit reached"), -104: ("", "Trimmer cable loose"), -105: ("", "Trimmer line feed error"),
    -106: ("TE001", "Trimmer lock loose"),
}
RECHARGE_ERRORS = {
    -2: ("", "Server error"), -3: ("", "Direction uninitialized"), -4: ("", "Docking station uninitialized"),
    -5: ("REC005", "Recharge failed"), -6: ("", "Failed to park"), -8: ("", "Docking connection failed"),
    -9: ("", "Stuck"), -20: ("", "Outside mapped area"), -25: ("", "No throw or blow direction set"),
    # app 3.19.10: these show the planning code's text
    **{c: PLAN_ERRORS[c] for c in (-10, -11, -12, -21, -22, -23, -24, -26, -30, -31, -40, -41, -44, -101, -102)},
    -48: ("", "Charging failed: obstacle on the way back"),
}
# 6 is the app's "track slippage"; 8 and 11 to 17 are named from the app's pause dialogs (app 3.19.10).
PAUSE_REASONS = {1: "paused", 2: "charging mid-plan", 3: "power restart", 4: "emergency stop", 5: "bumper",
                 6: "track slippage", 7: "fault", 8: "chute blocked", 9: "rain", 11: "linear actuator reset failed",
                 12: "pathway blocked, back at the dock", 14: "trimmer lock loose", 15: "trimmer line feed error",
                 13: "waypoint navigation", 16: "trimmer cable loose", 17: "trimmer angle limit"}
# StateMSG.charging_status values the official app shows a message for (app 3.19.10, a static read,
# docs/dev/robot-states.md), each as a short label and what it means (for a tooltip, an event or a notification). The
# other values have no documented meaning here, so they get no label.
CHARGING_STATUS = {3: ("Charging failed", "put Yarbo at the centre of the dock"),
                   4: ("No-charging period", "inside a scheduled period in which the robot does not charge"),
                   5: ("Charging delayed", "the battery is overheating")}
# The emergency stop, BodyMsg.body_stop_button_state (app 3.20.2, a static read, docs/dev/robot-states.md): 0 off,
# 1 the stop button on the robot is pressed, 3 a software lock, which the app unlocks when a person asks. Any other
# value, or none, is not known: never "off". The panel only shows it; it has no way to send the unlock (#236).
STOP_BUTTON_PATH = "BodyMsg.body_stop_button_state"
STOP_BUTTON = {0: "off", 1: "pressed", 3: "locked"}
STOP_BUTTON_FIX = {1: "pull the stop button on the robot back up",
                   3: "check around the robot, then unlock it in the Yarbo app"}

# Map drift (ADR 0027, [static read] app 3.20.2): the app warns "Map drift detected" when bit 53 of `bds`, the
# robot's compact status word, is 1. `bds` is a top-level key of DeviceMSG, and only some messages carry it, so the
# recorder keeps the last value that came. The panel never sends the correction (`correct_map`).
DRIFT_KEY, DRIFT_BIT = "bds", 53
_NO_BDS = object()


def map_drift(snap: dict):
    """True or False from this message's `bds` bit 53; None when it carries a `bds` that is not a whole number (no
    value, never "no drift"); _NO_BDS when the message has no `bds` at all (it says nothing)."""
    if not isinstance(snap, dict) or DRIFT_KEY not in snap:
        return _NO_BDS
    word = snap[DRIFT_KEY]
    if isinstance(word, str) and word.strip().isdigit():       # a word this wide may come as text
        word = int(word.strip())
    word = whole_number(word) if not isinstance(word, int) or isinstance(word, bool) else word
    if word is None or word < 0:
        return None
    return bool((word >> DRIFT_BIT) & 1)


# The robot's own settings as it reports them (docs/dev/protocol.md → Device settings; a static read of app 3.20.2):
# name -> (where, in the order looked at, and the type the app reads it as). Sentry Mode comes in StateMSG and at the
# top of DeviceMSG. A message without the key says nothing about it; a value of another type is no value (unknown,
# never off).
DEVICE_SETTINGS = {
    "sentry": (("StateMSG.sentry_mode_status", "sentry_mode_status"), "bool"),
    "child_lock": (("StateMSG.child_lock_status",), "bool"),
    "person_detect": (("StateMSG.person_detect_status",), "int"),      # 1 on, 0 off
    "enable_sound": (("StateMSG.enable_sound",), "bool"),
    "volume": (("StateMSG.volume",), "fraction"),                        # 0.0 to 1.0
    "voice_locale": (("StateMSG.voice_locale",), "str"),
    # The trimmer module fitted and talking: 1 ([static read] app 3.20.2, the app's running status; that it comes in
    # RunningStatusMSG is **inferred** from the app's name for it). Never reported reads as unknown, so the trimmer's
    # settings stay shut (app/headprefs.py).
    "trimmer_comm": (("RunningStatusMSG.trimmer_comm_status",), "int"),
}


def device_value(kind: str, value):
    """A reported device setting as the type the app reads it as, or None when it is not one."""
    if kind == "bool":
        return value if isinstance(value, bool) else None
    if kind == "int":
        return whole_number(value)
    if kind == "fraction":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        return float(value) if 0 <= value <= 1 else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def device_settings(snap: dict) -> dict:
    """{name: value or None} for each device setting this message carries (DEVICE_SETTINGS); a setting it leaves out
    is left out here too."""
    out = {}
    for name, (paths, kind) in DEVICE_SETTINGS.items():
        for p in paths:
            found = _find(snap, p.split("."))
            if found is not _MISSING:
                out[name] = device_value(kind, found)
                break
    return out


def whole_number(value) -> int | None:
    """A finite whole number as an int, else None: the robot's JSON can carry NaN or Infinity (json.loads takes
    them), and int() of those raises; 3.9 is not 3; a bool is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (not math.isfinite(value) or value != int(value)):
        return None
    return int(value)


def charging_status(code) -> tuple[str, str] | None:
    """(label, meaning) for charging_status 3, 4 or 5; None for any other value or none."""
    code = whole_number(code)
    return None if code is None else CHARGING_STATUS.get(code)


def stop_button(code) -> str:
    """"off", "pressed", "locked" or "unknown" for body_stop_button_state (None: no report)."""
    code = whole_number(code)
    return "unknown" if code is None else STOP_BUTTON.get(code, "unknown")


def code_label(table: dict, code) -> str | None:
    if not isinstance(code, (int, float)) or code >= 0:
        return None
    wp, text = table.get(int(code), ("", f"error {int(code)}"))
    return f"{wp} {text}".strip()


# Plan-status and recharge strings the official HA integration knows (its enum options), as a starting dictionary.
STATUS_DICTIONARY = {
    "WP002": ("Create plan history failed", "Retry; check the robot's storage"),
    "WP003": ("Plan not found", "Refresh plans and pick the plan again"),
    "WP004": ("Failed to read plan", "Retry; re-save the plan in the app"),
    "WP005": ("Failed to calculate route", "Check the area boundary and no-go zones"),
    "WP006": ("Outside mapped area", "Drive the robot back inside the map"),
    "WP007": ("Area data error", "Re-save the area"),
    "WP008": ("Route data error", "Retry; re-save the plan"),
    "WP012": ("Module position failure", "Check the head is seated"),
    "WP013": ("Location data exception", "Check RTK and the base station"),
    "WP014": ("Docking station exception", "Check the dock and its approach"),
    "WP016": ("Unable to navigate obstacle", "Clear the obstacle"),
    "WP017": ("Exceeded boundary", "Check the boundary near the last position"),
    "WP025": ("Out of boundary", "Drive the robot back inside"),
    "REC005": ("Recharge failed", "Check the dock approach path"),
}

FIRMWARE = {
    "body": "BodyVersionMsg.body_fw_version",
    "head": "HeadAndVersionCheck.head_firmware_version",
    "chassis": "chassis_version_msg.firmware_version",
    "data_center": "dc_version",
    "ble": "ble_version",
}

# HeadMsg.head_type values and their names (app/heads.py has the sources).
HEAD_TYPES = {h.id: h.name for h in heads.HEADS}

# RTKMSG.status follows NMEA GGA fix quality.
RTK_LABELS = {0: "no fix", 1: "single point", 2: "DGPS", 4: "RTK fixed", 5: "RTK float", 6: "dead reckoning"}


_MISSING = object()


def _find(cur, parts):
    """Walk `parts` down nested dicts. A key may also be a flat dotted string: the robot's system_info sends
    "cpu.Usage" as one key, not {"cpu": {"Usage": ...}}, so every way of joining the next parts is tried."""
    if not parts:
        return cur
    if not isinstance(cur, dict):
        return _MISSING
    for i in range(1, len(parts) + 1):
        key = ".".join(parts[:i])
        if key in cur:
            found = _find(cur[key], parts[i:])
            if found is not _MISSING:
                return found
    return _MISSING


def get(d, path: str, default=None):
    found = _find(d, path.split("."))
    return default if found is _MISSING else found


def _number(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        # e.g. "44.384000 °C"
        try:
            return float(value.split()[0])
        except (ValueError, IndexError):
            return None
    return None


# A boolean is a flag for the state fields but never a reading for these, so it is left out, not turned into 1.
MEASURED = ("cpu_usage", "mem_available_kb", "mem_free_kb", "mem_cached_kb", "disk_available_b", "disk_used_b")


def extract(snapshot: dict) -> dict:
    out = {col: _number(get(snapshot, path)) for col, path in FIELDS.items()}
    for col in MEASURED:
        if isinstance(get(snapshot, FIELDS[col]), bool):
            out[col] = None
    if out.get("odom_ts") is not None and out["odom_ts"] > 1e11:    # milliseconds, as CombinedOdom sends it
        out["odom_ts"] = out["odom_ts"] / 1000
    temps = [_number(get(snapshot, f"BatteryMSG.temperature{i}")) for i in range(1, 7)]
    out["cell_temps"] = [t for t in temps if t is not None]
    out["cell_temp_max"] = max(out["cell_temps"]) if out["cell_temps"] else None
    return out


def firmware(snapshot: dict) -> dict:
    out = {}
    for name, path in FIRMWARE.items():
        value = get(snapshot, path)
        if isinstance(value, str) and value.strip():
            out[name] = value.strip()
    cams = get(snapshot, "camera_state") or {}
    versions = sorted({v for k, v in cams.items() if k.endswith("_version") and isinstance(v, str) and v})
    if versions:
        out["cameras"] = ", ".join(versions)
    return out


def head_label(head_type) -> str:
    if head_type is None:
        return "unknown"
    return HEAD_TYPES.get(int(head_type), f"type {int(head_type)}")


# What a head does, in the panel's words (#134): the one place the verb and the noun are chosen for the state label,
# the alerts and the events. web/app.js HEAD_WORDS is the same table for the pages; tests/test_head_words.py keeps
# the two equal. A mower mows and the snow blower clears; any other head, no head, and a head not heard yet or not
# known get words that are true of every job.
MOWER_HEADS = heads.ids(group="mower")              # Mower, Mower Pro, Lawn Mini
SNOW_HEADS = heads.ids(group="snow")                # Snow Blower
HEAD_WORDS = {
    "mower": {"doing": "mowing", "done": "mowed", "run": "mow", "runs": "mows"},
    "snow": {"doing": "clearing", "done": "cleared", "run": "snow run", "runs": "snow runs"},
    "other": {"doing": "working", "done": "covered", "run": "run", "runs": "runs"},
}


def head_kind(head_type) -> str:
    """"mower", "snow" or "other": the head as the wording sees it. Anything but a whole number is "other"."""
    if type(head_type) is not int:
        return "other"
    return "mower" if head_type in MOWER_HEADS else "snow" if head_type in SNOW_HEADS else "other"


def head_words(head_type) -> dict:
    """{doing, done, run, runs} for the head: "mowing", "mowed", "mow", "mows" for a mower."""
    return HEAD_WORDS[head_kind(head_type)]


def heading_deg(phi) -> float | None:
    """The robot's heading as a compass bearing (degrees clockwise from north) from CombinedOdom.phi: radians, the
    direction of travel in the robot's x/y frame, where x points west and y north (checked against a recorded mow:
    phi matched the driven direction, and x/lon correlate -1, y/lat +1)."""
    if isinstance(phi, bool) or not isinstance(phi, (int, float)) or not math.isfinite(phi):
        return None                     # math.cos raises on infinity, and NaN would go out as a bare NaN (#177)
    return round(math.degrees(math.atan2(-math.cos(phi), math.sin(phi))), 1) % 360.0      # round first: north is 0, not 360


def rtk_label(status) -> str:
    if status is None:
        return "unknown"
    return RTK_LABELS.get(int(status), f"status {int(status)}")


def deep_merge(base: dict, update: dict) -> dict:
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base
