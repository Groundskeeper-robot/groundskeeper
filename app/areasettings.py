"""An area's mowing settings: read_mower_area_params {id} / save_mower_area_params (2026-10-08).

Captured from the Yarbo app (docs/dev/map-writes.md, capture 2026-10-07): the save carries the
full record as a read returns it, minus clean_times_dis, current_blade_height and move2area_offset_count, with
mapping_module_type: null; the app then saves the area itself, unchanged (save_clean_area), and uploads the cloud copy.
An area whose settings were never saved reads back with id 0: the robot's defaults.

Editable here: fields whose meaning and unit were matched to the app, by a capture of the app's saves or by a static
read of the app (docs/dev/map-writes.md, marked there). The rest are shown read-only. Mowing height uses the app's
table for the mower head (the Mower Pro's or the other mowers'), worked out from the head on the robot or, with
another head on, the last mower head the panel saw; with neither, it stays read-only.

A write reads the settings fresh, saves the full record with the changes, saves the area unchanged as the app does,
reads the settings back and compares every field; if the robot kept something else, the previous settings go back.
The pathway links are checked after the area save (the robot re-links pathways on every area save)."""
import copy
import time

import copy as _copy

from . import geo
from .mapstudio import AVOIDANCE_OPTIONS
from .backups import PARAMS_DROP, params_payload
from .mapwrite import AREA_KEYS, AREA_SAVE, WriteRefused, _same, link_problems

READ, SAVE = "read_mower_area_params", "save_mower_area_params"
PASS_KEYS = {"blade_height", "blade_speed", "land_push_pod_place", "plan_speed", "route_angle", "route_dis", "turn_type"}
# Every key a read returns on this robot (2026-10-08, firmware body 3.2.35). A read with others is refused: a save
# built from it could reset what this panel does not know about.
READ_KEYS = {"auto_step_angle", "avoidance_level", "buffer_dis", "clean_times", "clean_times_dis", "contract_dis",
             "current_blade_height", "current_index", "double_clean_params", "edge_area_first", "edge_bypass_sw",
             "edge_circles", "edge_direction_mode", "en_trimmer", "enable_clean_times_dis", "enable_explore",
             "first_clean_params", "gap", "id", "m1pro_sensor_switch", "move2area_max_offset", "move2area_offset_count",
             "move2area_offset_enable", "move2area_step_offset", "mower_ngz_edge_sw", "mower_target_height_count",
             "ngz_expand_dis", "parallel_angle_max", "parallel_angle_min", "parallel_offset_mode", "route_order",
             "sensor_switch", "side_enable"}
INCH = 0.0254
_IN = {"unit": "in", "per": INCH, "step": 1, "adv_step": 0.1, "digits": 1}     # stored in metres, shown in inches
# The app's five speed levels (Yarbo forum, "Settings to improve mowing efficiency": Slowest to Fastest). 0.5 m/s is the
# robot's default and 0.7 m/s is what the app wrote for All Yard; the levels between are the even steps.
SPEED_LEVELS = [[0.3, "Slowest"], [0.4, "Slow"], [0.5, "Medium"], [0.6, "Fast"], [0.7, "Fastest"]]

