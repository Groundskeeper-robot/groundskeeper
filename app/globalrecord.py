"""The robot's global settings record (`read_global_params` / `save_global_params`): one shared writer for every
feature that changes a few of its keys (ADR 0022; docs/dev/map-writes.md → Global settings).

What the app does: it reads `read_global_params {"id": 1}` and saves with `save_global_params`, sending the record
as its model holds it: the keys of MODEL_KEYS, in that order, which is the read less the keys of LEFT_OUT (a docked
capture of app 3.20.2; the key list also a **[static read]** of that version).

A feature that changes some of these keys describes itself as a `Caller`: the keys it may change (its whitelist),
how it names them in events, and how it checks a change. The writer refuses any key outside that whitelist before
anything is sent; every other key of the save goes back exactly as it was read. A write goes through the shared
sequence (app/writeseq.py): it reads the record fresh under the writer's lock, refuses a read it can't send back whole
(a missing key, or one neither list knows), keeps the read in the panel's version history, saves, reads back and
compares every key, the left-out ones too, and puts the previous record back on a mismatch. Every outcome is an event
named after the caller, and the control log keeps the caller's keys (never the whole record) with its "untested on a
robot" mark when it has one (ADR 0025).

The identity replay (`replay`, ADR 0025) is the first proof for this record, which has no harmless copy to try a
change on: the record read fresh is sent back exactly as read, read back and compared, through the same sequence. It
changes nothing on a robot that keeps what it is sent; a read-back that differs puts the record back as read."""
import copy
import time
from dataclasses import dataclass
from typing import Callable

from . import writeseq
from .mapwrite import WriteRefused, _same

READ, SAVE = "read_global_params", "save_global_params"
VERSION = "global_params"                        # the panel's version history keeps each record as read before a save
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
UNTESTED = "untested on a robot"                 # the mark in events and the control log (ADR 0025)
# The identity replay's name in control.UNPROVED: it is marked untested until docs/dev/protocol.md has its
# **Replayed on a robot** line (tests/test_head_prefs.py keeps the two in step).
REPLAY = "global_params_replay"


@dataclass(frozen=True)
class Caller:
    """One feature that changes keys of the record.

    event: the prefix of its events (`<event>_written`, `<event>_failed`, `<event>_unverified`).
    keys: the keys it may change; any other key in a change is refused before anything is sent. Only keys of the
        app's save (MODEL_KEYS, never `id`): a left-out key is never sent, so it can't be changed.
    label: a key's name for people, used in events.
    check: (record as read, changes) -> {key: value to send}; raises ValueError for a value the app would not send.
        It sees only whitelisted keys, gets copies of the record and the changes, and must answer with exactly the
        keys it was given.
    untested: its writes are not yet proved on a robot (a head nobody here owns, heads.untested; a command with no
        first send yet, control.UNPROVED): its events and control log entries say so (ADR 0025)."""
    event: str
    keys: frozenset
    label: Callable[[str], str]
    check: Callable[[dict, dict], dict]
    untested: bool = False

    def __post_init__(self):
        object.__setattr__(self, "keys", frozenset(self.keys))     # a set handed in can't be widened later
        bad = sorted(set(self.keys) - (set(MODEL_KEYS) - {"id"}))
        if bad or not self.keys:
            raise ValueError(f"a caller may change keys of the app's save only, never id ({', '.join(bad)})")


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


def as_read(rec: dict) -> dict:
    """The save that changes nothing: the read's MODEL_KEYS in the app's order (and `enable_charging_retry` as read,
    when the robot has it). Also what puts a record back. ValueError for a read that can't be saved back."""
    why = read_problem(rec)
    if why:
        raise ValueError(why)
    out = {k: rec[k] for k in MODEL_KEYS}
    if ENABLE_NULLABLE in rec:
        out[ENABLE_NULLABLE] = rec[ENABLE_NULLABLE]
    return out


def payload(rec: dict, changes: dict, caller: Caller) -> dict:
    """The save: the record as read, with the caller's checked changes. ValueError for a read that can't be saved
    back, a key outside the caller's whitelist, or a value its check refuses."""
    out = as_read(rec)
    for k in changes:
        if k not in caller.keys:
            raise ValueError(f"{k} cannot be changed here")
    checked = caller.check(copy.deepcopy(rec), dict(changes))    # a check can't touch the record kept or put back
    stray = sorted(set(checked) - set(caller.keys))
    if stray:                                    # a check may not widen its own whitelist
        raise ValueError(f"{', '.join(stray)} cannot be changed here")
    if set(checked) != set(changes):             # nor drop a change and report it as made
        raise ValueError(f"the check answered for {', '.join(sorted(checked)) or 'nothing'}, not for every change")
    out.update(checked)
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


