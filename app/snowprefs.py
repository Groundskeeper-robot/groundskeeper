"""The snow blower's Work Preferences (#319): six of the robot's global settings, read and saved as the app does.

What the app does (docs/dev/map-writes.md → Global settings; ADR 0022): its Work Preference page reads
`read_global_params {"id": 1}` and saves with `save_global_params`, sending the whole record as its model holds it
(app.globalrecord: MODEL_KEYS, LEFT_OUT). The six controls here, their keys, ranges and choices, and when the app
shows each, are a **[static read]** of app 3.20.2.

The panel changes these six keys and nothing else: they are this feature's whitelist in the shared writer
(app.globalrecord.write), which sends every other key of the save back exactly as it was read, among them the app's
two snow schedule switches (ADR 0016), which the panel never changes, and which reads the record fresh under the
writer's lock, saves, reads back and puts the previous record back on a mismatch."""
from . import globalrecord
from .globalrecord import (ENABLE_NULLABLE, LEFT_OUT, MODEL_KEYS, READ, SAVE, differs, read_problem,  # noqa: F401
                           record_of)
from .mapwrite import _same
from .robotbody import UNIVERSAL_BODY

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


def _check(body: str | None):
    """The snow caller's check: each change against its row (its type, the app's range or choices, read-only on this
    robot), then the throw direction against dock clearing passes."""
    def check(rec: dict, changes: dict) -> dict:
        rows = {f["key"]: f for f in fields(rec, body)}
        out = {}
        for k, v in changes.items():
            row = rows[k]                            # the writer let through only the six keys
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
                if isinstance(rec[k], float):            # sent in the type the robot reports it in
                    v = float(v)
            out[k] = v
        times = out.get("docking_station_clean_times", rec["docking_station_clean_times"])
        if "docking_station_snow_throw_dir" in changes and not times > 0:
            raise ValueError("Dock snow throw direction: used only when dock clearing passes is above 0")
        return out
    return check


def caller(body: str | None = None) -> globalrecord.Caller:
    """The snow blower's preferences as a caller of the shared writer: the six keys and nothing else."""
    return globalrecord.Caller(event="snow_prefs", keys=frozenset(KEYS), label=lambda k: LABELS[k][0],
                               check=_check(body))


def payload(rec: dict, changes: dict, body: str | None = None) -> dict:
    """The save: the read's MODEL_KEYS in the app's order (and `enable_charging_retry` as read, when the robot has
    it), with the checked changes. ValueError for a read that can't be saved back, a key that is not one of the six
    or is read-only on this robot, or a value outside the app's range or choices."""
    return globalrecord.payload(rec, changes, caller(body))


def _vet(confirmed: bool):
    def vet(before: dict, changes: dict) -> None:
        if changes.get("anti_freeze_ctl") is True and before.get("anti_freeze_ctl") is not True and not confirmed:
            raise ValueError("Auger anti-freeze: confirm that the auger may turn by itself")
    return vet


async def write(writer, changes: dict, read, check=None, expect: dict | None = None, body: str | None = None,
                confirmed: bool = False) -> dict:
    """Change snow blower preferences. read: async () -> the raw read_global_params reply. expect: {key: value} the
    page showed for the keys it changes; a fresh read that differs refuses the write. confirmed: the person agreed to
    the auger turning by itself (needed to switch anti-freeze on). Raises WriteRefused before anything is sent and
    ValueError for bad input; after the send it returns what happened. Every outcome is an event."""
    return await globalrecord.write(writer, caller(body), changes, read, check=check, expect=expect,
                                    vet=_vet(confirmed))