# The settings in the app's own sections, order and words (screenshots of the app's All Yard, 2026-10-08, read
# against the robot's record of All Yard at the same time; nothing was saved in between). "control" says how the app
# shows it; an option whose robot value is not matched yet is listed with value None and cannot be chosen; a "pending"
# row names an app setting whose robot field is not identified yet. Section "Not in the app": the robot's other values.
# "fine": the panel's finer steps, shown with Fine control on.
AREA_FIELDS = [
    {"key": "first_clean_params.plan_speed", "section": "Area settings", "label": "Moving speed", "control": "levels",
     "type": "number", "unit": "m/s", "min": 0.1, "max": 0.7, "step": 0.05, "fine": 0.01, "levels": SPEED_LEVELS,
     "editable": True, "help": "Fastest is 0.7 m/s (All Yard); the other levels are the even steps down to 0.3. Fine "
                               "control sets any speed up to the robot's 0.7 m/s."},
    {"key": "avoidance_level", "section": "Area settings", "label": "Obstacle avoidance mode", "control": "choice",
     "type": "number", "options": AVOIDANCE_OPTIONS, "strict": True, "editable": True,
     "help": "How the robot handles an obstacle its cameras see: Moderate bypass (1) goes round it, Sensitive bypass (0) "
             "keeps further off, Gentle contact (2) may touch it. The robot's sensor bits for the area change with it, "
             "as the app's do."},
    {"key": None, "section": "Area settings", "label": "Boundary obstacle avoidance", "control": "pending",
     "help": "A switch in the app (off on All Yard); which robot field it sets is not settled yet (the edge sensor bits "
             "read Moderate on that area while the app showed it off)."},
    {"key": "first_clean_params.blade_height", "section": "Area settings", "label": "Mowing height", "control": "table",
     "type": "number", "editable": False, "known": {"0": "all the way up, 4.0 in", "25": "3.3 in"},
     "help": "The deck's lift position, in the app's 0.1 in steps for this mower head. Yarbo advises not cutting below "
             "2.7 in. Changing it switches Target height off, as the app does."},
    {"key": "current_index", "section": "Area settings", "label": "Target height", "control": "choice", "type": "number",
     "options": [[1, "On"], [0, "Off"]], "strict": True, "editable": True,
     "help": "Starts at 4 in and steps down to the mowing height over 5 mows, as the app describes it."},
    {"key": None, "section": "Area settings", "label": "Route pattern", "control": "pending", "pending": "set in the app",
     "options": [[None, "Parallel"], [None, "Spiral"], [None, "Checkerboard"], [None, "Diamond"], [None, "Adaptive"]],
     "help": "Set in the Yarbo app for now: the pattern lives on the area's own record (algorithm_type), with the "
             "direction step and offset mode here."},
    {"key": "first_clean_params.route_angle", "section": "Area settings", "label": "Route angle", "control": "stepper",
     "type": "number", "unit": "°", "min": 0, "max": 179, "step": 1, "integer": True, "editable": True,
     "help": "The direction of the mowing lines."},
    # the app's Advanced Settings
    {"key": "edge_direction_mode", "section": "Advanced settings", "label": "Perimeter direction", "control": "choice",
     "type": "number", "options": [[0, "Follow original path"], [1, "Counterclockwise"], [2, "Clockwise"]],
     "strict": True, "editable": True,
     "help": "Which way the boundary laps go. The app sets Counterclockwise when a trimmer is fitted."},
    {"key": "first_clean_params.turn_type", "section": "Advanced settings", "label": "Turning mode", "control": "choice",
     "type": "number", "options": [[1, "Smart Turn"], [2, "U-Turn"], [0, "Zero Turn"], [3, "Curve Turn"]],
     "strict": True, "editable": True,
     "help": "Smart Turn, the app's three-point turn, is gentlest and slowest; U-Turn is wide and quicker; Zero Turn "
             "turns on the spot (quickest, hardest on grass); Curve Turn turns in an arc."},
    {"key": "gap", "section": "Advanced settings", "label": "Overlap", "control": "choice", "type": "number",
     "options": [[0.5, "0 in"], [0.4, "4 in"], [0.3, "8 in"]], "strict": True, "editable": True,
     "help": "The robot stores the spacing between lines: 0.5 m less the overlap (8 in = 0.30 m on All Yard, 4 in = the "
             "0.40 m default)."},
    {"key": "move2area_offset_enable", "section": "Advanced settings", "label": "Transit path offset", "control": "bool",
     "type": "bool", "editable": True,
     "help": "Spreads the robot's trips across parallel tracks to prevent ruts."},
    {"key": "move2area_max_offset", "section": "Advanced settings", "label": "Range offset", "control": "slider",
     "type": "number", "unit": "m", "show": {**_IN, "step": 1}, "min": 0, "max": 2.0, "editable": True,
     "help": "How far the tracks spread (the app: 0-78.7 in)."},
    {"key": "move2area_step_offset", "section": "Advanced settings", "label": "Step offset", "control": "slider",
     "type": "number", "unit": "m", "show": {**_IN, "step": 0.1}, "min": 0.1, "max": 0.5, "editable": True,
     "help": "How far each trip shifts (the app: 3.9-19.7 in)."},
    {"key": "first_clean_params.land_push_pod_place", "section": "Advanced settings", "label": "Module gap",
     "control": "choice", "type": "number", "options": [[50, "Loose"], [30, "Medium"], [10, "Tight"]], "strict": True,
     "editable": True, "help": "The mowing module's clearance: Loose clogs less; the cutting height differs slightly."},
    {"key": "edge_area_first", "section": "Advanced settings", "label": "Mowing order", "control": "choice", "type": "bool",
     "options": [[True, "Boundary, then area"], [False, "Area, then boundary"]], "editable": True,
     "help": "Boundary laps before the area, or after it (recorded 2026-10-08)."},
    {"key": "mower_ngz_edge_sw", "section": "Advanced settings", "label": "No-go zone edges", "control": "bool",
     "type": "bool", "editable": True, "help": "When on, the robot mows along the no-go zones' edges; off skips them."},
    {"key": "route_order", "section": "Advanced settings", "label": "Edges order", "control": "choice", "type": "number",
     "options": [[0, "Perimeter first"], [1, "NGZ edge first"]], "strict": True, "editable": True,
     "help": "Which edge laps go first: the perimeter's or the no-go zones' (recorded 2026-10-08)."},
    {"key": "side_enable", "section": "Advanced settings", "label": "Perimeter mowing", "control": "bool", "type": "bool",
     "editable": True, "help": "Mow laps around the boundary (the app's switch for the laps below)."},
    {"key": "edge_circles", "section": "Advanced settings", "label": "Perimeter mowing laps", "control": "choice",
     "type": "number", "options": [[2, "2"], [3, "3"], [4, "4"]], "min": 0, "max": 6, "integer": True, "editable": True,
     "help": "Laps around the boundary (the app offers 2, 3 or 4; Fine control 0-6)."},
    {"key": "contract_dis", "section": "Advanced settings", "label": "Perimeter buffer", "control": "slider", "type": "number",
     "unit": "m", "show": _IN, "min": 0, "max": 0.4064, "editable": True,
     "help": "The safety distance from the outer boundary (the app: 0-16 in)."},
    {"key": "ngz_expand_dis", "section": "Advanced settings", "label": "NGZ buffer", "control": "slider", "type": "number",
     "unit": "m", "show": _IN, "min": 0, "max": 0.4064, "editable": True,
     "help": "The safety distance from no-go zones inside the area (the app: 0-16 in)."},
    {"key": "buffer_dis", "section": "Advanced settings", "label": "Extend area boundary", "control": "slider",
     "type": "number", "unit": "m", "show": {"unit": "ft", "per": 0.3048, "step": 0.1, "fine": 0.1, "digits": 1},
     "min": 0, "max": 1.0, "editable": True,
     "help": "Lets turns go past the boundary while the mowing path stays the same (the app: 0-3.3 ft; recorded 2026-10-08)."},
    # the robot's own values the app does not show
    {"key": "first_clean_params.blade_speed", "section": "Not in the app", "label": "Blade speed", "control": "number",
     "type": "number", "unit": "%", "min": 50, "max": 100, "step": 1, "integer": True, "editable": True,
     "help": "The blade motors' speed (80 % by default; they ran at 80 on the 10-05 mow)."},
    {"key": "en_trimmer", "section": "Not in the app", "label": "Trimmer", "control": "bool", "type": "bool", "editable": True,
     "help": "The trimmer switch in the robot's record (on everywhere)."},
    {"key": "auto_step_angle", "section": "Not in the app", "label": "Direction step", "control": "value", "type": "number",
     "unit": "°", "editable": False, "help": "Part of the route pattern: 90 for Checkerboard, 60 for Diamond."},
    {"key": "parallel_offset_mode", "section": "Not in the app", "label": "Parallel offset mode", "control": "value",
     "type": "number", "editable": False, "help": "Part of the route pattern: 2 for Checkerboard and Diamond."},
    {"key": "m1pro_sensor_switch", "section": "Not in the app", "label": "Sensor switches", "control": "value",
     "type": "number", "editable": False, "help": "Bit flags for the Mower Pro: area and boundary ultrasonic and vision "
                                                  "levels. Obstacle avoidance mode sets the area vision bits."},
    {"key": "sensor_switch", "section": "Not in the app", "label": "Sensor switches (other mowers)", "control": "value",
     "type": "number", "editable": False, "help": "The same bits for the other mowers, kept in step the same way."},
    {"key": "enable_clean_times_dis", "section": "Not in the app", "label": "Path offset", "control": "value",
     "type": "bool", "editable": False, "help": "The app's Path Offset switch, which shifts the second pass; this panel "
                                                "doesn't change it."},
    {"key": "mower_target_height_count", "section": "Not in the app", "label": "Target height mows", "control": "value",
     "type": "number", "editable": False, "help": "Kept by the robot (5 by default); probably its count for Target height."},
    {"key": "clean_times", "section": "Not in the app", "label": "Passes", "control": "value", "type": "number",
     "editable": False, "help": "1 everywhere."},
    {"key": "double_clean_params.route_angle", "section": "Not in the app", "label": "Second pass angle", "control": "value",
     "type": "number", "unit": "°", "editable": False, "help": "90 everywhere."},
]
# The app's mowing-height tables: lift position -> inches, one per mower head, 0.1 in steps ([static read] app 3.19.10;
# the app picks the Mower Pro's when the head on the robot is the Mower Pro, head_type 5, and the other otherwise).
# 100 is the lowest cut and 0 the highest. The captured 25 = 3.3 in is on the Mower Pro's.
PRO_HEIGHTS = dict(zip([100, 97, 94, 91, 88, 85, 82, 79, 76, 73, 70, 67, 64, 61, 58, 55, 52, 49, 46, 43, 40, 37, 34, 31,
                        28, 25, 22, 19, 14, 10, 6, 3, 0], [round(0.8 + i / 10, 1) for i in range(33)]))
