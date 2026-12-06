"""The snow blower's settings for an area, a pathway or a sidewalk: read, and saved from Map Studio's Snow tab (#131).

The official app reads them with `read_area_params {id}`, `read_pathway_params {id}` and `read_sidewalk_params {id}`
and waits 15 s for the `data_feedback` answer (the command table, **[static read]** of Yarbo app 3.19.10). What each
field means and the app's names for its values are the static read of app 3.19.7 in docs/dev/map-writes.md ("Snow
blower area settings"). Replies to `read_area_params` and `read_pathway_params` were captured in #131 (a community
capture of the app on firmware 3.14.11): `data` is the record itself, with its `id`. A later docked capture
(docs/dev/protocol.md) has all three replies: the pathway record is flat, one set of pass settings with no
`heavy_snow_mode`, and the sidewalk's passes have no `heavy_snow_mode` and the sidewalk no `gap` (fields() says how
each is shown). `data` may be a dict, JSON text or wrapped once more.
The panel shows what the app shows, in the app's words, with the stored number beside every name the panel puts on it.

Replies are matched by topic only, so the recorder serialises these reads and drops a late answer to a read that timed
out (Recorder.request_snow_params). An answer must carry the id asked for, or 0, which is the robot's way of saying
"never saved, these are the defaults": the capture in #131 is a read for id 1 answered with id 0.

The saves (`save_area_params`, `save_pathway_params`, `save_sidewalk_params`) send the record the way the app's model
builds it from the read (**[static read]**, Yarbo app 3.20.2; docs/dev/map-writes.md, "Snow blower settings: the
saves"): save_payload(). Only the controls the app's pages have and the static read settled are editable (edit_spec),
each within the app's own range or choices, for the robot's body when app.robotbody knows it. write() follows the
other settings writers: under the writer's lock it asks the gate again, checks the feature is still the snow blower's
on a fresh map, reads the record fresh, refuses a record the robot has never saved (id 0), makes the robot backup,
sends, reads back and compares every field, and puts the previous record back on a mismatch. Replayed on a robot
for an area, a pathway and a sidewalk (docs/dev/map-writes.md)."""
import copy
import time

from .areasettings import SPEED_LEVELS, flat, get
from .codec import decode_any
from .mapwrite import WriteRefused, _same
from .robotbody import ESSENTIAL_CORE, UNIVERSAL_BODY

READS = {"areas": "read_area_params", "pathways": "read_pathway_params", "sidewalks": "read_sidewalk_params"}
NOUN = {"areas": "area", "pathways": "pathway", "sidewalks": "sidewalk"}

MODES = ("Quiet", "Balanced", "Power", "Turbo")
# roller_speed per Auger speed mode, Quiet to Turbo. The first pass depends on the robot's body (app.robotbody, from
# the serial): the app's table for EssentialCore, another for every other body. With the body not known, a stored
# value is named only when one mode, on any of the tables that apply, is within 50 of it.
FIRST_PASS = ((1600, 1700, 1800, 1900), (1250, 1400, 1600, 1800))      # EssentialCore; every other body
SECOND_PASS = ((1300, 1600, 1800, 1900),)                               # any body
NEAR = 50                                                               # the app highlights the mode within 50
# The deflector's degrees: the app shows 71 minus the stored value, or 50 minus it on the body it calls Snow24.
# Snow24 is **inferred** to be EssentialCore and not UniversalBody (docs/dev/map-writes.md); any other body, or none
# known, gets both on the row.
DEFLECTOR = {ESSENTIAL_CORE: 50, UNIVERSAL_BODY: 71}
# Auger minimum height: the app's table, push-rod position -> cm (6.1 cm at 0, about 0.1 cm lower per step, 0 at 64);
# these are the points map-writes.md gives. In between is interpolated, so it is shown as "about".
HEIGHT_POINTS = ((0, 6.1), (10, 5.1), (60, 0.35), (64, 0.0))
GAPS = ((0.6, "0 cm"), (0.45, "15 cm"), (0.3, "30 cm"))                 # gap = 0.6 m less the overlap

PASS_KEYS = ("roller_speed", "pitch_0_angle", "pitch_45_angle", "land_push_pod_place", "plan_speed", "heavy_snow_mode",
             "chute_0_angle", "chute_180_angle", "obs_avoid")
AREA_KEYS = ("gap", "clean_times")


class SnowReadError(Exception):
    """The robot's answer can't be shown: refused, empty, or for another feature."""


