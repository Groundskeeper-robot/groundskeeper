"""Work Preferences of heads nobody here owns (ADR 0025): the Leaf Blower's obstacle avoidance mode (#328) and the
trimmer module's settings (#332), each a caller of the shared global-record writer (app/globalrecord.py), as the snow
blower's preferences are (app/snowprefs.py, ADR 0022).

What the app does (**[static read]** app 3.20.2; docs/dev/protocol.md → Work Preferences of heads nobody here owns):
- Leaf Blower: General Settings has one switch, Obstacle Avoidance Mode, shown only while the Leaf Blower is the head.
  It is `enable_blower_bypass` (bool, absent reads as false); the app flips it and saves the whole record at once.
- Trimmer: a module on a Mower, Mower Pro or Smart Cover, which the robot reports with `trimmer_comm_status` 1. With
  it fitted the Work Preference page adds three rows: Trimmer (`en_trimmer`, bool), Trimming Moving Speed
  (`trimming_moving_speed`, one of 0.1 / 0.2 / 0.3 m/s; 0.0 is nothing picked) and Line Feed Frequency
  (`trimmer_line_feed_frequency`, whole numbers from 0, shown in "min"). `trimmer_blade_speed` has no control: the
  app saves 6500 every time; the panel sends back what it read.
- Both save with `save_global_params`, the whole record.

What the panel adds (ADR 0024, 0025; an inferred fact only ever tightens): every write is marked untested on a robot
(heads.untested) in its rows, its confirm, its events and the control log; it needs a person, the page's danger
confirm, the map-writing switch and the robot on its charger, and it is refused (never paused, as the app does) while a
plan or a recharge is under way; the head, and for the trimmer its report, must come from a fresh report. Line Feed
Frequency is offered from 1 to 30 only (what 0 means and the robot's top are not known), and a moving speed the robot
holds off the app's three choices, other than 0.0, is read-only.

Left out by name: leaf piles, the blowing direction, the blower's area and pathway records, the trimmer's path memory,
edges and calibration, both heads' alarms, an area's own `en_trimmer` (Map Studio's record), the blower keys the app
never writes (`max_blower_speed`, `stop_blower_speed`, `close_blower_battery`: the save leaves them out), and the
direct motor commands `blower_speed` and `cmd_trimmer`, which are never sent."""
import math

from . import control, globalrecord, heads
from .globalrecord import read_problem, record_of  # noqa: F401  (the routes read the record through here)
from .mapwrite import _same
from .telemetry import whole_number

BLOWER_KEYS = ("enable_blower_bypass",)
TRIMMER_KEYS = ("en_trimmer", "trimming_moving_speed", "trimmer_line_feed_frequency")
BLADE = "trimmer_blade_speed"                    # shown read-only, sent back as read
SPEEDS = (0.1, 0.2, 0.3)                         # Trimming Moving Speed: the app's three choices, m/s
FEED = (1, 30)                                   # Line Feed Frequency: the panel's range (the app: 0 up, no real top)
APP_BLADE_SPEED = 6500                           # what the app saves for the blade speed, whatever it read
TRIMMER_HOSTS = tuple(sorted(heads.ids(trimmer_host=True)))

LABELS = {
    "enable_blower_bypass": ("Obstacle avoidance mode", "The Yarbo app's Obstacle Avoidance Mode for the leaf blower. "
                             "It changes how the robot handles obstacles on later blower runs."),
    "en_trimmer": ("Trimmer", "On: the trimmer trims along the edges in later plans, its line spinning."),
    "trimming_moving_speed": ("Trimming moving speed", "How fast the robot drives while it trims."),
    "trimmer_line_feed_frequency": ("Line feed frequency", "How often the trimmer feeds out more line, in the app's "
                                    "minutes. The panel offers 1 to 30."),
    BLADE: ("Trimming blade speed", "The Yarbo app has no control for it."),
}
NAMES = {"blower": "the leaf blower", "trimmer": "the trimmer"}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _speed(v):
    """The app's choice this value selects (within 0.01, as the app picks its button), or None."""
    return next((s for s in SPEEDS if _num(v) and abs(v - s) < 0.01), None)


def _row(key: str, v, untested: bool, **more) -> dict:
    label, help_ = LABELS[key]
    return {"key": key, "label": label, "help": help_, "value": v, "why": None, "untested": untested, **more}


def blower_fields(rec: dict) -> list[dict]:
    """The Leaf Blower's one row: Obstacle avoidance mode, a switch, read-only when the robot reports no bool."""
    v = rec.get("enable_blower_bypass") if isinstance(rec, dict) else None
    row = _row("enable_blower_bypass", v, heads.untested(heads.BLOWER), type="bool")
    if not isinstance(v, bool):
        row["why"] = "the robot does not report it"
    return [row]