MOWER_HEIGHTS = dict(zip([100, 95, 92, 88, 85, 81, 78, 74, 70, 67, 63, 60, 56, 53, 49, 45, 42, 38, 35, 31, 28, 24, 20, 17,
                          13, 10, 6, 3, 0], [round(1.2 + i / 10, 1) for i in range(29)]))
MOWER_PRO, MOWER = 5, 3                         # HeadMsg.head_type
LOW_CUT_IN = 2.7                                # the app warns below this


def height_table(head) -> dict | None:
    """{lift position: inches} for a mower head, or None for any other head (or none known)."""
    return PRO_HEIGHTS if head == MOWER_PRO else MOWER_HEIGHTS if head == MOWER else None


def fields_for(head) -> list:
    """AREA_FIELDS with mowing height filled in for this mower head (with_heights)."""
    return with_heights(AREA_FIELDS, "first_clean_params.blade_height", head)


def with_heights(fields: list, key: str, head) -> list:
    """The fields with the blade height (key) filled in for this mower head: its table as the choices, editable.
    Without a known mower head it stays read-only. A pathway uses the same table as an area ([static read])."""
    table = height_table(head)
    out = []
    for f in fields:
        if f.get("key") == key and table:
            name = "Mower Pro" if head == MOWER_PRO else "mower"
            f = {**f, "editable": True, "strict": True, "head": name, "low_below": LOW_CUT_IN,
                 "options": [[pos, f"{inch:.1f} in"] for pos, inch in sorted(table.items(), key=lambda x: x[1])],
                 "help": f"{f['help']} Heights from the app's table for the {name}."}
        out.append(f)
    return out