def record_of(reply: dict, fid: int) -> dict:
    """The settings record from a data_feedback reply, or SnowReadError with a plain reason."""
    if not isinstance(reply, dict):
        raise SnowReadError("the robot sent no answer")
    if reply.get("state") != 0:
        msg = reply.get("msg")
        raise SnowReadError(f"the robot refused the read (state {reply.get('state')}{f': {msg}' if msg else ''})")
    data = decode_any(reply.get("data"))
    if isinstance(data, dict) and isinstance(data.get("data"), (dict, str)) and "id" not in data:
        data = decode_any(data["data"])                                  # a wrapped record, as some reads answer
    if not isinstance(data, dict):
        raise SnowReadError("the robot's answer has no settings record")
    rid = data.get("id")
    if rid is None:
        raise SnowReadError("the answer carries no id, so it can't be told from another feature's; try again")
    if rid != fid and rid != 0:
        raise SnowReadError(f"the answer was for id {rid}, not {fid}; try again")
    return data


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _tidy(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def mode_name(v, tables) -> str | None:
    """The Auger speed mode for a stored roller_speed: named when one mode, on any of the tables that apply, is within
    50 of it (none, or two different modes, give no name)."""
    if not _num(v):
        return None
    names = {MODES[i] for t in tables for i, x in enumerate(t) if abs(v - x) <= NEAR}
    return names.pop() if len(names) == 1 else None


def height_cm(v) -> float | None:
    if not _num(v) or not HEIGHT_POINTS[0][0] <= v <= HEIGHT_POINTS[-1][0]:
        return None
    for (x0, y0), (x1, y1) in zip(HEIGHT_POINTS, HEIGHT_POINTS[1:]):
        if x0 <= v <= x1:
            return round(y0 + (y1 - y0) * (v - x0) / (x1 - x0), 2)
    return None


def _speed(v) -> str:
    name = next((n for x, n in SPEED_LEVELS if _num(v) and abs(v - x) < 1e-6), None)
    return f"{_tidy(v)} m/s · {name}" if name else f"{_tidy(v)} m/s"


def first_pass(body: str | None) -> tuple:
    """The Auger speed tables for a first pass: the body's own when it is known, both when it isn't."""
    if body is None:
        return FIRST_PASS
    return FIRST_PASS[:1] if body == ESSENTIAL_CORE else FIRST_PASS[1:]


def _shown(key: str, v, tables, body: str | None = None) -> str:
    """The value as the row shows it: the stored number first, then the app's name or the app's formula."""
    if v is None:
        return "—"
    if key == "roller_speed":
        name = mode_name(v, tables)
        return f"{_tidy(v)} · {name}" if name else _tidy(v)
    if key in ("pitch_0_angle", "pitch_45_angle"):
        # the app's degrees, on the row itself (a tooltip can't be read on a touch screen): the body's, or both
        if not _num(v):
            return _tidy(v)
        if body in DEFLECTOR:
            return f"{_tidy(v)} · {_tidy(DEFLECTOR[body] - v)}°"
        return f"{_tidy(v)} · {_tidy(71 - v)}° ({_tidy(50 - v)}° on some robots)"
    if key == "land_push_pod_place":
        cm = height_cm(v)
        return f"{_tidy(v)} (about {cm:g} cm)" if cm is not None else _tidy(v)
    if key == "plan_speed":
        return _speed(v) if _num(v) else _tidy(v)
    if key == "heavy_snow_mode":
        return ("Heavy snow (over 2 in)" if v else "Thin snow (under 2 in)") if v in (0, 1) else _tidy(v)
    if key in ("obs_avoid", "route_offset_enable"):
        return ("on" if v else "off") if v in (0, 1) else _tidy(v)
    if key == "gap":
        overlap = next((o for g, o in GAPS if _num(v) and abs(v - g) < 1e-6), None)
        return overlap or f"gap {_tidy(v)} m"
    if key == "clean_times":
        return {1: "off", 2: "on"}.get(v, _tidy(v)) if _num(v) else _tidy(v)
    if isinstance(v, (dict, list)):
        return "…" if v else "—"
    return _tidy(v)


LABELS = {
    "roller_speed": ("Auger speed mode", "Quiet, Balanced, Power or Turbo. The numbers behind them differ by robot "
                                         "body, which the panel works out from the serial number; when it can't, a "
                                         "mode is named when one mode, on any body's table, is within 50 of the "
                                         "stored value."),
    "pitch_0_angle": ("Deflector angle: upper", "The upper end of the deflector slider (the app's furthest throw)."),
    "pitch_45_angle": ("Deflector angle: lower", "The lower end of the deflector slider."),
    "land_push_pod_place": ("Auger minimum height", "A push-rod position, 10 to 64: a larger number is a lower auger. "
                                                    "The height is the app's table, interpolated."),
    "plan_speed": ("Moving speed", "The app's five levels, Slowest 0.3 to Fastest 0.7 m/s."),
    "heavy_snow_mode": ("Cleaning mode", "Thin snow (under 2 in) or Heavy snow (over 2 in)."),
    "chute_0_angle": ("Chute angle 0", "Not shown by the app's settings page; it sends it back as read (probably "
                                       "degrees)."),
    "chute_180_angle": ("Chute angle 180", "Not shown by the app's settings page; it sends it back as read (probably "
                                           "degrees)."),
    "obs_avoid": ("Obstacle avoidance", "Not shown by the app's area settings page (its sidewalk page is not checked); "
                                        "it sends it back when the robot has it."),
    "gap": ("Overlap", "The app's three overlaps: the robot stores 0.6 m less the overlap."),
    "clean_times": ("Work twice", "A second pass over it, with its own settings."),
    "route_offset_enable": ("Offset", "The second pass shifted by half the line spacing."),
    "tow_length": ("Tow length", "A sidewalk's value; what it sets and its unit are not known."),
    "tow_width": ("Tow width", "A sidewalk's value; what it sets and its unit are not known."),
}
IN_APP_PASS = ("roller_speed", "pitch_0_angle", "pitch_45_angle", "land_push_pod_place", "plan_speed",
               "heavy_snow_mode")
EXTRA_PASS = ("chute_0_angle", "chute_180_angle", "obs_avoid")
# The app's pathway page also has an Obstacle Avoidance (Beta) switch (docs/dev/map-writes.md, "The pathway page").
PATHWAY_AVOID = ("Obstacle avoidance (Beta)", "Lets the robot detect obstacles on the path as it works.")
KNOWN_TOP = {"id", "gap", "clean_times", "route_offset_enable", "first_clean_params", "double_clean_params"}


def _deflector(v, body: str | None = None) -> str:
    """How the row's degrees are worked out, for its tooltip: the body's formula, or both when the panel can't tell
    which the app uses for this robot."""
    if body in DEFLECTOR:
        base = DEFLECTOR[body]
        sum_ = f"{base} − {_tidy(v)} = {_tidy(base - v)}°" if _num(v) else f"{base} minus the stored value in degrees"
        return (f"The app shows {sum_} on this robot's body ({body}, from its serial number); which body uses which "
                "formula is worked out from the app, not read from it.")
    if not _num(v):
        return ("The app shows 71 minus the stored value in degrees on most robots, 50 minus it on some; the panel "
                "can't tell which this robot is from its serial number.")
    return (f"The app shows 71 − {_tidy(v)} = {_tidy(71 - v)}° on most robots, 50 − {_tidy(v)} = {_tidy(50 - v)}° "
            "on some; the panel can't tell which this robot is from its serial number.")


def _row(key: str, section: str, value, tables=(), path: str | None = None, body: str | None = None) -> dict:
    label, help_ = LABELS.get(key, (key, "The robot's own value; the panel doesn't know what it does."))
    if key in ("pitch_0_angle", "pitch_45_angle"):
        help_ = f"{help_} {_deflector(value, body)}"
    return {"key": path or key, "section": section, "label": label, "value": value,
            "shown": _shown(key, value, tables, body), "help": help_}


def _flat(rec: dict, kind: str) -> bool:
    """A record with its pass settings at the top level, as a pathway's comes (docs/dev/protocol.md, docked capture):
    no first and second pass. A pathway's record is taken as flat whenever it has no first pass."""
    if "first_clean_params" in rec:
        return False
    return kind == "pathways" or any(k in rec for k in PASS_KEYS)


# For a pathway or a sidewalk these rows show only when the robot keeps a value for them: the captured pathway record
# has Obstacle avoidance only, the sidewalk's Work twice only (Obstacle avoidance is a row for a pathway alone). A key
# sent as null counts as not kept (the app's own saves send heavy_snow_mode null). Every other row the app shows is
# always listed, a missing value as "—", so a key a later firmware renames shows as a gap rather than vanishing.
OPTIONAL = {"heavy_snow_mode", "gap", "clean_times", "route_offset_enable", "obs_avoid"}


def fields(record: dict, kind: str = "areas", body: str | None = None) -> list[dict]:
    """The rows to show, in the app's order: First pass, Second pass (only with Work twice on), the whole feature's
    (Area, Pathway or Sidewalk), then the robot's other values under "Not in the app" (shown with Fine control).

    A pathway's record is flat (one set of pass settings, no first and second pass), so its pass rows are the Pathway
    section, with Obstacle avoidance, which the app's pathway page shows. A pathway's or a sidewalk's Cleaning mode,
    Overlap, Work twice and Offset (and a pathway's Obstacle avoidance) show only when the record has a value for them
    (OPTIONAL); an area's rows always show. Auger speed mode is named from the area's first-pass tables for a pathway
    too, from both of them whatever the body: which table the app's pathway page uses is not known. `body`
    (app.robotbody, or None when not known) picks an area's first-pass table and the deflector's formula."""
    rec = record if isinstance(record, dict) else {}
    whole = NOUN.get(kind, "area").capitalize()
    some = kind in ("pathways", "sidewalks")

    def keep(k, part):
        return not some or k not in OPTIONAL or part.get(k) is not None

    if _flat(rec, kind):
        keys = IN_APP_PASS + ("obs_avoid",) if kind == "pathways" else IN_APP_PASS
        shown = [k for k in keys if keep(k, rec)]
        # Which table the app's pathway page names the auger mode from is not known: both stay possible.
        out = [_row(k, whole, rec.get(k), FIRST_PASS, body=body) for k in shown]
        out = [{**r, "label": PATHWAY_AVOID[0], "help": PATHWAY_AVOID[1]} if r["key"] == "obs_avoid" else r
               for r in out]
        top = [k for k in AREA_KEYS if keep(k, rec)]
        out += [_row(k, whole, rec.get(k)) for k in top]
        extra = [_row(k, "Not in the app", v) for k, v in sorted(rec.items()) if k != "id" and k not in shown
                 and k not in top and not (k in keys and v is None)]       # a null the app shows stays hidden
        return out + extra
    first = decode_any(rec.get("first_clean_params"))
    second = decode_any(rec.get("double_clean_params"))
    first = first if isinstance(first, dict) else {}
    second = second if isinstance(second, dict) else {}
    twice = rec.get("clean_times") == 2
    out = [_row(k, "First pass", first.get(k), first_pass(body), f"first_clean_params.{k}", body) for k in IN_APP_PASS
           if keep(k, first)]
    if twice:
        out += [_row(k, "Second pass", second.get(k), SECOND_PASS, f"double_clean_params.{k}", body)
                for k in IN_APP_PASS if keep(k, second)]
        if keep("route_offset_enable", rec):
            out.append(_row("route_offset_enable", "Second pass", rec.get("route_offset_enable")))
    out += [_row(k, whole, rec.get(k)) for k in AREA_KEYS if keep(k, rec)]
    extra = [_row(k, "Not in the app", first.get(k), path=f"first_clean_params.{k}") for k in EXTRA_PASS if k in first]
    extra += [{**_row(k, "Not in the app", second.get(k), path=f"double_clean_params.{k}"),
               "label": f"{LABELS[k][0]} (second pass)"} for k in EXTRA_PASS if k in second]
    if not twice and "route_offset_enable" in rec:
        extra.append(_row("route_offset_enable", "Not in the app", rec.get("route_offset_enable")))
    for name, part in (("first_clean_params", first), ("double_clean_params", second)):
        extra += [_row(k, "Not in the app", v, path=f"{name}.{k}") for k, v in sorted(part.items())
                  if k not in PASS_KEYS]
    extra += [_row(k, "Not in the app", v) for k, v in sorted(rec.items()) if k not in KNOWN_TOP]
    return out + extra


def view(kind: str, fid: int, name: str, record: dict, body: str | None = None, *,
         blocked: str | None = None) -> dict:
    """The route's answer: the raw record, the rows (an editable one carries its control: edit_spec), whether these
    are the robot's defaults (id 0), the robot's body (its name only, never the serial it came from; None when not
    known) and why saving is off (if it is)."""
    rows = []
    for r in fields(record, kind, body):
        spec = edit_spec(kind, r["key"], record, body)
        # a number's meaning (the mode's name, the deflector's degrees, the auger's cm) stays beside its control
        note = {"note": r["shown"]} if r["key"].rpartition(".")[2] in NUMBERS else {}
        rows.append({**r, **spec, **note, "editable": True} if spec else r)
    return {"kind": kind, "id": fid, "name": name, "record": record, "fields": rows,
            "defaults": record.get("id") == 0, "twice": record.get("clean_times") == 2, "body": body,
            "blocked": blocked or save_problem(kind, record)}


# -- the saves (#131) --------------------------------------------------------------------------------------------------
# [static read] Yarbo app 3.20.2 (docs/dev/map-writes.md, "Snow blower settings: the saves"). The app sends its model of
# the read back: each pass is the six integers, plan_speed and heavy_snow_mode always (null when the read had no such
# key) and obs_avoid only when the read had it; the area and sidewalk record is id, gap and clean_times always plus
# TOP_OPTIONAL when the read had them. A key the read held as null is sent as the model's default.
SAVES = {"areas": "save_area_params", "pathways": "save_pathway_params", "sidewalks": "save_sidewalk_params"}
PASS_INTS = ("roller_speed", "chute_0_angle", "chute_180_angle", "pitch_0_angle", "pitch_45_angle",
             "land_push_pod_place")
PASS_NULLABLE = {"plan_speed": 0.0, "heavy_snow_mode": False}        # sent always; the default stands in for a null
TOP_OPTIONAL = {"patrol_level": 0, "patrol_turn_mode": 0, "patrol_custom_push_freq": 0, "patrol_ped_or_ani": 0,
                "custom_app_title": None, "patrol_photo": 0, "single_alert_or_five_sec": 0,
                "detected_abnormal_push_options": 0, "turning_mode": 0, "contract_dis": 0.0,
                "first_clean_params": None, "double_clean_params": None, "edge_direction_mode": 0,
                "mapping_module_type": None, "route_offset_enable": False, "edge_circles": 0}
# Keys a read has that the app's model doesn't know, so its save leaves them out (the docked capture's saves did).
LEFT_OUT_PASS = {"rotate_push_pod_place"}
LEFT_OUT_TOP = {"areas": set(), "pathways": {"sensor_switch"}, "sidewalks": {"tow_length", "tow_width"}}
PASSES = ("first_clean_params", "double_clean_params")

# The app's ranges and choices [static read]. roller_speed: a first pass takes its body's table (first_pass) when the
# body is known, either table's values when it isn't; a pathway either table's whatever the body (which table the app's
# pathway page uses is not known); a second pass its own table's.
SECOND_SPEEDS = sorted({x for t in SECOND_PASS for x in t})
# The deflector slider runs to 42, or to 55 on the body the app calls Snow24. That Snow24 is EssentialCore is only
# inferred (DEFLECTOR above), so a save keeps to 42 on every body: within the slider's range whichever body it is.
DEFLECTOR_MAX = 42
AUGER_MIN, AUGER_MAX = 10, 64  # the Auger minimum height slider
SNOW_GAPS = [[0.6, "0 cm"], [0.45, "15 cm"], [0.3, "30 cm"]]
NUMBERS = {"roller_speed", "pitch_0_angle", "pitch_45_angle", "land_push_pod_place"}     # their rows keep a note
ID0_WHY = ("the robot has no saved settings for this {noun} yet (it answers with its defaults, id 0); open its "
           "settings once in the Yarbo app, which saves them, then change them here")


def _modes(table) -> str:
    return ", ".join(f"{m} {x}" for m, x in zip(MODES, table))


def _speed_spec(second: bool, body: str | None, pathway: bool = False) -> dict:
    """Auger speed mode's choices: the second pass's table; a first pass's body's table when the body is known; else
    (and on a pathway) the values of both first-pass tables."""
    if second:
        tables, why = SECOND_PASS, f"On the second pass, on any body: {_modes(SECOND_PASS[0])}."
    elif body is not None and not pathway:
        tables = first_pass(body)
        why = f"On this robot's body ({body}, from its serial number): {_modes(tables[0])}."
    else:
        tables = FIRST_PASS
        why = (f"EssentialCore: {_modes(FIRST_PASS[0])}; every other body: {_modes(FIRST_PASS[1])}. "
               + ("Which table the app's pathway page uses is not known." if pathway and body is not None
                  else "The panel can't tell this robot's body from its serial number."))
    options = []
    for x in sorted({x for t in tables for x in t}):
        name = mode_name(x, tables) if len(tables) == 1 else None
        options.append([x, f"{x} · {name}" if name else str(x)])
    return {"control": "choice", "type": "number", "options": options, "strict": True,
            "help": f"Auger speed mode: the app's Quiet, Balanced, Power and Turbo. {why}"}


def edit_spec(kind: str, key: str, record: dict, body: str | None = None) -> dict | None:
    """How the Snow tab edits this row, or None for a row that stays read only: what the static read settled, on the
    controls the app's page for this kind has (map-writes.md). Pathways: Moving speed, Auger speed mode, Auger minimum
    height and the deflector. Areas and sidewalks: those per pass, Cleaning mode, Work twice; areas also Overlap and
    the Offset switch (with Work twice on). A row the record holds no value for (or a null), a stepper whose stored
    value is outside the range the panel knows, and Obstacle avoidance (its switch is matched to obs_avoid only by
    inference) stay read only. `body` (app.robotbody, None when not known) narrows a first pass's Auger speed mode to
    its body's table."""
    if not isinstance(record, dict) or kind not in SAVES:
        return None
    part, _, leaf = key.rpartition(".")
    if kind == "pathways":
        if part or key == "heavy_snow_mode":
            return None
    elif part not in PASSES and part:
        return None
    second = part == "double_clean_params"
    if second and record.get("clean_times") != 2:
        return None
    value = get(record, key)
    if value is None or (part and not isinstance(record.get(part), dict)):
        return None
    if leaf == "roller_speed":
        return _speed_spec(second, body, kind == "pathways")
    if leaf in ("pitch_0_angle", "pitch_45_angle", "land_push_pod_place"):
        lo, hi = (AUGER_MIN, AUGER_MAX) if leaf == "land_push_pod_place" else (0, DEFLECTOR_MAX)
        if not _num(value) or not lo <= value <= hi:
            return None             # outside the range the panel knows (a Snow24 deflector): one click would jump it
        spec = {"control": "stepper", "type": "number", "min": lo, "max": hi, "step": 1, "integer": True}
        if leaf != "land_push_pod_place":
            spec["help"] = (f"{LABELS[leaf][1]} {_deflector(value, body)} Saved from 0 to {DEFLECTOR_MAX}: the app "
                            "allows 55 on the body it calls Snow24, which is only inferred to be EssentialCore.")
        return spec
    if leaf == "plan_speed":
        return {"control": "choice", "type": "number", "options": SPEED_LEVELS, "strict": True}
    if leaf == "heavy_snow_mode" and isinstance(value, bool):
        return {"control": "choice", "type": "choice", "options": [[False, "Thin snow"], [True, "Heavy snow"]]}
    if part:
        return None
    if key == "gap" and kind == "areas":
        return {"control": "choice", "type": "number", "options": SNOW_GAPS, "strict": True}
    if key == "clean_times" and isinstance(record.get("double_clean_params"), dict):
        return {"control": "choice", "type": "number", "options": [[1, "Off"], [2, "On"]], "strict": True}
    if key == "route_offset_enable" and kind == "areas" and isinstance(value, bool) and record.get("clean_times") == 2:
        return {"control": "bool", "type": "bool"}
    return None


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def save_problem(kind: str, rec: dict) -> str | None:
    """Why a save can't be built from this read: the robot's defaults (id 0), a value the app's model would turn into a
    zero, or a key the panel doesn't know (a save would drop it). None when it can."""
    if kind not in SAVES or not isinstance(rec, dict):
        return "these settings can't be saved"
    if rec.get("id") == 0:
        return ID0_WHY.format(noun=NOUN[kind])
    passes = [("", rec)] if kind == "pathways" else [(p, rec.get(p)) for p in PASSES if p in rec]
    known_top = {"id"} | ({*PASS_INTS, *PASS_NULLABLE, "obs_avoid"} if kind == "pathways"
                          else {"gap", "clean_times", *TOP_OPTIONAL})
    left_out = LEFT_OUT_TOP[kind] | (LEFT_OUT_PASS if kind == "pathways" else set())
    missing, extra = [], sorted(set(rec) - known_top - left_out)
    if kind != "pathways":
        if not isinstance(rec.get("first_clean_params"), dict):
            missing.append("first_clean_params")
        if rec.get("clean_times") not in (1, 2):
            missing.append("clean_times")
        gap = rec.get("gap")
        if kind == "areas" and (not isinstance(gap, (int, float)) or isinstance(gap, bool)):
            missing.append("gap")
    for name, p in passes:
        at = f"{name}." if name else ""
        if not isinstance(p, dict):
            missing.append(name)
            continue
        missing += [f"{at}{k}" for k in PASS_INTS if not _is_int(p.get(k))]
        if not isinstance(p.get("plan_speed"), (int, float)) or isinstance(p.get("plan_speed"), bool):
            missing.append(f"{at}plan_speed")
        if name:
            extra += [f"{at}{k}" for k in sorted(set(p) - {*PASS_INTS, *PASS_NULLABLE, "obs_avoid"} - LEFT_OUT_PASS)]
    if missing:
        return f"the robot's settings lack {', '.join(missing)} (or hold something else there)"
    if extra:
        return f"the robot reports fields this panel does not know ({', '.join(extra)}); a save could reset them"
    return None


def _pass_payload(p: dict) -> dict:
    out = {k: p[k] for k in PASS_INTS}
    for k, default in PASS_NULLABLE.items():
        out[k] = (default if p[k] is None else p[k]) if k in p else None
    if "obs_avoid" in p:
        out["obs_avoid"] = False if p["obs_avoid"] is None else p["obs_avoid"]
    return out


def _model(kind: str, rec: dict, fid: int) -> dict:
    """The record as the app's save carries it (see SAVES), with the map's id."""
    if kind == "pathways":
        return {**_pass_payload(rec), "id": fid}
    gap = rec.get("gap")
    out = {"id": fid, "gap": 0.0 if gap is None else float(gap), "clean_times": rec["clean_times"]}
    for k, default in TOP_OPTIONAL.items():
        if k not in rec:
            continue
        v = rec[k] if rec[k] is not None else default
        if k in PASSES and isinstance(v, dict):
            v = _pass_payload(v)
        if v is not None:
            out[k] = copy.deepcopy(v)
    return out


def _put(rec: dict, key: str, value) -> None:
    *path, last = key.split(".")
    for part in path:
        rec = rec[part]
    rec[last] = value


def save_payload(kind: str, rec: dict, changes: dict, fid: int, body: str | None = None) -> dict:
    """The save for feature `fid`: the read as the app's model sends it, plus the checked changes. ValueError for a
    read that can't be saved back, an unknown or read-only field, or a value outside the app's range or choices."""
    why = save_problem(kind, rec)
    if why:
        raise ValueError(why)
    out = _model(kind, rec, fid)
    for k, v in changes.items():
        spec = edit_spec(kind, k, rec, body)
        if spec is None:
            raise ValueError(f"{k} cannot be changed here")
        label = LABELS.get(k.rpartition(".")[2], (k,))[0]
        if spec["control"] == "bool" or spec["type"] == "choice":
            allowed = [True, False] if spec["control"] == "bool" else [o[0] for o in spec["options"]]
            if not isinstance(v, bool) or v not in allowed:
                raise ValueError(f"{label}: true or false")
        elif spec["control"] == "choice":
            allowed = [o[0] for o in spec["options"]]
            if isinstance(v, bool) or not any(isinstance(v, (int, float)) and abs(v - a) < 1e-6 for a in allowed):
                raise ValueError(f"{label}: one of {', '.join(str(o[1]) for o in spec['options'])}")
            v = next(a for a in allowed if abs(v - a) < 1e-6)
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not spec["min"] <= v <= spec["max"] \
                    or abs(v - round(v)) > 1e-9:
                raise ValueError(f"{label}: a whole number from {spec['min']} to {spec['max']}")
            v = int(round(v))
        _put(out, k, v)
    for name in ("",) if kind == "pathways" else PASSES:
        p = out if not name else out.get(name)
        at = f"{name}." if name else ""
        if isinstance(p, dict) and any(k in changes for k in (f"{at}pitch_0_angle", f"{at}pitch_45_angle")) \
                and p["pitch_45_angle"] > p["pitch_0_angle"]:
            raise ValueError("Deflector angle: the lower end can't be above the upper end")
    if any(k.startswith("double_clean_params.") for k in changes) and out.get("clean_times") != 2:
        raise ValueError("the second pass is used only with Work twice on")
    return out


def differs(after: dict, before: dict, sent: dict, changes: dict, fid: int) -> list[str]:
    """The fields of a read-back that are wrong: a changed field must hold what was sent; any other field what it held
    before or what the save sent for it (the app's default for a null); a field the robot doesn't report stays
    unreported. The id must be the feature's own: id 0 means the robot didn't keep the save. A key the read lacked,
    sent as null (a pathway's heavy_snow_mode), may come back as the app's default for it."""
    a, b, s = flat(after), flat(before), flat(sent)
    wrong = [] if after.get("id") == fid else ["id"]
    for k in sorted((set(b) | set(s)) - {"id"}):
        if k in changes:
            ok = k in a and _same(a[k], s.get(k))
        else:
            ok = _same(a.get(k), b.get(k)) or (k in s and _same(a.get(k), s[k]))
            leaf = k.rpartition(".")[2]
            if not ok and k not in b and k in s and s[k] is None and leaf in PASS_NULLABLE:
                ok = _same(a.get(k), PASS_NULLABLE[leaf])
        if not ok:
            wrong.append(k)
    return wrong


async def _read(read, kind: str, fid: int) -> tuple[dict | None, str | None]:
    """(record, None) or (None, why); never raises."""
    try:
        return record_of(await read(READS[kind], fid), fid), None
    except SnowReadError as exc:
        return None, str(exc)
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


async def feature_block(writer, kind: str, fid: int) -> str | None:
    """Why `fid` is not a feature the snow blower is used on, on a fresh map (the robot reuses freed ids): an area
    labelled for it (1), a sidewalk of head type 1, any pathway. None when it is."""
    try:
        now = await writer.read_map()
    except Exception as exc:
        return f"could not read the robot's map first ({exc})"
    f = next((x for x in now.get(kind) or [] if isinstance(x, dict) and x.get("id") == fid), None)
    if f is None:
        return f"{NOUN[kind]} {fid} is not on the robot's map any more; reload Map Studio"
    if kind == "sidewalks" and f.get("head_type") != 1:
        return "only a snow blower sidewalk has snow settings"
    if kind == "areas":
        labels = f.get("labels")
        if labels is None:
            try:
                labels = ((await writer.read_areas()) or {}).get(fid, {}).get("labels")
            except Exception as exc:
                return f"could not read the area's labels from the robot ({exc})"
        if not (isinstance(labels, list) and 1 in labels):
            return "this area is not for the snow blower (its heads are set in the app)"
    return None


async def write(writer, kind: str, fid: int, changes: dict, read, check=None, body: str | None = None) -> dict:
    """Change a snow blower area's, pathway's or sidewalk's settings. read: async (command, id) -> the raw reply
    (Recorder.request_snow_params). Raises WriteRefused before anything is sent and ValueError for bad input; after
    the first send it returns what happened, always with robot_backup. Every outcome is an event."""
    if kind not in SAVES:
        raise ValueError("snow settings are saved for areas, pathways and sidewalks")
    if not isinstance(changes, dict) or not changes:
        raise ValueError("send {changes: {field: value}}")
    noun, cmd = NOUN[kind], SAVES[kind]
    async with writer.lock:
        why = check() if check else None            # the gate again, now that no other write can run
        if why:
            raise WriteRefused(why)
        why = await feature_block(writer, kind, fid)
        if why:
            raise WriteRefused(why)
        before, err = await _read(read, kind, fid)
        if before is None:
            raise WriteRefused(f"could not read the {noun}'s snow settings first ({err})")
        if before.get("id") == 0:
            raise WriteRefused(ID0_WHY.format(noun=noun))
        new = save_payload(kind, before, changes, fid, body)      # ValueError on bad input or a read unsafe to save
        if all(_same(get(new, k), get(before, k)) for k in changes):
            return {"ok": True, "unchanged": True, "before": before, "after": before}
        what = ", ".join(f"{k} {get(before, k)} -> {get(new, k)}" for k in changes)
        writer.store.save_version(f"snow_params:{kind}:{fid}", {"at": time.time(), "settings": before})
        bk = await writer.backup_first(f"{noun} {fid}", cmd)
        try:
            sent = await writer._send(cmd, new)
        except WriteRefused as exc:          # the robot left the charger (or a plan began) while the backup was made
            writer.store.event("snow_settings_failed", f"{noun} {fid}: not sent ({exc})")
            return {"ok": False, "error": f"not sent: {exc}", "before": before, "robot_backup": bk}
        if not sent["sent"]:
            writer.store.event("snow_settings_failed", f"{noun} {fid}: not sent ({sent.get('error')})")
            return {"ok": False, "error": f"not sent ({sent.get('error')})", "before": before, "robot_backup": bk}
        after, err = await _read(read, kind, fid)
        note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
        if after is None:
            writer.store.event("snow_settings_unverified", f"{noun} {fid}: {what}; sent, but the read-back failed "
                                                           f"({err}) - check it in the app")
            return {"ok": False, "unverified": True, "before": before, "robot_backup": bk,
                    "error": f"sent, but could not read it back ({err}); reload to see what the robot has"}
        wrong = differs(after, before, new, changes, fid)
        if wrong and not differs(after, before, before, {}, fid):
            again, _ = await _read(read, kind, fid)        # a late reply can hand back the pre-save state: look again
            if again is not None:
                after, wrong = again, differs(again, before, new, changes, fid)
            if wrong and not differs(after, before, before, {}, fid):     # still as before: nothing to put back
                writer.store.event("snow_settings_failed", f"{noun} {fid}: {what}; not applied{note}")
                return {"ok": False, "error": f"the robot did not apply it{note}", "before": before, "after": after,
                        "robot_backup": bk}
        if not wrong:
            writer.store.save_version(f"snow_params:{kind}:{fid}", {"at": time.time(), "settings": after})
            writer.store.event("snow_settings_written", f"{noun} {fid}: {what}{note}")
            return {"ok": True, "before": before, "after": after, "robot_backup": bk}
        old = save_payload(kind, before, {}, fid)
        back = await writer._send(cmd, old, rollback=True)
        restored, _ = await _read(read, kind, fid)
        rollback_ok = bool(back["ok"] and restored is not None and not differs(restored, before, old, {}, fid))
        put = "restored" if rollback_ok else "NOT restored - check the app"
        writer.store.event("snow_settings_failed", f"{noun} {fid}: read back differs ({', '.join(wrong)}); previous "
                                                   f"settings {put}")
        return {"ok": False, "error": f"the robot kept different values for {', '.join(wrong)}", "before": before,
                "after": after, "rollback_ok": rollback_ok, "robot_backup": bk}
