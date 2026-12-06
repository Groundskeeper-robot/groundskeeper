"""The snow blower's settings for an area, a pathway or a sidewalk, read only (#131).

The official app reads them with `read_area_params {id}`, `read_pathway_params {id}` and `read_sidewalk_params {id}`
and waits 15 s for the `data_feedback` answer (the command table, **[static read]** of Yarbo app 3.19.10). What each
field means and the app's names for its values are the static read of app 3.19.7 in docs/dev/map-writes.md ("Snow
blower area settings"). Replies to `read_area_params` and `read_pathway_params` were captured in #131 (a community
capture of the app on firmware 3.14.11): `data` is the record itself, with its `id`. A later docked capture
(docs/dev/protocol.md) has all three replies: the pathway record is flat, one set of pass settings with no
`heavy_snow_mode`, and the sidewalk's passes have no `heavy_snow_mode` and the sidewalk no `gap` (fields() says how
each is shown). `data` may be a dict, JSON text or wrapped once more.
Nothing here writes to the robot; the panel only shows what the app shows, in the app's words, with the stored
number beside every name the panel puts on it.

Replies are matched by topic only, so the recorder serialises these reads and drops a late answer to a read that timed
out (Recorder.request_snow_params). An answer must carry the id asked for, or 0, which is the robot's way of saying
"never saved, these are the defaults": the capture in #131 is a read for id 1 answered with id 0."""
from .areasettings import SPEED_LEVELS
from .codec import decode_any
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


def view(kind: str, fid: int, name: str, record: dict, body: str | None = None) -> dict:
    """The route's answer: the raw record, the rows, whether these are the robot's defaults (id 0), and the robot's
    body (its name only, never the serial it came from; None when not known)."""
    return {"kind": kind, "id": fid, "name": name, "record": record, "fields": fields(record, kind, body),
            "defaults": record.get("id") == 0, "twice": record.get("clean_times") == 2, "body": body}