# avoidance_level -> the vision level in bits 2-3 of the sensor switches (1 Gentle, 2 Moderate, 3 Sensitive), from the
# app's level -> sensor_switch tables ([static read] app 3.19.10). Only those two bits change; the rest stay as read.
VISION_CODE = {0: 3, 1: 2, 2: 1}
SENSOR_KEYS = ("sensor_switch", "m1pro_sensor_switch")


def avoidance_lock(current: dict) -> str | None:
    """Why the avoidance mode can't be changed here: the sensor bits don't match the level as the app pairs them."""
    lv = current.get("avoidance_level")
    if lv not in VISION_CODE:
        return f"the robot's avoidance level ({lv}) is not one the app offers; change it in the app"
    for k in SENSOR_KEYS:
        v = current.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or (v >> 2) & 3 != VISION_CODE[lv]:
            return f"the robot's {k} ({v}) doesn't match its avoidance level as the app pairs them; change it in the app"
    return None


EDITABLE = {f["key"]: f for f in AREA_FIELDS if f.get("editable")}
LABELS = {f["key"]: f["label"] for f in AREA_FIELDS if f.get("key")}
AREA_LABELS = {1: "Snow Blower", 2: "Blower", 3: "Lawn Mower", 4: "SAM"}     # the area record's labels, in the app's order
MOWER_LABEL = 3


def other_head_block(labels) -> str | None:
    """Why the mower's settings must not be saved to this area, or None (ADR 0009, #128). An area labelled only for
    other heads (a snow blower's driveway) keeps its settings in a record that is not captured yet, so the mower's
    would be the wrong ones. No labels at all (new areas, the demo) stays editable: it is not tied to another head.
    Labels that could not be read fail closed."""
    if not isinstance(labels, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in labels):
        return "the robot's record of this area has no labels this panel can read, so it may not be a mowing area"
    if not labels or MOWER_LABEL in labels:
        return None
    names = ", ".join(AREA_LABELS.get(x, f"label {x}") for x in labels)
    return f"this area is labelled {names}, not Lawn Mower, and these are the mower's settings"


def get(rec: dict, key: str):
    for part in key.split("."):
        rec = rec.get(part) if isinstance(rec, dict) else None
    return rec


def _put(rec: dict, key: str, value) -> None:
    *path, last = key.split(".")
    for part in path:
        rec = rec[part]
    rec[last] = value