def trimmer_fields(rec: dict) -> list[dict]:
    """The trimmer's rows, in the app's order, then the blade speed (read-only). `unlisted`: how a choice row reads
    while the robot holds none of its choices (0.0, nothing picked yet)."""
    rec = rec if isinstance(rec, dict) else {}
    mark = heads.untested(None, trimmer=True)
    on, speed, feed, blade = (rec.get(k) for k in (*TRIMMER_KEYS, BLADE))
    rows = [_row("en_trimmer", on, mark, type="bool"),
            _row("trimming_moving_speed", speed, mark, type="choice", unit="m/s", unlisted="not set",
                 options=[[s, f"{s} m/s"] for s in SPEEDS]),
            _row("trimmer_line_feed_frequency", feed, mark, type="int", min=FEED[0], max=FEED[1], unit="min"),
            _row(BLADE, blade, False, type="int")]        # never changed here, so nothing of it to prove
    if not isinstance(on, bool):
        rows[0]["why"] = "the robot does not report it"
    if not _num(speed):
        rows[1]["why"] = "the robot does not report it"
    elif _speed(speed) is None and abs(speed) > 1e-9:
        rows[1]["why"] = f"the robot holds {speed} m/s, not one of the app's choices; change it in the Yarbo app"
    n = whole_number(feed)
    if n is None:
        rows[2]["why"] = "the robot does not report a whole number"
    elif not FEED[0] <= n <= FEED[1]:
        rows[2]["why"] = (f"the robot holds {n}, outside the {FEED[0]} to {FEED[1]} the panel offers; change it in the "
                          "Yarbo app")
    rows[3]["why"] = "the panel sends back what the robot has"
    if _num(blade) and not _same(blade, APP_BLADE_SPEED):
        rows[3]["help"] += f" The app would save {APP_BLADE_SPEED} here; the panel keeps the robot's value."
    return rows


FIELDS = {"blower": blower_fields, "trimmer": trimmer_fields}


def _check(which: str):
    """A caller's check: each change against its row (read-only on this robot, its type, the app's choices or the
    panel's range)."""
    def check(rec: dict, changes: dict) -> dict:
        rows = {f["key"]: f for f in FIELDS[which](rec)}
        out = {}
        for k, v in changes.items():
            row = rows[k]                            # the writer let through only the caller's keys
            if row["why"]:
                raise ValueError(f"{row['label']}: {row['why']}")
            if row["type"] == "bool":
                if not isinstance(v, bool):
                    raise ValueError(f"{row['label']}: true or false")
            elif row["type"] == "int":
                n = whole_number(v)
                if n is None or not row["min"] <= n <= row["max"]:
                    raise ValueError(f"{row['label']}: a whole number from {row['min']} to {row['max']}")
                v = n
            else:
                pick = next((s for s in SPEEDS if _num(v) and abs(v - s) < 1e-9), None)
                if pick is None:
                    raise ValueError(f"{row['label']}: one of {', '.join(o[1] for o in row['options'])}")
                v = pick
            out[k] = v
        return out
    return check


BLOWER = globalrecord.Caller(event="blower_prefs", keys=frozenset(BLOWER_KEYS), label=lambda k: LABELS[k][0],
                             check=_check("blower"), untested=heads.untested(heads.BLOWER))
TRIMMER = globalrecord.Caller(event="trimmer_prefs", keys=frozenset(TRIMMER_KEYS), label=lambda k: LABELS[k][0],
                              check=_check("trimmer"), untested=heads.untested(None, trimmer=True))
CALLERS = {"blower": BLOWER, "trimmer": TRIMMER}


def attached(which: str, head_type, head_age_s, trimmer_comm=None, trimmer_age_s=None) -> str | None:
    """Why `which`'s preferences may not be saved with what the robot reports now, or None: the Leaf Blower on the
    robot; for the trimmer a mower, Mower Pro or Smart Cover on it and the trimmer reported (trimmer_comm_status 1).
    Each from a report inside the Robot online limit; a head or value not heard, not a plain int, stale or from the
    future blocks."""
    def fresh(age):
        return not isinstance(age, bool) and isinstance(age, (int, float)) and 0 <= age < control.ONLINE_S
    head_ok = type(head_type) is int and fresh(head_age_s)
    if which == "blower":
        return None if head_ok and head_type == heads.BLOWER else "the leaf blower must be on the robot"
    if not (head_ok and head_type in TRIMMER_HOSTS):
        return "a Mower, Mower Pro or Smart Cover must be on the robot"
    if type(trimmer_comm) is not int or not fresh(trimmer_age_s):
        return "the robot has not reported a trimmer"
    return None if trimmer_comm == 1 else "the robot reports no trimmer fitted"


def recharge_busy(recharging) -> str | None:
    """A recharge under way, as the app's own busy check reads on_going_recharging (0 or below, or 4, is idle), or
    None. A value missing or not a whole number is unknown, and blocks."""
    n = whole_number(recharging)
    if n is None:
        return "the robot's recharge state is unknown"
    return None if n <= 0 or n == 4 else "a recharge is under way"


def _vet(which: str, confirmed: bool):
    def vet(before: dict, changes: dict) -> None:
        if not confirmed:
            raise ValueError(f"{NAMES[which].capitalize()}'s settings are saved only after the page's confirm "
                             "(confirm: true): they are untested on a robot")
    return vet


async def write(writer, which: str, changes: dict, read, check=None, expect: dict | None = None,
                confirmed: bool = False) -> dict:
    """Change the Leaf Blower's ("blower") or the trimmer's ("trimmer") preferences. read: async () -> the raw
    read_global_params reply. expect: {key: value} the page showed. confirmed: the person agreed in the page's danger
    confirm (needed for every change). Raises WriteRefused before anything is sent and ValueError for bad input; after
    the send it returns what happened. Every outcome is an event (blower_prefs_* or trimmer_prefs_*)."""
    if which not in CALLERS:
        raise ValueError(f"no preferences for {which}")
    return await globalrecord.write(writer, CALLERS[which], changes, read, check=check, expect=expect,
                                    vet=_vet(which, confirmed))