def _what(caller: Caller, before: dict, new: dict, changes: dict) -> str:
    return ", ".join(f"{caller.label(k)} {before.get(k)} -> {new.get(k)}" for k in changes
                     if not _same(before.get(k), new.get(k)))


def audit(caller: Caller):
    """What the control log keeps of a caller's save (and its put-back): the record's id, the caller, the keys it may
    change as sent, and its untested mark; never the other keys of the record."""
    def summary(payload: dict) -> dict:
        return {"id": payload.get("id"), "caller": caller.event, **{k: payload.get(k) for k in sorted(caller.keys)},
                **({"untested": UNTESTED} if caller.untested else {})}
    return summary


def _not_applied(sent, note, what):
    why = sent.get("error") or sent.get("msg")
    error = f"the robot refused the save ({why})" if why and not sent["ok"] else "the robot did not take the change"
    return error, f"{what}; {error}, nothing changed"


def _sequence(event: str, read, audit_, untested: bool) -> writeseq.Record:
    """The record as the one write sequence (app/writeseq.py) reads, compares and puts it back. An untested write's
    every event starts with the mark."""
    return writeseq.Record(
        event=event, cmd=SAVE, read=lambda: _read(read), reading="the robot's settings",
        wrong=differs, untouched=lambda after, before: not differs(after, before, as_read(before)),
        restore=as_read, restored=lambda after, before, old: not differs(after, before, old),
        version=VERSION, keep=lambda rec_: {"at": time.time(), "settings": rec_}, not_applied=_not_applied,
        audit=audit_, subject=f"{UNTESTED}: " if untested else "")


async def write(writer, caller: Caller, changes: dict, read, check=None, expect: dict | None = None,
                vet=None) -> dict:
    """Change keys of the record for `caller`. read: async () -> the raw read_global_params reply. check: () -> the
    gate's reason to refuse, or None; asked again under the lock. expect: {key: value} the page showed for the keys
    it changes; a fresh read that differs refuses the write. vet: (record as read, changes) -> raises ValueError for
    a change that needs more than a valid value (a confirmation, say); asked after the payload is built. Raises
    WriteRefused before anything is sent and ValueError for bad input; after the send it returns what happened."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("send {changes: {key: value}}")

    def prepare(before):
        moved = [k for k, v in (expect or {}).items() if k in caller.keys and not _same(before.get(k), v)]
        if moved:
            raise WriteRefused("the robot's settings changed since the page read them; reload and check them")
        new = payload(before, changes, caller)      # ValueError on bad input or a read unsafe to save
        if vet:
            vet(copy.deepcopy(before), dict(changes))
        return new, _what(caller, before, new, changes) or None

    return await writeseq.write(writer, _sequence(caller.event, read, audit(caller), caller.untested), prepare,
                                check=check)


async def replay(writer, read, check=None, event: str = "global_replay", untested: bool = True) -> dict:
    """The identity replay (ADR 0025): the record read fresh under the writer's lock, sent back exactly as read
    (`as_read`), read back and compared key by key, through the same sequence as every caller's save (the read kept
    in the version history first, the record put back as read on a mismatch). read and check as for `write`. Returns
    the sequence's result with `matched`: True when the read-back is the record as sent, False when it differs (or
    the robot did not apply it), None when it could not be read back. `ok` needs the robot's reply to confirm the save
    too: the record sent is the one it holds, so a refused save reads back the same. Raises WriteRefused before anything is sent and
    ValueError for a read that can't be sent back whole."""
    def prepare(before):
        return as_read(before), "identity replay: the record sent back as read"

    def summary(payload: dict) -> dict:
        return {"id": payload.get("id"), "caller": event, "replay": "the record as read, sent back unchanged",
                "keys": len(payload), **({"untested": UNTESTED} if untested else {})}
    res = await writeseq.write(writer, _sequence(event, read, summary, untested), prepare, check=check)
    res["matched"] = None if res.get("unverified") or "after" not in res else bool(res.get("ok"))
    if res.get("ok") and not res.get("confirmed"):
        # The record sent is the record the robot holds, so a save it refused reads back the same: not a proof.
        res.update(ok=False, error="the read-back matched, but the robot did not confirm the save "
                                   f"({res.get('reply') or 'no good reply'})")
    return res