def flat(rec: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in rec.items():
        if isinstance(v, dict) and k in ("first_clean_params", "double_clean_params"):
            out.update(flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def read_problem(rec: dict) -> str | None:
    """A read the editor cannot safely build a full save from (missing or unknown fields)."""
    missing, extra = sorted(READ_KEYS - set(rec)), sorted(set(rec) - READ_KEYS)
    for name in ("first_clean_params", "double_clean_params"):
        sub = rec.get(name)
        if isinstance(sub, dict):
            missing += [f"{name}.{k}" for k in sorted(PASS_KEYS - set(sub))]
            extra += [f"{name}.{k}" for k in sorted(set(sub) - PASS_KEYS)]
        elif name in rec:
            missing.append(f"{name} (not a record)")
    if missing:
        return f"the robot's settings lack {', '.join(missing)}"
    if extra:
        return f"the robot reports fields this panel does not know ({', '.join(extra)}); a save could reset them"
    return None


def payload(current: dict, changes: dict, aid: int, head=None, keep: dict | None = None) -> dict:
    """The save: everything as the robot has it now, plus the checked changes. ValueError for an unknown or read-only
    field, a bad value, or a read that cannot be saved back whole. head: the mower head whose height table applies.
    Two changes carry another with them, as in the app: the avoidance mode sets the sensor bits, and a new mowing
    height switches Target height off. keep: {field: value} the panel kept from before its own last save (Undo), whose
    values a choice field takes back even when they are not one of the choices (a height from another head's table)."""
    why = read_problem(current)
    if why:
        raise ValueError(why)
    editable = {f["key"]: f for f in fields_for(head) if f.get("editable")}
    if "avoidance_level" in changes:
        lock = avoidance_lock(current)
        if lock:
            raise ValueError(f"Obstacle avoidance mode: {lock}")
    out = params_payload(current, aid)
    for k, v in changes.items():
        f = editable.get(k)
        if f is None:
            raise ValueError(f"{k} cannot be changed here")
        if f["type"] == "bool":
            if not isinstance(v, bool):
                raise ValueError(f"{f['label']}: true or false")
            _put(out, k, v)
            continue
        if f.get("strict"):                      # only the app's own choices
            allowed = [o[0] for o in f["options"] if o[0] is not None]
            if keep and k in keep and not isinstance(v, bool) and _same(keep[k], v):
                _put(out, k, keep[k])
                continue
            if isinstance(v, bool) or not any(isinstance(v, (int, float)) and abs(v - a) < 1e-6 for a in allowed):
                raise ValueError(f"{f['label']}: one of {', '.join(o[1] for o in f['options'] if o[0] is not None)}")
            _put(out, k, next(a for a in allowed if abs(v - a) < 1e-6))
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not f["min"] <= v <= f["max"]:
            raise ValueError(f"{f['label']}: {f['min']} to {f['max']} {f.get('unit', '')}".rstrip())
        if f.get("integer"):
            if abs(v - round(v)) > 1e-9:
                raise ValueError(f"{f['label']}: a whole number")
            _put(out, k, int(round(v)))
        else:
            _put(out, k, round(float(v), 4))
    if "avoidance_level" in changes:
        code = VISION_CODE[out["avoidance_level"]]
        for k in SENSOR_KEYS:
            out[k] = (out[k] & ~0b1100) | (code << 2)
    if (not _same(get(out, "first_clean_params.blade_height"), get(current, "first_clean_params.blade_height"))
            and "current_index" not in changes):
        out["current_index"] = 0
    return out


def differs(read: dict, want: dict) -> list[str]:
    """The fields of a read that do not match the saved record (computed and save-only keys left out)."""
    a, b = flat(read), flat(want)
    skip = set(PARAMS_DROP) | {"id", "mapping_module_type"}
    return [k for k in sorted(b) if k not in skip and not _same(a.get(k), b.get(k))]


async def read_settings(read, aid: int) -> tuple[dict | None, str | None]:
    """(settings, None) or (None, why); never raises. A reply for another area is refused; id 0 is the defaults."""
    try:
        data = await read(aid)
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    if not isinstance(data, dict):
        return None, "the robot returned no settings"
    if data.get("id") not in (aid, 0):
        return None, f"the reply was for area {data.get('id')}"
    return data, None


def area_record(rec: dict) -> dict:
    return {k: copy.deepcopy(rec[k]) for k in AREA_KEYS if k in rec}


def whole_payload(record: dict, aid: int) -> dict:
    """The save for a whole earlier record (Undo restore): the record as the robot gave it before the restore, under
    this area's id. ValueError when it is not one this panel can save back whole, or is another area's."""
    if not isinstance(record, dict):
        raise ValueError("send the settings record to put back")
    if record.get("id") not in (aid, 0):
        raise ValueError(f"those settings are for area {record.get('id')}")
    why = read_problem(record)
    if why:
        raise ValueError(why)
    return params_payload(record, aid)


async def keep_every_area(writer, read, ids, what: str) -> dict:
    """Every area's settings, read one by one before a settings write (#235) and kept as one local version, so an undo
    has the whole set and not only the area that changed. The robot's read of all areas at once is a debug command
    (app 3.20.2), so the panel reads each area as the app does. An area that can't be read is listed, never a reason
    to stop the write: the area being written is read on its own, and that read must succeed."""
    kept, unread = {}, {}
    for aid in sorted(ids):
        data, err = await read_settings(read, aid)
        if data is None:
            unread[str(aid)] = err
        else:
            kept[str(aid)] = data
    writer.store.save_version("area_params:all", {"at": time.time(), "for": what, "settings": kept, "unread": unread})
    return {"areas": len(kept), "unread": unread}


async def _area_first(writer, aid: int) -> tuple[dict, dict, dict]:
    """(the area's record, every area's record, the map) read under the lock; WriteRefused when the area can't be
    written: no record, or labels for other heads only (ADR 0009, read as they are now)."""
    try:
        records = await writer.read_areas()
        map_before = await writer.read_map()
    except Exception as exc:
        raise WriteRefused(f"could not read the area itself first ({exc})")
    record = records.get(aid)
    if record is None:
        raise WriteRefused("the robot has no record of this area")
    why = other_head_block(record.get("labels"))
    if why:
        raise WriteRefused(why)
    return record, records, map_before


DELETED = "area_deleted:{}"          # a version stored when the panel deletes an area id (app/areadelete.py)


def deleted_after(store, aid, ts: float) -> bool:
    """True when area id `aid` was deleted by the panel after `ts`: a copy kept before that is for an area that is gone,
    and the robot may have given its id to something else since (ADR 0021)."""
    return any(v["fetched"] > ts for v in store.versions_like(DELETED.format(aid)))


def _for_a_deleted_area(v: dict) -> bool:
    _, _, tail = v["kind"].partition("area_params:")
    return tail.isdigit() and deleted_after(v["store"], int(tail), v["fetched"])


def kept_values(store, kind: str, vid) -> dict:
    """{field: value} of the settings the panel kept just before one of its own saves (version vid of this kind), for
    Undo: a choice field may go back to its earlier value even when that is not one of today's choices. ValueError
    when there is no such copy."""
    v = store.version(vid) if isinstance(vid, int) and not isinstance(vid, bool) else None
    if not v or v["kind"] != kind or not isinstance(v["json"], dict):
        raise ValueError("no settings kept from before that save")
    if _for_a_deleted_area({**v, "store": store}):
        raise ValueError("that area was deleted since; its kept settings are not sent to whatever has its id now")
    j = v["json"]
    return flat(j["settings"] if kind.startswith("area_params:") else j)


def kept_before_restore(store, aid: int, vid) -> dict:
    """The settings the panel kept just before a Restore defaults of this area (version vid), for Undo restore. The
    record comes only from the panel's own copy of the robot's read, never from the browser. ValueError otherwise."""
    v = store.version(vid) if isinstance(vid, int) and not isinstance(vid, bool) else None
    if not v or v["kind"] != f"area_params:{aid}" or not (v["json"] or {}).get("before_restore"):
        raise ValueError("no settings kept from before a restore of this area")
    if deleted_after(store, aid, v["fetched"]):
        raise ValueError("that area was deleted since; its kept settings are not sent to whatever has its id now")
    return v["json"]["settings"]


async def write(writer, aid: int, changes: dict | None, read, gps_ref, check=None, put_back=None,
                head=None, undo=None) -> dict:
    """read: async (area id) -> settings dict (serialised by the recorder). changes: {field: value} for the editable
    fields; or put_back: the id of the copy the panel kept before a Restore defaults (Undo restore), saved whole, and
    only while the area is still on the robot's defaults. undo: the id of the copy kept before the save being undone
    (its values may be off today's height table). Raises WriteRefused before anything is sent, ValueError for
    bad input; after the first send it returns what happened."""
    async with writer.lock:
        why = check() if check else None
        if why:
            raise WriteRefused(why)
        before, err = await read_settings(read, aid)
        if before is None:
            raise WriteRefused(f"could not read the area's settings first ({err})")
        if put_back is not None:
            record = kept_before_restore(writer.store, aid, put_back)
            if before.get("id") != 0:
                raise WriteRefused("the area's settings changed after the restore; nothing was put back")
            new = whole_payload(record, aid)
            changes = {k: get(new, k) for k in differs(before, new)}
            if not changes and before.get("id") == 0:          # the defaults' values, but saved as the area's own
                changes = {"id": aid}
            if not changes:
                return {"ok": True, "unchanged": True, "before": before, "after": before}
        else:
            keep = kept_values(writer.store, f"area_params:{aid}", undo) if undo is not None else None
            new = payload(before, changes, aid, head, keep)
            if not any(not _same(get(new, k), get(before, k)) for k in changes):
                return {"ok": True, "unchanged": True, "before": before, "after": before}
        area_rec, records, map_before = await _area_first(writer, aid)
        record = area_rec
        changed = differs(before, new)               # with what a change carries (sensor bits, Target height)
        what = ", ".join(f"{k} {get(before, k)} -> {get(new, k)}" for k in changed) or f"id {before.get('id')} -> {aid}"
        writer.store.save_version(f"area_params:{aid}", {"at": time.time(), "settings": before})   # kept before any send
        undo_id = writer.store.versions_like(f"area_params:{aid}")[0]["id"]          # Undo of this save sends it
        kept = await keep_every_area(writer, read, records, f"area {aid}: {what}")
        bk = await writer.backup_first(f"area {aid}", SAVE)
        sent = await writer._send(SAVE, new)
        if not sent["sent"]:
            writer.store.event("area_settings_failed", f"area {aid}: not sent ({sent.get('error')})")
            return {"ok": False, "error": f"not sent ({sent.get('error')})", "before": before, "robot_backup": bk}
        area = await writer._send(AREA_SAVE, area_record(record))          # as the app does after a settings save
        def mismatch(rec: dict) -> list[str]:
            # Undo restore must leave the defaults (id 0) even where the kept values equal them
            return differs(rec, new) + (["id"] if put_back is not None and rec.get("id") != aid else [])

        after, err = await read_settings(read, aid)
        if after is not None and not differs(after, before) and mismatch(after):
            again, _ = await read_settings(read, aid)                       # a late reply can hand back the old state
            after = again or after
        problems = []
        try:
            problems = link_problems(map_before, await writer.read_map(), map_before, gps_ref)
        except Exception as exc:
            problems.append(f"could not read the map back to check the pathway links ({exc})")
        note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
        if after is None:
            writer.store.event("area_settings_unverified", f"area {aid}: {what}; sent, but the read-back failed ({err})")
            return {"ok": False, "unverified": True, "before": before, "problems": problems, "robot_backup": bk,
                    "error": f"sent, but could not read it back ({err}); reload to see what the robot has"}
        wrong = mismatch(after)
        if not wrong:
            writer.store.save_version(f"area_params:{aid}", {"at": time.time(), "settings": after})
            writer.store.event("area_settings_written", f"area {aid}: {what}{note}"
                               + ("" if area["ok"] else "; the follow-up area save got no confirmation")
                               + (f"; {'; '.join(problems)}" if problems else ""))
            try:
                await writer._send("upload_cloud_map_backup", {"email": writer.account() or ""})
            except Exception:
                pass
            return {"ok": True, "before": before, "after": after, "problems": problems, "robot_backup": bk,
                    "kept": kept, "changed": changed, "undo": undo_id}
        rollback_ok = await _put_back_before(writer, aid, before, record, read)
        writer.store.event("area_settings_failed", f"area {aid}: read back differs ({', '.join(wrong)}); previous "
                                                   f"settings {'restored' if rollback_ok else 'NOT restored - check the app'}")
        return {"ok": False, "error": f"the robot kept different values for {', '.join(wrong)}", "before": before,
                "after": after, "rollback_ok": rollback_ok, "problems": problems, "robot_backup": bk}


RESTORE = "del_mower_area_params"       # {id}: the app's "restore defaults" for one area [static read, app 3.20.2]


async def _put_back_before(writer, aid: int, before: dict, record: dict, read) -> bool:
    """After a failed write: the area's settings as they were. An area that was on the robot's defaults (id 0) goes back
    to them with the restore, so it doesn't get a record of its own; any other gets its record saved again. True when
    the read-back shows it."""
    if before.get("id") == 0:
        back = await writer._send(RESTORE, {"id": aid}, rollback=True)
        restored, _ = await read_settings(read, aid)
        return bool(back["ok"] and restored is not None and restored.get("id") == 0 and not differs(restored, before))
    old = params_payload(before, aid)
    back = await writer._send(SAVE, old, rollback=True)
    await writer._send(AREA_SAVE, area_record(record), rollback=True)
    restored, _ = await read_settings(read, aid)
    return bool(back["ok"] and restored is not None and not differs(restored, old))


async def restore_defaults(writer, aid: int, read, gps_ref, check=None) -> dict:
    """Put one area's mow settings back to the robot's defaults (#235), as the app's restore does: del_mower_area_params
    {id}. Gated, backed up and read back like a save; every area's settings are kept first, and so is this one's, for
    Put back. Done when the read-back is the robot's defaults (id 0, as for an area whose settings were never saved);
    if the robot kept the area's own settings nothing changed; anything else puts the previous settings back."""
    async with writer.lock:
        why = check() if check else None
        if why:
            raise WriteRefused(why)
        before, err = await read_settings(read, aid)
        if before is None:
            raise WriteRefused(f"could not read the area's settings first ({err})")
        if before.get("id") == 0:
            return {"ok": True, "unchanged": True, "before": before, "after": before}
        why = read_problem(before)
        if why:                                    # Put back could not save this record whole again
            raise WriteRefused(f"{why}; restore its defaults in the app")
        record, records, map_before = await _area_first(writer, aid)
        writer.store.save_version(f"area_params:{aid}", {"at": time.time(), "settings": before, "before_restore": True})
        put_back = writer.store.versions_like(f"area_params:{aid}")[0]["id"]          # Undo restore sends this id
        kept = await keep_every_area(writer, read, records, f"area {aid}: restore the robot's defaults")
        bk = await writer.backup_first(f"area {aid}", RESTORE)
        sent = await writer._send(RESTORE, {"id": aid})
        if not sent["sent"]:
            writer.store.event("area_settings_failed", f"area {aid}: restore defaults not sent ({sent.get('error')})")
            return {"ok": False, "error": f"not sent ({sent.get('error')})", "before": before, "robot_backup": bk}
        note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
        after, err = await read_settings(read, aid)
        if after is not None and after.get("id") != 0 and not differs(after, before):
            again, _ = await read_settings(read, aid)                       # a late reply can hand back the old state
            after = again or after
        if after is None:
            writer.store.event("area_settings_unverified", f"area {aid}: restore defaults sent, but the read-back failed ({err})")
            return {"ok": False, "unverified": True, "before": before, "robot_backup": bk,
                    "error": f"sent, but could not read it back ({err}); reload to see what the robot has"}
        problems = []
        try:
            problems = link_problems(map_before, await writer.read_map(), map_before, gps_ref)
        except Exception as exc:
            problems.append(f"could not read the map back to check the pathway links ({exc})")
        if after.get("id") == 0:                   # one more read: a late reply for another area also says id 0
            again, _ = await read_settings(read, aid)
            if again is not None and again.get("id") != 0 and differs(again, before):
                after = again                      # changed, but not to the defaults: put back below
            elif again is None or again.get("id") != 0:
                writer.store.event("area_settings_unverified", f"area {aid}: restore defaults sent; the read-backs "
                                                               "disagree - check it in the app")
                return {"ok": False, "unverified": True, "before": before, "robot_backup": bk, "put_back": put_back,
                        "error": "sent, but two read-backs disagreed; reload to see what the robot has"}
        if after.get("id") == 0:
            writer.store.save_version(f"area_params:{aid}", {"at": time.time(), "settings": after})
            if sent.get("state") not in (None, 0):  # the robot said no, yet the area reads as its defaults
                err = f"the robot answered the restore with an error (state {sent['state']}{': ' + str(sent['msg']) if sent.get('msg') else ''})"
                writer.store.event("area_settings_unverified", f"area {aid}: {err}, but it reads back as the robot's "
                                                               "defaults - check it in the app")
                return {"ok": False, "unverified": True, "before": before, "after": after, "problems": problems,
                        "robot_backup": bk, "kept": kept, "put_back": put_back,
                        "error": f"{err}, but it reads back as the robot's defaults; check it in the app"}
            writer.store.event("area_settings_restored", f"area {aid}: the robot's defaults{note}"
                               + (f"; {'; '.join(problems)}" if problems else ""))
            return {"ok": True, "before": before, "after": after, "problems": problems, "robot_backup": bk, "kept": kept,
                    "put_back": put_back}
        if not differs(after, before):
            writer.store.event("area_settings_failed", f"area {aid}: restore defaults not applied{note}")
            return {"ok": False, "error": f"the robot kept this area's settings{note}", "before": before,
                    "after": after, "robot_backup": bk}
        rollback_ok = await _put_back_before(writer, aid, before, record, read)   # changed, but not to the defaults
        wrong = differs(after, before)
        writer.store.event("area_settings_failed", f"area {aid}: restore defaults read back as neither ({', '.join(wrong)}); "
                                                   f"previous settings {'restored' if rollback_ok else 'NOT restored - check the app'}")
        return {"ok": False, "error": f"the robot changed {', '.join(wrong)} but did not report its defaults",
                "before": before, "after": after, "rollback_ok": rollback_ok, "problems": problems, "robot_backup": bk}


# -- the route preview (preview_snowbot_area_path) -------------------------------------------------------------------
PREVIEW = "preview_snowbot_area_path"
PREVIEW_KEYS = ("algorithm_type", "id", "leaf_piles", "push_snow_dir", "range", "ref", "slope_degrees", "snowPiles")


def preview_payload(record: dict, outline: list | None = None) -> dict:
    """What the app sends: the area's record (read_all_clean_area), optionally with another outline (a draft's)."""
    out = {k: _copy.deepcopy(record.get(k)) for k in PREVIEW_KEYS}
    if outline is not None:
        out["range"] = _copy.deepcopy(outline)
    return out


def route_summary(data: dict, ref: dict) -> dict:
    """The reply as a GeoJSON line (in the robot's frame around the area's ref), its length and the robot's time."""
    pts = [p for p in data.get("path") or [] if isinstance(p, dict) and "x" in p and "y" in p]
    origin = (float(ref["latitude"]), float(ref["longitude"]))
    length = sum(((b["x"] - a["x"]) ** 2 + (b["y"] - a["y"]) ** 2) ** 0.5 for a, b in zip(pts, pts[1:]))
    return {"route": {"type": "Feature", "properties": {},
                      "geometry": {"type": "LineString", "coordinates": [geo.to_lonlat(origin, p["x"], p["y"]) for p in pts]}},
            "points": len(pts), "length_m": round(length, 1),
            "total_time_s": round(float(data["total_time"]), 1) if isinstance(data.get("total_time"), (int, float)) else None}


# -- what an app session changed (Studio -> More -> Record an app edit) ----------------------------------------------
def settings_changes(entries: list, before: dict, names: dict) -> list:
    """Each settings save the app made, as the fields it changed against the area's previous settings (the read at the
    start of the recording, then each earlier save). before: {area id: settings read}; names: {area id: name}."""
    last = {int(k): flat(v) for k, v in (before or {}).items() if isinstance(v, dict)}
    skip = set(PARAMS_DROP) | {"id", "mapping_module_type"}
    out = []
    for e in entries:
        if e.get("key") != f"app/{SAVE}" or not isinstance(e.get("data"), dict):
            continue
        rec = e["data"]
        aid = rec.get("id")
        new = flat(rec)
        old = last.get(aid)
        changed = [] if old is None else [
            {"key": k, "label": LABELS.get(k), "from": old.get(k), "to": new.get(k)}
            for k in sorted(new) if k not in skip and not _same(old.get(k), new.get(k))]
        out.append({"ts": e.get("ts"), "id": aid, "name": names.get(aid), "changes": changed, "baseline": old is not None})
        last[aid] = new
    return out
