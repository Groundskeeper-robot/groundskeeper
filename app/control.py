"""Robot control (spec §10). The only module that can command the robot, and it is OFF until switched on.

Every request passes, in order:
1. the catalogue (five official run commands, the cameras-on switch, the keep-awake and the robot restart, and ADR
   0024's device settings and one-shot commands, DEVICE; anything else, including manual drive and shut down, is
   refused),
2. the master switch (setting `control_enabled`, default False); for DEVICE, the map-writing switch instead,
3. the interlocks for that command (§10.3), enforced here and not only in the UI,
then goes out through app.link.RobotLink (the Yarbo cloud, the only route to the robot) and is written to the audit
log with its route and result, whatever happened.

The robot sends no reply to run commands (nothing comes back for start_plan or pause on either broker), so a
command is confirmed by the robot's state changing the way the command should change it (CONFIRM below).
"""
import asyncio
import contextvars
import json
import logging
import math
import random
import re
import time

from . import heads, telemetry, why

log = logging.getLogger(__name__)

CATALOGUE = {
    # Optional start_percent (a whole number, 1 to START_PERCENT_MAX): start part-way through the plan, as the SDK's
    # start_plan(start_percent) does (docs/dev/protocol.md, Run commands). Absent or 0 = from the beginning.
    "start_plan": {"label": "Start plan", "args": ("plan_id",)},
    "pause": {"label": "Pause", "args": ()},
    "resume": {"label": "Resume", "args": ()},
    "stop": {"label": "Stop", "args": ()},
    "cmd_recharge": {"label": "Return to dock", "args": ()},
    # From the official app (docs/dev/protocol.md: Robot video, and the phone-app commands table). Switches the robot's
    # cameras on for the live view, nothing else. Only on: "off" also cut the official app's view on a phone, so a
    # client leaves switching off to the robot or the app.
    "smart_vision_control": {"label": "Cameras on", "args": ()},
    # The keep-awake the official app sends while it is open (docs/dev/protocol.md), so the robot streams its cameras.
    # Fixed payload {"state": 1}; there is no "state 0". People only, and only inside a window a person started from
    # the Cameras tile (Controller.keep_awake, §13), so /api/control/send alone cannot keep the robot awake.
    "set_working_state": {"label": "Keep awake", "args": ()},
    # The app's Settings → Restart Yarbo System (docs/dev/protocol.md → System; #55). People only, docked on its
    # charger with no plan; the robot answers at once and is then silent for about two minutes. `shutdown` is not
    # here: once off, nothing can switch the robot back on remotely.
    "restart_container": {"label": "Restart the robot", "args": ()},
    # ADR 0024's third class, device settings and one-shot commands: listed by name, behind the map-writing switch
    # (not Control), a person's only, anywhere the robot is. Find my Yarbo ([static read] app 3.20.2, protocol.md →
    # Device settings): the robot's locating sound, on ("find yarbo") or off ("null", the string). No reply.
    "song_cmd": {"label": "Find my Yarbo", "args": ("song_name",)},
    # The robot's sound ([static read] app 3.20.2): {enable, vol, mode 0} together, or {voice_locale} alone, as the app
    # sends them; the robot answers. app/devicesettings.py saves, reads back and puts back on a mismatch.
    "set_sound_param": {"label": "Save sound settings", "args": ()},
    # The robot's protections ([static read] app 3.20.2; ADR 0024): {"state": ...}, answered, read back from StateMSG.
    # Sentry Mode both ways; the child lock both ways, on a Yarbo Mini only (the app sends it to no other model); the
    # robot's person detection on only (off stays in the Yarbo app). app/devicesettings.py saves and reads back.
    "set_sentry_mode": {"label": "Sentry Mode", "args": ("state",)},
    "set_child_lock": {"label": "Child lock", "args": ("state",)},
    "set_person_detect": {"label": "Person detection on", "args": ("state",)},
    # No-charging periods ([static read] app 3.20.2; ADR 0029, #324): one period a message, as the app sends them, each
    # answered; app/nocharge.py reads the list again after each, and puts a change back or deletes an add that read
    # back wrong. A person only, on the charger, with no plan open, and only with a head the app offers them for.
    "save_no_charge_period": {"label": "Save a no-charging period", "args": ("id",)},
    "enable_no_charge_period": {"label": "Switch a no-charging period", "args": ("id",)},
    "del_no_charge_period": {"label": "Delete a no-charging period", "args": ("id",)},
}
DEVICE = frozenset({"song_cmd", "set_sound_param", "set_sentry_mode", "set_child_lock", "set_person_detect"})
# ADR 0029's no-charging period writes: a class of their own beside DEVICE (tests/test_guards.py pins DEVICE to ADR
# 0024's five), held to all of DEVICE's rules (PERSON below) and more (check: head, charger, no plan).
PERIODS = frozenset({"save_no_charge_period", "enable_no_charge_period", "del_no_charge_period"})
PERSON = DEVICE | PERIODS           # a person only, behind the map-writing switch, never Control's
# Sent from here with no **Replayed on a robot** line yet (AGENTS.md, ADR 0014): the page marks each "untested on a
# robot", in its row and its confirm, until a maintainer records its first send in docs/dev/protocol.md → Device
# settings and takes it out of this set. The geo-fence alert is named by its key: it goes out in save_global_params.
# The global record's identity replay (ADR 0025, app/globalrecord.py REPLAY) is named the same way, and its line goes
# in docs/dev/protocol.md → Work Preferences of heads nobody here owns. Writes for a head nobody here owns carry
# their own mark (app/heads.py `untested`), which comes off only with an owner's proof on that head.
UNPROVED = frozenset({"song_cmd", "set_sound_param", "set_sentry_mode", "set_child_lock", "set_person_detect",
                      "enable_elec_fence", "global_params_replay", "sort_plan"}) | PERIODS
# The device settings the panel saves, reads back and puts back (app/devicesettings.py): sent only from there.
SAVED = {"set_sound_param": "Sound", "set_sentry_mode": "Security", "set_child_lock": "Security",
         "set_person_detect": "Security"}
# Where each command that is sent only from its own save is saved: SAVED, and the periods (app/nocharge.py, which
# sends through the same device save).
SAVED_AT = {**SAVED, **{c: "Charging" for c in PERIODS}}
LOCKS_ON = ("set_sentry_mode", "set_child_lock")         # switched on only with no plan open (see check)
FIND_SONGS = {"find yarbo": "play", "null": "stop"}     # the only two song names the app sends
# The voices the app offers, by the name it sends ([static read] app 3.20.2), as the app shows them.
VOICES = {"en": "English", "en_amanda": "English (Amanda)", "japanese": "Japanese"}


def sound_problem(args: dict) -> str | None:
    """Why a set_sound_param is not one the app sends, or None: exactly {enable: bool, vol: 0.0 to 1.0 in hundredths}
    or exactly {voice_locale: one of VOICES}. The mode is always 0 and is not the caller's; nothing is rounded or
    clamped into range."""
    if set(args) == {"voice_locale"}:
        v = args["voice_locale"]
        return None if v in VOICES else f"voice {str(v)[:20]!r} is not one the app offers"
    if set(args) != {"enable", "vol"}:
        return "only {enable, vol} together or {voice_locale} alone, as the Yarbo app sends them"
    v = args["vol"]
    if not isinstance(args["enable"], bool):
        return "enable: true or false"
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1:
        return "vol: a number from 0 to 1"
    if abs(round(v, 2) - v) > 1e-9:
        return "vol: in hundredths, as the app sends it"
    return None


_PERIOD_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d:00")
_PERIOD_TZ = re.compile(r"[+-](1[0-4]|\d):[0-5]\d")


def period_args_problem(cmd: str, args: dict) -> str | None:
    """Why a period command's arguments are not exactly what the app sends, or None. Nothing is rounded or filled in."""
    pid = args.get("id")
    if type(pid) is not int or pid < 1:
        return "id: a whole number from 1"
    if cmd == "del_no_charge_period":
        return None if set(args) == {"id"} else "only {id}, as the app sends it"
    if cmd == "enable_no_charge_period":
        return None if set(args) == {"id", "enable"} and isinstance(args["enable"], bool) else \
            "only {id, enable: true or false}, as the app sends it"
    if set(args) != {"id", "start_time", "end_time", "enable", "timezone"}:
        return "only {id, start_time, end_time, enable, timezone}, as the app sends them"
    for k in ("start_time", "end_time"):
        if not isinstance(args[k], str) or not _PERIOD_TIME.fullmatch(args[k]):
            return f"{k}: a time as HH:MM:00"
    if args["start_time"] == args["end_time"]:
        return "start and end: not the same time"
    if not isinstance(args["enable"], bool):
        return "enable: true or false"
    if not isinstance(args["timezone"], str) or not _PERIOD_TZ.fullmatch(args["timezone"]):
        return "timezone: a UTC offset as the app writes it (\"-5:00\", \"+5:30\")"
    return None


def period_problem(ctx: dict) -> str | None:
    """Why the robot's no-charging periods can't be changed now (ADR 0029), or None: the head, the charger and no plan,
    as check() asks them for the period commands. Shown beside the list, which stays read only with this reason."""
    head, age = ctx.get("head_type"), ctx.get("head_age_s")
    fresh = isinstance(age, (int, float)) and not isinstance(age, bool) and 0 <= age < ONLINE_S
    if type(head) is not int or not fresh:
        return "the attached head is not known (no recent report of it)"
    if head not in heads.ids(periods=True):
        return (f"the Yarbo app offers no-charging periods only with a mower, Mower Pro, Lawn Mini or plower head on "
                f"(now: {heads.BY_ID[head].name if head in heads.BY_ID else f'head {head}'})")
    on = ctx.get("on_charger")
    if on is not True:
        return "the robot is not on its charger" if on is False else "whether the robot is on its charger is not known"
    active = ctx.get("plan_active")
    planning = telemetry.whole_number(ctx.get("planning"))
    if ctx.get("start_settling"):
        return ctx.get("start_settling")
    if planning is not None and planning > 0:
        return "the robot reports a plan under way"
    if active is None or planning is None:
        return "whether a plan is open is not known"
    if active is not False or ctx.get("running"):
        return "a plan is open (running or paused)"
    return None


RESTART = "restart_container"
RESTART_GAP_S = 30            # this long without a word after the restart was sent = the robot went quiet (it restarted)
RESTART_MAX_S = 5 * 60        # after this long the restart is over either way (the robot is then simply offline)
HARD_BLOCKED = {"cmd_vel"}  # manual drive: never, from anyone
KEEP_AWAKE = "set_working_state"
KEEP_AWAKE_PAYLOAD = {"state": 1}
KEEP_AWAKE_MIN_S = 3.0        # at most one beat this often from the panel, whoever asks (a browser sends one every 4 s)
KEEP_AWAKE_GAP_S = 15.0       # no beat this long = the watching has stopped; the next beat is a new start
KEEP_AWAKE_MAX_S = 15 * 60    # one press of play keeps the robot awake at most this long; then a person presses again
KEEP_AWAKE_JITTER_S = 1.0     # each beat waits a random 0..this first, so the app's beats cannot stay in step (§13)
# A refusal on one of these ends the window: the robot went offline or out of reach, or the time is up.
KEEP_AWAKE_ENDS_ON = ("Robot online", "Route to the robot", "Within the time limit")
# Set only while Controller.keep_awake is sending (per task): a keep-awake from anywhere else (/api/control/send, say)
# has no window, so it is refused, and every beat gets the rate limit and the jitter.
_IN_BEAT = contextvars.ContextVar("keep_awake_beat", default=False)
# Set while Controller.send reads the context for a start: the plan's head labels are then read from the robot's area
# records, not only from the map the panel last read, so a relabel in the app counts at once (ADR 0015).
FRESH_LABELS = contextvars.ContextVar("fresh_labels", default=False)
# Set only while app.devicesettings is saving (per task): a SAVED command from anywhere else (/api/control/send, say)
# would skip the save's read first, its check of what the page saw, its read-back, its put-back and its lock, so it is
# refused. Find my Yarbo (song_cmd) has none of those and goes from its own route.
IN_DEVICE_SAVE = contextvars.ContextVar("device_save", default=False)


def saved_elsewhere(cmd: str) -> str:
    return (f"{CATALOGUE[cmd]['label'].lower()} is saved from Robot → Settings → {SAVED_AT[cmd]}, which reads it back and "
            "puts it back on a mismatch")

GATE_DEFAULTS = {
    "min_battery_pct": 30,
    "require_dry": True,            # scheduler: Conditions must be Dry
    "allow_damp": False,            # scheduler: also accept Damp
    "presence_required": True,      # scheduler: someone home per Alarmo; unknown counts as a fail
    "yard_clear_minutes": 10,
    "yard_labels": ["person", "dog", "cat"],
    "phone_app_quiet_s": 60,        # no phone-app keep-awake seen in this window
    "yard_clear_required": True,    # start check: no person/animal on the yard cameras for yard_clear_minutes
    "guard_person": "pause",        # during a run: pause | dock | notify | ignore
    "guard_rain": "dock",
    "guard_everyone_left": "dock",
    "guard_after_dark": "dock",     # a plan that charged mid-run and heads back out after sunset is sent home
    "guard_resume": False,          # after a guard PAUSE, resume by itself once the cause is gone (opt-in)
    "guard_resume_after_min": 5,    # ...and has stayed gone this long
    "snow_min_temp_c": -25,         # snow heads: no start colder than this; never below COLD_FLOOR_C (ADR 0016)
}
GUARD_ACTIONS = ("pause", "dock", "notify", "ignore")
STRICT_ACTORS = ("mcp", "token")    # an AI assistant, or a program with an API token: nobody here is watching
ONLINE_S = 120                      # a report older than this no longer says what the robot is doing ("Robot online")
SNOW_BLOWER = heads.SNOW_BLOWER    # HeadMsg.head_type of the only head that relaxes a mowing rule (ADR 0009)
NOT_FOR_SNOW = "not for the snow blower"
# ADR 0016: the snow heads, the Snow Blower and the Plower (head 11, by its head number alone: none seen on a robot).
# They get the cold floor; only the Snow Blower relaxes anything (ADR 0009).
SNOW_RULE_HEADS = tuple(sorted(heads.ids(snow_rules=True)))          # app/heads.py
COLD_FLOOR_C = -25.0                # Yarbo's lowest operating temperature for the robot with the Snow Blower (ADR 0016)
TEMP_MAX_AGE_S = 30 * 60            # a temperature older than this is no reading (conditions.evaluate's own limit)
START_PERCENT_MAX = 99              # a start point is 1..99 % of the plan; 100 would be a start with nothing left


# An area's `labels` say which heads it is for, in the robot's head numbers (docs/dev/map-writes.md; [static read] app
# 3.19.10: 1 snow blower, 2 blower, 3 lawn mower, 4 Smart Cover). The heads with no label of their own in the app are
# left out, so a plan for them is "not known", never refused: Mower Pro (5) and Lawn Mini (10) are lawn mowers.
AREA_LABELS = {**{a.id: a.words for a in heads.AREA_LABELS}, heads.PATH_MEMORY_LABEL: "trimmer"}   # app/heads.py
HEAD_LABEL = {h.id: h.area_label for h in heads.HEADS if h.area_label}   # Mower Pro, Lawn Mini: lawn mower (heads.py)


def plan_heads(plan: dict, area_labels: dict) -> set:
    """The head labels of a plan's areas (the union; an area with no labels adds none)."""
    out = set()
    for aid in (plan or {}).get("areaIds") or []:
        out.update(x for x in area_labels.get(aid) or () if type(x) is int)
    return out


def plan_runs_with(plan: dict, area_labels: dict) -> set | None:
    """The head labels the plan can run with: those every labelled feature carries (ADR 0015). None when none of its
    features is labelled, so the map can't say; an empty set when its features share no head."""
    sets = [set(x for x in area_labels.get(aid) if type(x) is int) for aid in (plan or {}).get("areaIds") or []
            if area_labels.get(aid)]
    return set.intersection(*sets) if sets else None


# A sidewalk's `head_type` as the area label it counts as in a plan ([static read] app 3.19.10: 1 sidewalk, for the
# snow blower; 4 patrol line, the Smart Cover's; 99 path memory, the trimmer's: no area label of its own, so it counts
# as 99, which no other head is, and a path memory plan is refused with any other head on).
SIDEWALK_LABEL = {1: [1], 4: [4], 99: [99]}


def sidewalk_ids(map_raw: dict | None) -> set:
    return {s["id"] for s in (map_raw or {}).get("sidewalks") or [] if isinstance(s, dict) and type(s.get("id")) is int}


def area_labels(map_raw: dict | None) -> dict:
    """{feature id: [labels], or None where they aren't known} for what a plan's `areaIds` can name: areas (their
    labels; None where the map leaves them out) and sidewalks (by their head_type, SIDEWALK_LABEL). The app puts a
    sidewalk's id in a plan's areaIds ([static read] app 3.19.10). An id without an int is left out; an id that names
    both an area and a sidewalk is None (which one the plan means can't be told: the check fails closed). None is
    "not known", never "no labels" ([] is that)."""
    out = {a["id"]: (list(a["labels"]) if isinstance(a.get("labels"), list) else None)
           for a in (map_raw or {}).get("areas") or [] if isinstance(a, dict) and type(a.get("id")) is int}
    for s in (map_raw or {}).get("sidewalks") or []:
        if not isinstance(s, dict) or type(s.get("id")) is not int:
            continue
        label = SIDEWALK_LABEL.get(s.get("head_type")) if type(s.get("head_type")) is int else None
        out[s["id"]] = None if s["id"] in out else (list(label) if label is not None else None)
    return out


def unread_areas(plan: dict | None, labels: dict) -> list:
    """The plan's areas whose labels are not known: not on the map, or not read (None)."""
    return [aid for aid in (plan or {}).get("areaIds") or [] if labels.get(aid) is None]


def head_check(plan: dict | None, labels: dict, head_type, head_age_s, walks=()) -> tuple:
    """(ok, detail, hard) for "Plan is for the attached head". Hard: a plan with any labelled feature whose labels
    leave out the attached head is a refusal, so a mow plan never starts with the snow blower on, nor a plan mixing
    lawn and snow areas (ADR 0015); unlabelled features add nothing either way. A head that isn't
    known (none reported, not a whole number, a negative code, a report past the Robot online limit, or from the
    future) fails closed, as Robot online would; so does a plan area whose labels could not be read (not on the map,
    or left out of it and the robot's area records not read). Listed as not known, not blocking, only where nothing
    could tell: a head with no label of its own in the app (the labels say nothing about it), or a plan none of whose
    areas is labelled (blocking those would stop every start on such a robot or map)."""
    heads = plan_heads(plan, labels)
    age_ok = isinstance(head_age_s, (int, float)) and not isinstance(head_age_s, bool) and 0 <= head_age_s < ONLINE_S
    if type(head_type) is not int or head_type < 0 or not age_ok:
        return None, "the attached head is not known (no recent report of it)", True
    want = HEAD_LABEL.get(head_type)
    if want is None:
        return None, "not known: the attached head has no area label", False
    unread = unread_areas(plan, labels)
    if unread:                               # fail closed: an area whose labels could not be read may be another head's
        return None, f"the heads of area or sidewalk {', '.join(map(str, unread))} could not be read", True
    if not heads:
        return None, "not known: none of the plan's areas is labelled for a head", False
    attached = AREA_LABELS[want]
    # A plan with sidewalks is for their head (the plan editor makes it so; one made in the app may mix): the attached
    # head must be the sidewalks', whatever its areas say.
    walk_heads = {x for aid in (plan or {}).get("areaIds") or [] if aid in set(walks) for x in labels.get(aid) or ()}
    if walk_heads and want not in walk_heads:
        names = ", ".join(AREA_LABELS.get(x, f"head {x}") for x in sorted(walk_heads))
        return False, f"{attached} attached, but the plan's sidewalks are for {names}", True
    names = ", ".join(AREA_LABELS.get(x, f"head {x}") for x in sorted(heads))
    other = [aid for aid in (plan or {}).get("areaIds") or []          # labelled, but not for the attached head
             if labels.get(aid) and want not in {x for x in labels[aid] if type(x) is int}]
    if not other:
        return True, f"{attached} attached; the plan is for {names}", True
    if want in heads:
        return False, (f"{attached} attached, but area or sidewalk {', '.join(map(str, other))} of the plan is for "
                       f"another head (the plan is for {names})"), True
    return False, f"{attached} attached, but the plan's areas are for {names}", True


def feature_names(map_raw: dict | None) -> dict:
    """{id: name} for what a plan's `areaIds` can name (areas and sidewalks), for the start checks' details."""
    return {f["id"]: str(f.get("name") or "") for kind in ("areas", "sidewalks")
            for f in (map_raw or {}).get(kind) or [] if isinstance(f, dict) and type(f.get("id")) is int}


def _named(ids, names: dict) -> str:
    return ", ".join(f"{names[i]} ({i})" if names.get(i) else f"area {i}" for i in ids)


def connectivity_check(conn, names: dict, actor: str) -> tuple:
    """(ok, detail, hard) for "Areas connected" (#229), from the robot's check_map_connectivity answer
    (Recorder.check_connectivity: {"disconnected", "invalid"} or {"unknown": why}; None = not asked).

    The app lets a person start anyway with areas the robot calls disconnected, and never with areas it calls invalid
    ([static read] app 3.20.2, docs/dev/protocol.md). So for a person a disconnected area is a soft check (an
    override starts it) and an answer that can't be trusted is listed as unknown, as before this check; for everyone
    else (the scheduler, an assistant, an API token) both refuse: nobody is there to judge, and a new interlock fails
    closed. An invalid area refuses every start."""
    person = actor == "user"
    if not isinstance(conn, dict) or "unknown" in conn or not all(
            isinstance(conn.get(k), list) for k in ("disconnected", "invalid")):
        why_ = conn.get("unknown") if isinstance(conn, dict) and conn.get("unknown") else "not checked with the robot"
        return None, f"unknown: {why_}", not person
    if conn["invalid"]:
        more = f"; not connected: {_named(conn['disconnected'], names)}" if conn["disconnected"] else ""
        return False, f"{why.MAP_INVALID}: {_named(conn['invalid'], names)}{more}", True
    if conn["disconnected"]:
        return False, f"not connected: {_named(conn['disconnected'], names)}", not person
    return True, "the robot reports every area of the plan connected", not person


def snow_blower(head_type, snapshot_age_s) -> bool:
    """ADR 0009: is the snow blower attached, by a report that is still fresh? Only then is Lawn dry left unchecked and
    the rain guard held to a notification. head_type and its age come from the last message that itself named a head
    (Recorder.head_type, head_at). Every other head, no head, a head not heard yet, a value that is not a whole
    number, a report past the Robot online limit and an age below zero (the server's clock went back) all get the
    full mowing rules: unknown fails closed."""
    if type(head_type) is not int or head_type != SNOW_BLOWER:
        return False
    if isinstance(snapshot_age_s, bool) or not isinstance(snapshot_age_s, (int, float)):
        return False
    return 0 <= snapshot_age_s < ONLINE_S


def stop_known(code, age_s) -> int | None:
    """The emergency stop's state (telemetry.STOP_BUTTON: 0 off, 1 pressed, 3 locked) from the last message that
    carried it, or None when that is not known: none heard, not a whole number, or a report past the Robot online
    limit or from the future, as for the head. A value without a meaning (2, say) is returned as it is."""
    if type(code) is not int:
        return None
    if isinstance(age_s, bool) or not isinstance(age_s, (int, float)) or not 0 <= age_s < ONLINE_S:
        return None
    return code


def stop_check(ctx: dict, strict: bool) -> tuple:
    """(ok, detail, hard) for "Emergency stop off" (#236). On (pressed or locked) refuses a start or a resume from
    anyone, with no override: a person stopped the robot there, and only a person there or in the Yarbo app clears it
    (the panel has no way to send the unlock). Not known (no recent report, or a value without a meaning) fails closed
    for those nobody is watching (strict: an assistant, an API token, the scheduler, a guard's resume); a person sees
    it listed. The recorder hands over ints only (telemetry.whole_number), so anything else here is not known."""
    code = stop_known(ctx.get("stop_button"), ctx.get("stop_age_s"))
    if code == 0:
        return True, "off", True
    if code in telemetry.STOP_BUTTON_FIX:
        return False, f"{telemetry.STOP_BUTTON[code]}: {telemetry.STOP_BUTTON_FIX[code]}", True
    return None, "unknown" if code is None else f"unknown (state {code})", strict


# ADR 0024: while the panel reads Sentry Mode on it refuses runs itself. The Yarbo app only hides its own controls
# while Sentry is on; whether the robot refuses anything is not known ([static read] app 3.20.2, protocol.md).
SENTRY_ON = "Sentry Mode is on: turn it off in Robot → Settings → Security or the Yarbo app"


def sentry_known(value, age_s) -> bool | None:
    """Sentry Mode (StateMSG.sentry_mode_status) from the last message that carried it, or None when that is not
    known: none heard, not a bool, or a report past the Robot online limit or from the future, as for the emergency
    stop. The robot may leave the key out when it is off (needs a capture), so a missing one is unknown, never off."""
    if type(value) is not bool:
        return None
    if isinstance(age_s, bool) or not isinstance(age_s, (int, float)) or not 0 <= age_s < ONLINE_S:
        return None
    return value


def sentry_check(ctx: dict, strict: bool) -> tuple:
    """(ok, detail, hard) for "Sentry Mode off" (ADR 0024), on a start or a resume. On refuses it from anyone, with
    no override: the owner locked the robot in the Yarbo app, and only the app switches it off (the panel can't, yet).
    Not known fails closed for those nobody is watching (strict: the scheduler, a guard, an assistant, an API token);
    a person sees it listed, as for the emergency stop. Pause, stop and dock never ask it."""
    s = sentry_known(ctx.get("sentry"), ctx.get("sentry_age_s"))
    if s is False:
        return True, "off", True
    if s is True:
        return False, SENTRY_ON, True
    return None, "unknown", strict


def cold_floor_applies(head_type, head_age_s) -> bool:
    """ADR 0016: does the cold floor hold for this start or resume? A stricter rule needs no fresh evidence, only a
    relaxation does (ADR 0009's asymmetry): it holds whenever the last head named is a snow head (Snow Blower or
    Plower), however old the report, and whenever the head is not known by a fresh report. Only a fresh report of no
    head or of another head leaves it out."""
    if type(head_type) is int and head_type in SNOW_RULE_HEADS:
        return True
    fresh = (not isinstance(head_age_s, bool) and isinstance(head_age_s, (int, float))
             and 0 <= head_age_s < ONLINE_S)
    return not (fresh and (head_type is None or type(head_type) is int))


def cold_check(ctx: dict, cfg: dict, actor: str) -> dict:
    """The "Warm enough for snow" check (ADR 0016), for a start or resume with a snow head attached. Colder than
    COLD_FLOOR_C is hard for everyone: the robot isn't made to work there. Colder than the owner's setting (which can
    only be warmer) is hard for the scheduler, a guard, an assistant and a token, and a soft check a person may
    override. No fresh reading fails for those same actors and is shown, not blocking, for a person."""
    t = ctx.get("air_temp_c")
    s = cfg.get("snow_min_temp_c", COLD_FLOOR_C)
    ok_s = isinstance(s, (int, float)) and not isinstance(s, bool) and math.isfinite(s)
    own = max(COLD_FLOOR_C, float(s)) if ok_s else COLD_FLOOR_C
    unattended = actor != "user"
    name = "Warm enough for snow"
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t):     # NaN compares as warm
        return {"name": name, "ok": False if unattended else None, "hard": unattended,
                "detail": "no temperature reading in the last 30 min"}
    if t < COLD_FLOOR_C:
        return {"name": name, "ok": False, "hard": True,
                "detail": f"{t:.1f} °C, below the robot's limit of {COLD_FLOOR_C:g} °C"}
    if t < own:
        return {"name": name, "ok": False, "hard": unattended,
                "detail": f"{t:.1f} °C, below the coldest start set ({own:g} °C)"}
    return {"name": name, "ok": True, "hard": True, "detail": f"{t:.1f} °C (coldest start {own:g} °C)"}


def _i(t: dict, k: str) -> int:
    v = t.get(k)
    return int(v) if isinstance(v, (int, float)) else 0


def plan_shown(t: dict) -> bool:
    """The robot reports its plan running, both flags present: what ends a start's hold (#69). Stricter than the
    start_plan/resume confirmation tests, which read a missing flag as 0: a report without planning_paused keeps the
    hold (unknown blocks)."""
    p, q = t.get("planning"), t.get("planning_paused")
    return (isinstance(p, (int, float)) and not isinstance(p, bool) and p > 0
            and isinstance(q, (int, float)) and not isinstance(q, bool) and q == 0)


# How each run command shows up in the robot's state: (seconds to wait, test on the flat telemetry, what it means).
LATE_WATCH_S = 180   # an unconfirmed command is still watched this long (from the send) for the robot acting late
CONFIRM = {
    "start_plan": (60, lambda t: _i(t, "planning") > 0 and _i(t, "planning_paused") == 0, "the plan is running"),
    "pause": (30, lambda t: _i(t, "planning_paused") == 1, "the robot reports its plan paused"),
    "resume": (45, lambda t: _i(t, "planning_paused") == 0 and _i(t, "planning") > 0, "the plan is running again"),
    "stop": (45, lambda t: _i(t, "planning") == 0 and _i(t, "recharging") != 1
             and max(abs(t.get("speed_l") or 0), abs(t.get("speed_r") or 0)) < 0.05, "the robot has stopped"),
    "cmd_recharge": (45, lambda t: _i(t, "recharging") > 0 or _i(t, "charging") > 0,
                     "the robot is heading to its dock"),
    # #55: the one catalogue command the robot answers (state 0, "Container restarted successfully."), so its reply is
    # the confirmation; its state then goes quiet rather than changing. The app waits 15 s for it [static read].
    RESTART: (15, None, "the robot replied OK"),
    # Answered as the app waits for it ([static read], 15 s); the setting itself is read back from StateMSG after.
    "set_sound_param": (15, None, "the robot replied OK"),
    "set_sentry_mode": (15, None, "the robot replied OK"),
    "set_child_lock": (15, None, "the robot replied OK"),
    "set_person_detect": (15, None, "the robot replied OK"),
    **{c: (15, None, "the robot replied OK") for c in PERIODS},     # the app waits 15 s [static read]; read back after
}


def payload_for(cmd: str, args: dict) -> dict:
    if cmd == "start_plan":
        # As the SDK builds it: "percent" only for a start part-way through, never a 0. The Start point check has
        # refused a bad one before this; should a caller ever skip it, nothing is built (never a start from the
        # beginning that nobody asked for).
        pct = start_percent_of(args)
        if pct is None:
            raise Refused("Start point: not a whole number in range")
        return {"id": int(args["plan_id"]), **({"percent": pct} if pct else {})}
    if cmd == "cmd_recharge":
        return {"cmd": 2}  # the firmware requires cmd=2 (official SDK)
    if cmd == "set_sound_param":
        problem = sound_problem(args)       # check() refused it already; a bad one is never built
        if problem:
            raise Refused(f"Sound settings: {problem}")
        if "voice_locale" in args:
            return {"voice_locale": args["voice_locale"]}
        return {"enable": args["enable"], "vol": round(float(args["vol"]), 2), "mode": 0}
    if cmd in ("set_sentry_mode", "set_child_lock"):
        if set(args) != {"state"} or not isinstance(args["state"], bool):    # check() refused it already
            raise Refused(f"{CATALOGUE[cmd]['label']}: state true or false")
        return {"state": args["state"]}
    if cmd == "set_person_detect":
        if set(args) != {"state"} or type(args["state"]) is not int or args["state"] != 1:
            raise Refused("Person detection: on only")                      # never an off, whoever built it
        return {"state": 1}
    if cmd in PERIODS:
        problem = period_args_problem(cmd, args)        # check() refused it already; a bad one is never built
        if problem:
            raise Refused(f"{CATALOGUE[cmd]['label']}: {problem}")
        return dict(args)
    if cmd == "song_cmd":
        if args.get("song_name") not in FIND_SONGS:     # check() refused it already; nothing else is ever built
            raise Refused("Find my Yarbo only: not a song name the app sends")
        return {"song_name": args["song_name"]}
    if cmd in ("smart_vision_control", KEEP_AWAKE):
        return {"state": 1}  # a constant: there is no payload a caller can change into "off"
    return {}


class Refused(Exception):
    def __init__(self, reason: str, checks: list | None = None):
        super().__init__(reason)
        self.reason, self.checks = reason, checks or []


def gates(store) -> dict:
    return {**GATE_DEFAULTS, **(store.setting("gates") or {})}


def check(cmd: str, args: dict, ctx: dict, cfg: dict, actor: str) -> list[dict]:
    """Interlocks. ctx is a snapshot of everything the checks need (built by the recorder).
    Each check: {name, ok: True|False|None (unknown), hard: bool, detail}. A failed hard check refuses the command;
    a failed soft check refuses it unless the caller explicitly overrides (manual starts only)."""
    out = []

    def add(name, ok, detail, hard=True):
        out.append({"name": name, "ok": ok, "hard": hard, "detail": detail})

    add("Robot online", ctx["snapshot_age_s"] is not None and ctx["snapshot_age_s"] < ONLINE_S,
        f"last snapshot {ctx['snapshot_age_s']} s ago" if ctx["snapshot_age_s"] is not None else "no data")
    add("Route to the robot", ctx["route_state"] == "connected", ctx["route_state"])
    # ADR 0009: Lawn dry is a mowing rule. With the snow blower attached it is listed, not checked, for every actor.
    snow = snow_blower(ctx.get("head_type"), ctx.get("head_age_s"))
    if cmd in ("start_plan", "resume"):
        # A map, settings or Wi-Fi write in progress must finish first (#57): a Wi-Fi join holds the writer for up to
        # a minute while it checks. Unknown (no writer to ask) blocks too. Pause, stop and dock are never held back.
        w = ctx.get("writing")
        add("No write to the robot in progress", w is False,
            "a write to the robot is in progress" if w else "no write in progress" if w is False else "unknown")
        if ctx.get("restarting"):
            # #55: listed only while one is under way; the robot may answer for a few seconds after it was sent.
            add("Not restarting", False, "the robot is restarting; wait until it reports again")
        # A start or resume this panel sent has not shown in the robot's state yet (start_showing, #69): "Not already
        # running" reads the run and the plan flag, which lag the robot by up to a minute, so a second start or resume
        # in that time is refused, whoever asks. Listed only while one is settling. Stop, pause and dock never wait.
        settling = ctx.get("start_settling")
        if settling:
            add("No start just sent", False, settling)
        # ADR 0024: Sentry Mode on holds every start and resume, whoever asks; unknown holds all but a person's.
        add("Sentry Mode off", *sentry_check(ctx, strict=actor != "user"))
    if cmd == "resume" and (actor == "guard" or actor in STRICT_ACTORS):
        # Nobody pressed this here (a guard, an AI assistant, an API token): every check is hard and unknown counts as a fail
        # (blades start spinning).
        add("No active error", not ctx["error_code"], f"error code {ctx['error_code'] or 'none'}")
        add("Emergency stop off", *stop_check(ctx, strict=True))
        yc = ctx["yard"]
        add("Yard clear (Frigate)", yc["ok"] is True, yc["detail"])
        pa = ctx["phone_app_active"]
        add("Phone app not driving it", pa is False, "unknown" if pa is None else ("phone app active" if pa else "quiet"))
        if cfg["require_dry"] and snow:
            add("Lawn dry", None, NOT_FOR_SNOW, hard=False)
        elif cfg["require_dry"]:
            ok_states = {"Dry", "Damp"} if cfg["allow_damp"] else {"Dry"}
            add("Lawn dry", ctx["conditions"] in ok_states, ctx["conditions"] or "no weather data")
        if cfg["presence_required"]:
            add("Someone home (Alarmo)", ctx["presence"] is True,
                {True: "yes", False: "Alarmo armed away", None: "unknown"}[ctx["presence"]])
        if cold_floor_applies(ctx.get("head_type"), ctx.get("head_age_s")):
            out.append(cold_check(ctx, cfg, actor))
        return out
    if cmd in PERSON:
        # ADR 0024: a person at the panel only (no scheduler, guard, assistant or token), wherever the robot is (no
        # charger, no plan check), and never while a restart is under way. Sentry Mode doesn't hold these: the app
        # keeps Find my Yarbo on its Sentry screen.
        add("People only", actor == "user", "a person at the panel" if actor == "user"
            else f"{actor} may not change the robot's own settings or play its sound")
        add("Not restarting", not ctx.get("restarting"),
            "the robot is restarting; wait until it reports again" if ctx.get("restarting") else "no restart under way")
        if cmd == "song_cmd":
            s = args.get("song_name")
            add("Find my Yarbo only", s in FIND_SONGS,
                f"{FIND_SONGS[s]} the locating sound" if s in FIND_SONGS
                else f"{s!r} refused: only the Yarbo app's locating sound, on or off")
        if cmd == "set_sound_param":
            problem = sound_problem(args)
            add("Sound settings", problem is None, "as the Yarbo app sends them" if problem is None else problem)
        if cmd in ("set_sentry_mode", "set_child_lock"):
            st = args.get("state")
            add("On or off", set(args) == {"state"} and isinstance(st, bool),
                "on" if st is True else "off" if st is False else f"state {st!r} refused: true or false, as the app sends it")
        if cmd == "set_child_lock":
            # [static read]: the app sends it only to a Yarbo Mini; on any other model its child lock is in the phone.
            mini = ctx.get("mini")
            add("Yarbo Mini only", mini is True, "a Yarbo Mini" if mini is True else
                "the robot takes the child lock only on a Yarbo Mini" if mini is False else "the robot's model is unknown")
        if cmd in LOCKS_ON and args.get("state") is True:
            # What the robot does with Sentry Mode or its child lock switched on mid-plan isn't known (needs a capture):
            # on only with no plan open, a paused one included, no start of this panel's still settling and the robot's
            # planning flag down (as the writer's hold, ops.write_hold). Unknown fails closed, a planning flag missing
            # or not a whole number too; 0 and a negative one (the last plan's error code) are idle. Off always goes.
            active, settling = ctx.get("plan_active"), ctx.get("start_settling")
            planning = telemetry.whole_number(ctx.get("planning"))
            flag = planning is not None and planning > 0
            ok = active is False and planning is not None and not ctx.get("running") and not settling and not flag
            add("No plan", ok, "no plan" if ok else settling or ("the robot reports a plan under way" if flag
                else "unknown" if active is None or planning is None else "a plan is open (running or paused)"))
        if cmd in PERIODS:
            # ADR 0029: stricter than the rest of the class. Only with a head the app offers the page for, on the
            # charger, with no plan open (a paused one included) and no start of this panel's still settling. Unknown
            # fails closed.
            problem = period_args_problem(cmd, args)
            add("As the Yarbo app sends it", problem is None, "as the app sends it" if problem is None else problem)
            head, age = ctx.get("head_type"), ctx.get("head_age_s")
            fresh = isinstance(age, (int, float)) and not isinstance(age, bool) and 0 <= age < ONLINE_S
            ok = type(head) is int and fresh and head in heads.ids(periods=True)
            add("A head the app offers periods for", ok,
                "mower, Mower Pro, Lawn Mini or plower" if ok else "the attached head is not known" if not fresh
                or type(head) is not int else "only with a mower, Mower Pro, Lawn Mini or plower head on")
            on = ctx.get("on_charger")
            add("On its charger", on is True, "docked" if on is True else "not on its charger" if on is False
                else "unknown")
            # The robot's planning flag too (as the writer's hold, ops.write_hold): a "no plan working" reply can be
            # newer than a plan's start. Missing or not a whole number fails closed; 0 and a negative one are idle.
            active, settling = ctx.get("plan_active"), ctx.get("start_settling")
            planning = telemetry.whole_number(ctx.get("planning"))
            flag = planning is not None and planning > 0
            ok = active is False and planning is not None and not ctx.get("running") and not settling and not flag
            add("No plan", ok, "no plan" if ok else settling or ("the robot reports a plan under way" if flag
                else "unknown" if active is None or planning is None else "a plan is open (running or paused)"))
        if cmd == "set_person_detect":
            st = args.get("state")
            add("Person detection on only", set(args) == {"state"} and type(st) is int and st == 1,
                "switching on" if type(st) is int and st == 1
                else f"state {st!r} refused: the panel only switches it on; off stays in the Yarbo app")
        return out
    if cmd == "smart_vision_control":
        # Allowed idle or running, like pause, stop and dock: it only starts the robot's video, so the route and
        # online checks are all it needs. The one extra rule is that "on" is the only thing that can be asked for.
        # An absent state means on; any other value (0, 2, "1", true, 1.0) fails closed.
        add("People only", actor == "user",
            "a person at the panel" if actor == "user"
            else f"{actor} may not switch the cameras on: the video is for people")
        s = args.get("state", 1)
        add("Cameras on only", type(s) is int and s == 1,
            "switching on" if type(s) is int and s == 1
            else f"state {s!r} refused: the panel only switches the cameras on")
    if cmd == KEEP_AWAKE:
        # Allowed idle or running, like the cameras-on switch: a beat says nothing about a run. The window is the
        # server's own record (ctx["awake_for_s"], set by Controller.send from Controller.keep_awake), never the
        # request.
        add("People only", actor == "user", "a person at the panel" if actor == "user"
            else f"{actor} may not keep the robot awake: the video is for people")
        s = args.get("state", 1)
        add("Keep awake only", type(s) is int and s == 1,
            "keep awake" if type(s) is int and s == 1 else f"state {s!r} refused: the panel only sends state 1")
        add("Robot video on", ctx.get("robot_video") is True,
            "on" if ctx.get("robot_video") is True else "robot video is off (Settings → Yarbo account)")
        a = ctx.get("awake_for_s")
        add("Within the time limit", a is not None and a < KEEP_AWAKE_MAX_S,
            "only the Cameras tile keeps it awake, after a press of play" if a is None else
            f"{a / 60:.0f} of {KEEP_AWAKE_MAX_S // 60} min" if a < KEEP_AWAKE_MAX_S else
            f"{KEEP_AWAKE_MAX_S // 60} min are up: press Open on the Cameras tile to keep watching")
    if cmd == RESTART:
        # #55: it drops the robot's links for about two minutes and ends anything it was doing, so only a person,
        # only on the charger, only with no plan (a paused one included: a restart can drop the robot's own holds),
        # and never during a write or a firmware update. Unknown fails closed.
        add("People only", actor == "user", "a person at the panel" if actor == "user"
            else f"{actor} may not restart the robot")
        on = ctx.get("on_charger")
        add("On its charger", on is True, "docked" if on is True else "not on its charger" if on is False else "unknown")
        active = ctx.get("plan_active")
        add("No plan", active is False and not ctx["running"],
            "no plan" if active is False and not ctx["running"]
            else "unknown" if active is None else "a plan is open (running or paused)")
        w = ctx.get("writing")
        add("No write to the robot in progress", w is False,
            "a write to the robot is in progress" if w else "no write in progress" if w is False else "unknown")
        fu = ctx.get("firmware_update")
        add("No firmware update in progress", fu is None, _update_detail(fu))
        add("Not already restarting", not ctx.get("restarting"),
            "the robot is restarting" if ctx.get("restarting") else "no restart under way")
        # A start this panel just sent can take a minute to show in the robot's state (#69): no restart under it.
        settling = ctx.get("start_settling")
        add("No start just sent", not settling, settling or "no start waiting to show")
        return out
    if cmd == "resume":                  # a person's: a guard's, an assistant's and a token's returned above
        add("Emergency stop off", *stop_check(ctx, strict=False))
    if cmd != "start_plan":
        return out
    plan_ids = {p.get("id") for p in ctx["plans"]}
    pid = plan_id_of(args)
    add("Plan exists", pid is not None and pid in plan_ids, f"plan {args.get('plan_id')}")
    plan = next((p for p in ctx["plans"] if p.get("id") == pid), None)
    ok, detail, hard = head_check(plan, ctx.get("area_labels") or {}, ctx.get("head_type"), ctx.get("head_age_s"),
                                  ctx.get("sidewalk_ids") or ())
    add("Plan is for the attached head", ok, detail, hard=hard)
    # #229: the robot's own check that it can reach the plan's areas, read for every start (Ops.context).
    ok, detail, hard = connectivity_check(ctx.get("connectivity"), ctx.get("area_names") or {}, actor)
    add("Areas connected", ok, detail, hard=hard)
    if args.get("start_percent") is not None:
        # Listed only when a start point was asked for. Anything but a whole number in range is refused, never
        # rounded or clamped into one: the robot would start somewhere nobody chose.
        pct = start_percent_of(args)
        add("Start point", pct is not None,
            "from the beginning" if pct == 0 else f"from {pct}% of the plan" if pct
            else f"{repr(args['start_percent'])[:40]} refused: a whole number from 0 to {START_PERCENT_MAX}")
    add("No active error", not ctx["error_code"], f"error code {ctx['error_code'] or 'none'}")
    # Unknown fails closed for the starts nobody is watching, the scheduler's included; a window that asks first
    # lists it while it raises the confirmation (ops._evaluate_window), and the person who confirms starts as "user".
    add("Emergency stop off", *stop_check(ctx, strict=actor in STRICT_ACTORS or actor == "scheduler"))
    batt = ctx["battery"]
    add("Battery", batt is not None and batt >= cfg["min_battery_pct"],
        f"{batt}% (minimum {cfg['min_battery_pct']}%)" if batt is not None else "unknown")
    add("Not already running", not ctx["running"], "a run is in progress" if ctx["running"] else "idle")
    # #232: an update can restart the robot mid-run. Soft (a person may override; the scheduler, an assistant and a
    # token may not), and it only ever holds a start back: anything but None from the context counts as an update.
    fu = ctx.get("firmware_update")
    add("No firmware update in progress", fu is None, _update_detail(fu), hard=False)
    # A start from an assistant or an API token (STRICT_ACTORS) is held to the strictest reading: what is unknown counts
    # as a fail, and the lawn and presence checks are hard whenever they are switched on. A person at the panel can see
    # the unknowns.
    strict = actor in STRICT_ACTORS
    yc = ctx["yard"]
    if strict and cfg.get("yard_clear_required", True):
        add("Yard clear (Frigate)", yc["ok"] is True, yc["detail"])
    elif not cfg.get("yard_clear_required", True):
        add("Yard clear (Frigate)", None, "check switched off (Settings → Run rules)", hard=False)
    else:
        add("Yard clear (Frigate)", yc["ok"] if yc["ok"] is not None else None, yc["detail"], hard=yc["ok"] is not None)
    pa = ctx["phone_app_active"]
    # Unknown (no route that shows the app) blocks the starts nobody is watching (scheduler, assistant); a person's
    # start from the panel goes ahead with the unknown shown.
    add("Phone app not driving it", (pa is False) if strict else (None if pa is None else not pa),
        "unknown (no link to the robot)" if pa is None else ("phone app active" if pa else "quiet"),
        hard=strict or pa is not None or actor == "scheduler")
    cond = ctx["conditions"]
    ok_states = {"Dry", "Damp"} if cfg["allow_damp"] else {"Dry"}
    if snow:
        add("Lawn dry", None, NOT_FOR_SNOW, hard=False)
    elif strict and cfg["require_dry"]:
        add("Lawn dry", cond in ok_states, cond or "no weather data")
    elif cond is None:
        add("Lawn dry", None, "no weather data", hard=actor == "scheduler" and cfg["require_dry"])
    else:
        add("Lawn dry", cond in ok_states or not cfg["require_dry"], cond, hard=actor == "scheduler")
    pres = ctx["presence"]
    if strict and cfg["presence_required"]:
        add("Someone home (Alarmo)", pres is True,
            {True: "yes", False: "Alarmo armed away", None: "unknown (Home Assistant not connected)"}[pres])
    elif pres is None:
        add("Someone home (Alarmo)", None, "unknown (Home Assistant not connected)",
            hard=cfg["presence_required"] and actor == "scheduler")
    else:
        add("Someone home (Alarmo)", pres, "yes" if pres else "Alarmo armed away", hard=actor == "scheduler")
    if cold_floor_applies(ctx.get("head_type"), ctx.get("head_age_s")):
        out.append(cold_check(ctx, cfg, actor))
    return out


def restarting(restart_at: float | None, heard_at: float | None, now: float, quiet_at: float | None) -> bool:
    """A restart sent at `restart_at` is under way until the robot is heard again after it was seen to go quiet
    (`quiet_at`: no word for RESTART_GAP_S; it answers at once, then is silent for about two minutes), or
    RESTART_MAX_S have passed. A robot that keeps talking has not restarted yet: the restart still holds."""
    if restart_at is None or now - restart_at >= RESTART_MAX_S:
        return False
    return not (quiet_at and heard_at and heard_at > quiet_at)


def _update_detail(fu) -> str:
    """The No firmware update in progress check's detail, from the context's {version, progress} (or None)."""
    if fu is None:
        return "none reported"
    if not isinstance(fu, dict):
        return "an update is reported"
    p = fu.get("progress")
    pct = f": {p:g}%" if isinstance(p, (int, float)) and not isinstance(p, bool) else ""
    return f"update to {fu.get('version') or 'a new version'}{pct}"


def plan_id_of(args: dict) -> int | None:
    """A plan id is an integer (or an integer string). null, booleans and junk are never coerced into a plan."""
    v = args.get("plan_id")
    if isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def start_percent_of(args: dict) -> int | None:
    """Where in the plan a start begins: 0 (absent: from the beginning) or a whole number up to START_PERCENT_MAX.
    None = not a valid start point (a boolean, a string, a fraction, out of range); the Start point check refuses it."""
    v = args.get("start_percent")
    if v is None:
        return 0
    if type(v) is not int or not 0 <= v <= START_PERCENT_MAX:
        return None
    return v


def verdict(checks: list[dict], override: bool) -> tuple[bool, str]:
    hard_fail = [c for c in checks if c["hard"] and c["ok"] is not True]
    soft_fail = [c for c in checks if not c["hard"] and c["ok"] is False]
    if hard_fail:
        return False, "; ".join(f"{c['name']}: {c['detail']}" for c in hard_fail)
    if soft_fail and not override:
        return False, "; ".join(f"{c['name']}: {c['detail']}" for c in soft_fail) + " (can be overridden)"
    return True, "ok"


# Commands that say nothing about the run: they never count as a person stepping in (last_human_cmd_at) and never
# replace the status stream's `last` (a Pause's result stays visible).
RUN_NEUTRAL = frozenset({"smart_vision_control", KEEP_AWAKE, "song_cmd"})


class Controller:
    def __init__(self, store, link, context_fn, expect_reply_fn, state_fn=None):
        """link: app.link.RobotLink (command, state).
        context_fn(args) -> ctx dict (async). expect_reply_fn(cmd) -> Future resolved by the matching data_feedback; registered BEFORE
        publishing so a fast reply cannot be missed. state_fn() -> the robot's latest flat telemetry, used to confirm
        a command took effect (None = no confirmation)."""
        self.store = store
        self.link = link
        self._context, self._expect, self._state = context_fn, expect_reply_fn, state_fn
        self._lock = asyncio.Lock()
        self.poll_s = 0.5
        self.last_human_cmd_at = 0.0      # last command sent from this panel by a person or the scheduler
        self.last: dict | None = None     # the last background-confirmed command, for the status stream
        self.start_out: dict | None = None  # the last start or resume this panel sent: {"cmd", "at"} (#69)
        self.sentry_on_at: float | None = None  # when this panel last sent Sentry Mode on (sentry_held)
        self.restart_at: float | None = None  # when this panel last sent the robot a restart (#55)
        self.writing = lambda: False      # a write to the robot holds the writer's lock; set by Ops
        # () -> why a device setting or one-shot command (DEVICE, ADR 0024) can't go now, or None: the map-writing
        # switch and the route (app/writegate.py), set by Ops. Until then nothing in the class goes.
        self.device_gate = lambda: "device settings are not wired to the map-writing switch"
        self.restarting = lambda: False   # a restart this panel sent is under way (#55); set by Ops
        self._tasks: set = set()
        self._beat_at = None              # monotonic time of the last keep-awake attempt (the rate limit), any viewer
        self._beat_ok_at = None           # monotonic time of the last one that went out; None = none since it stopped
        self._awake_since = None          # monotonic start of the keep-awake window a person opened; None = none
        # () -> {"snapshot_age_s", "route_state"}: all a beat's checks need, without the yard or presence lookups (set
        # by Ops; None = the full context). A beat every 4 s must not hold the lock across Frigate's timeouts.
        self.light_context = None

    def _end_start_hold(self, hold: dict | None) -> None:
        """The start or resume whose send set `hold` (its start_out entry) is settled: the robot shows the plan running,
        both flags reported (plan_shown; a confirmation that read a missing pause flag as 0 does not end it). Only that
        entry ends; a newer start's hold stays. No await between the test and the clear, so on the event loop
        nothing runs in between, as with the set in send (the lock is not taken: a confirmation must never wait behind
        another command's context lookups)."""
        if hold is not None and self.start_out is hold and self._state is not None and plan_shown(self._state() or {}):
            self.start_out = None

    async def _watch(self, cmd: str, fut: asyncio.Future, last: dict, rowid: int, logged: dict,
                     hold: dict | None = None) -> None:
        """Confirm a background command; the audit row gets the outcome, the status stream gets `last`."""
        try:
            try:
                res = await self._confirm(cmd, fut, hold)
            except Exception as exc:
                res = {"confirmed": None, "confirm": f"could not check ({exc})", "reply": None}
            last.update(confirmed=res["confirmed"], confirm=res["confirm"], done=True)
            reply = res.get("reply") or {}
            self.store.update_control_result(rowid, {**logged, "confirmed": res["confirmed"], "confirm": res["confirm"],
                                                     "state": reply.get("state"), "msg": reply.get("msg") or res["confirm"]})
            if res["confirmed"] is not None:
                self.store.event("command_confirmed" if res["confirmed"] else "command_unconfirmed",
                                 f"{cmd}: {res['confirm']}")
            if res["confirmed"] is False and not res.get("reply"):
                await self._watch_late(cmd, rowid, logged, res, last, hold)
        except Exception:
            log.exception("confirming %s failed", cmd)
            last["done"] = True

    async def _watch_late(self, cmd: str, rowid: int, logged: dict, res: dict, last: dict,
                          hold: dict | None = None) -> None:
        """After "no change seen": keep looking, quietly, up to LATE_WATCH_S from the send. In the weak patch the robot
        can act a minute late (a Return to dock marked unconfirmed at 45 s, with the robot heading home a minute later).
        The first verdict stands for anything that acted on it (the guards retry on it); this only sets the record
        straight. Nothing is sent."""
        timeout, test, meaning = CONFIRM.get(cmd, (15, None, ""))
        if test is None or self._state is None:
            return
        start = time.time() - timeout
        while time.time() - start < LATE_WATCH_S:
            await asyncio.sleep(self.poll_s)
            if test(self._state() or {}):
                self._end_start_hold(hold)
                took = time.time() - start
                note = f"{meaning}, late ({took:.0f} s)"
                last.update(confirmed=True, confirm=note)
                self.store.update_control_result(rowid, {**logged, "confirmed": True, "confirm": note, "late": True})
                self.store.event("command_confirmed_late", f"{cmd}: {note}")
                return

    async def _confirm(self, cmd: str, fut: asyncio.Future, hold: dict | None = None) -> dict:
        """Wait for the robot to show the command took effect (or to reject it in a reply). The robot normally sends
        no reply to run commands, so the state change is the confirmation. hold: a start or resume's start_out entry,
        ended once the robot shows the plan running (#69), so a pause after that doesn't leave a Resume refused."""
        timeout, test, meaning = CONFIRM.get(cmd, (15, None, ""))
        if self._state is None:
            test = None
        start = time.time()
        reply = None
        while time.time() - start < timeout:
            if fut.done() and reply is None:
                reply = fut.result()
                if reply.get("state") not in (0, None):
                    return {"confirmed": False, "reply": reply,
                            "confirm": f"the robot refused: {reply.get('msg') or reply.get('state')}"}
                if test is None:
                    return {"confirmed": True, "reply": reply, "confirm": "the robot replied OK"}
            if test is not None and test(self._state() or {}):
                self._end_start_hold(hold)
                return {"confirmed": True, "reply": reply,
                        "confirm": f"{meaning} ({time.time() - start:.0f} s)"}
            await asyncio.sleep(self.poll_s)
        if not fut.done():
            fut.cancel()
        return {"confirmed": False if test is not None else None, "reply": reply,
                "confirm": f"no change seen in {timeout} s" if test is not None else "no reply"}

    def enabled(self) -> bool:
        return bool(self.store.setting("control_enabled", False))

    async def keep_awake(self, actor: str = "user", start: bool = False) -> dict:
        """One keep-awake beat for the Cameras tile (§13), sent through send() and check() like any command.

        The server never repeats a beat: the open tile asks for one every 4 s, so closing it stops them. `start` (a
        person pressed Open, a camera, or Try again) opens a window of KEEP_AWAKE_MAX_S; check() refuses beats outside
        one, and a refusal for the time limit, the robot going offline or losing its route ends the window, so the
        person presses play again. At most one beat every KEEP_AWAKE_MIN_S, whoever asks: a request inside that is
        dropped quietly before send() (several open tabs would otherwise fill the audit log with refusals). Each beat
        waits a random 0..KEEP_AWAKE_JITTER_S first, so the phone app's own beats cannot stay in step with the panel's
        (recorder.own_echo). The start and the stop of the beats are each one event."""
        now = time.monotonic()
        if start and actor == "user":
            self._awake_since = now
        if self._beat_at is not None and now - self._beat_at < KEEP_AWAKE_MIN_S:
            return {"sent": False, "limited": True}
        self._beat_at = now
        if not self.enabled():
            # Nothing would go out: answered here, without an audit row per beat, as before send(). The window still
            # runs out, so a tile left open with Control off stops asking too.
            out = {"sent": False, "control_off": True, "refused": "control is switched off (Settings → Safety)"}
            if self._awake_since is None or now - self._awake_since >= KEEP_AWAKE_MAX_S:
                self._awake_since, out["ended"] = None, True
            return out
        await asyncio.sleep(random.uniform(0, KEEP_AWAKE_JITTER_S))
        token = _IN_BEAT.set(True)
        try:
            out = await self.send(KEEP_AWAKE, {}, actor=actor, wait=False)
        finally:
            _IN_BEAT.reset(token)
        failed = {c["name"] for c in out.get("checks") or [] if c["hard"] and c["ok"] is not True}
        # No route at all (the cloud signed out, say) ends it too: nothing can go out until a person tries again.
        if not out.get("sent") and (failed & set(KEEP_AWAKE_ENDS_ON) or out.get("error")):
            capped = "Within the time limit" in failed and self._awake_since is not None
            self._awake_since = None
            out["ended"] = True
            if self._beat_ok_at is not None:
                self._beat_ok_at = None
                self.store.event("keep_awake_stopped", "the panel stopped keeping the robot awake: "
                                 + ("its time was up" if capped else "the robot is offline or out of reach"))
        if not out.get("sent") and not self.enabled():
            out["control_off"] = True
        if out.get("sent"):
            if self._beat_ok_at is not None and now - self._beat_ok_at > KEEP_AWAKE_GAP_S:
                self._beat_stopped(self._beat_ok_at, end_window=False)   # noticed late: say it now (this press stands)
            if self._beat_ok_at is None:
                self.store.event("keep_awake_started", "the robot is being kept awake for the Cameras tile")
            self._beat_ok_at = time.monotonic()
        return out

    def _beat_stopped(self, last_at: float, end_window: bool = True) -> None:
        self._beat_ok_at = None
        if end_window:
            self._awake_since = None      # the window ends with the beats: a later beat needs a new press
        self.store.event("keep_awake_stopped", f"the Cameras tile stopped keeping the robot awake "
                                               f"(last beat {time.monotonic() - last_at:.0f} s ago)")

    def keep_awake_tick(self) -> None:
        """Called from an existing loop: the beats have stopped once none came for KEEP_AWAKE_GAP_S."""
        if self._beat_ok_at is not None and time.monotonic() - self._beat_ok_at > KEEP_AWAKE_GAP_S:
            self._beat_stopped(self._beat_ok_at)

    async def preview(self, cmd: str, args: dict, actor: str = "user") -> dict:
        ctx = await self._context(args)
        ctx["start_settling"] = ctx.get("start_settling") or self.start_showing()
        checks = check(cmd, args, ctx, gates(self.store), actor)
        ok, reason = verdict(checks, override=False)
        return {"cmd": cmd, "enabled": self.enabled(), "would_send": ok and self.enabled(), "reason": reason,
                "checks": checks,
                "why": why.from_checks(checks, self.enabled(), ctx.get("plans") if cmd == "start_plan" else None)}

    def start_settling(self) -> str | None:
        """Why a write to the robot must wait for the robot itself: a restart this panel sent is under way (#55), or
        a start or resume this panel sent has not shown in the robot's state yet (start_showing, #69). None = go."""
        if self.restarting():
            return "the robot is restarting; wait until it reports again"
        return self.start_showing()

    def sentry_held(self, report) -> bool:
        """Sentry Mode on was sent from here and no report of it has come since: starts and resumes treat it as on,
        for everyone, until a report stored after the send says what the robot has (report: the recorder's last
        report of Sentry Mode, (value, when it was stored), or None). Only a report whose value is true or false ends
        it: one the recorder could not read (stored as None) says nothing. A refusal from the robot, or a send that
        never went out, ends it at once (send). If the robot never reports again it ends after the Robot online limit:
        by then the last report from before the send is stale too, so Sentry Mode is unknown and the unknown rule
        holds the start instead."""
        at = self.sentry_on_at
        if at is None:
            return False
        value, report_at = report if isinstance(report, tuple) and len(report) == 2 else (None, None)
        reported = isinstance(value, bool) and isinstance(report_at, (int, float)) and report_at > at
        if reported or time.time() - at >= ONLINE_S:
            self.sentry_on_at = None
            return False
        return True

    def start_showing(self) -> str | None:
        """A start or resume this panel sent has not shown in the robot's state yet (#69). The robot can take a minute
        to act, so this holds for LATE_WATCH_S from the send. It ends when the robot shows the plan running, seen here
        or by the command's confirmation (_confirm, _watch_late), and a later pause does not bring it back: the plan
        checks take over, the writer's own included. None = no start in the way."""
        s = self.start_out
        if not s:
            return None
        age = time.time() - s["at"]
        if age >= LATE_WATCH_S or (self._state is not None and plan_shown(self._state() or {})):
            self.start_out = None
            return None
        return (f"{CATALOGUE[s['cmd']]['label']} was sent {age:.0f} s ago and the robot does not show the plan running "
                f"yet; try again in a moment (writes wait up to {LATE_WATCH_S // 60} min after a start)")

    async def send(self, cmd: str, args: dict | None = None, actor: str = "user", override: bool = False,
                   wait: bool | str = True) -> dict:
        """wait=True waits for the robot's state to confirm it. wait=False returns as soon as it is out (the caller
        watches the state itself, see Ops guards). wait="background" returns at once and confirms in the background,
        publishing the outcome as `last` (the panel's buttons: a browser request is not held open for a minute)."""
        args = args or {}
        started = time.time()
        hold = None                     # this send's start_out entry, ended by its own confirmation only
        async with self._lock:
            try:
                if cmd in HARD_BLOCKED:
                    raise Refused(f"{cmd} is permanently blocked")
                if cmd not in CATALOGUE:
                    raise Refused(f"{cmd} is not in the control catalogue")
                missing = [a for a in CATALOGUE[cmd]["args"] if args.get(a) is None]
                if missing:
                    raise Refused(f"missing {', '.join(missing)}")
                if cmd in PERSON:
                    # ADR 0024: map writing is their switch, not Control.
                    gate = self.device_gate()
                    if gate:
                        raise Refused(gate)
                    if cmd in SAVED_AT and not IN_DEVICE_SAVE.get():
                        raise Refused(saved_elsewhere(cmd))
                elif not self.enabled():
                    raise Refused("control is switched off (Settings → Safety)")
                if cmd == KEEP_AWAKE and self.light_context is not None:
                    ctx = dict(self.light_context())
                else:
                    fresh = FRESH_LABELS.set(cmd == "start_plan")
                    try:
                        ctx = await self._context(args)
                    finally:
                        FRESH_LABELS.reset(fresh)
                if cmd == KEEP_AWAKE:           # the window is the server's own record, never the request's
                    since = self._awake_since if _IN_BEAT.get() else None
                    ctx["awake_for_s"] = None if since is None else time.monotonic() - since
                    ctx["robot_video"] = bool(self.store.setting("robot_video_enabled", False))
                # The controller's own record, asked under the lock with no await before the send: a start that went
                # out just before this one holds it whatever the context said. It only adds the hold, never clears one.
                ctx["start_settling"] = ctx.get("start_settling") or self.start_showing()
                checks = check(cmd, args, ctx, gates(self.store), actor)
                ok, reason = verdict(checks, override=override and actor == "user")
                if not ok:
                    raise Refused(reason, checks)
                if cmd in ("start_plan", "resume") and self.writing():
                    # Asked again now, with no await before the send: the context above was read before a write
                    # could have taken the writer's lock (#69).
                    raise Refused("a write to the robot is in progress")
                if cmd in PERSON:
                    # The map-writing switch again, with no await before the send: it can be switched off (without
                    # this lock) while the context above was gathered.
                    gate = self.device_gate()
                    if gate:
                        raise Refused(gate)
                payload = payload_for(cmd, args)
                fut = self._expect(cmd)
                if cmd in ("start_plan", "resume"):
                    self.start_out = hold = {"cmd": cmd, "at": time.time()}  # before the send: one failing half-way holds too
                if cmd == RESTART:
                    self.restart_at = time.time()   # before the send, as start_out: a send that fails half-way holds too
                if cmd == "set_sentry_mode":
                    # On: held as on from before the send until a report after it (sentry_held). Off: no hold.
                    self.sentry_on_at = time.time() if payload["state"] is True else None
                route = self.link.command(cmd, payload)
                # A run-neutral command (RUN_NEUTRAL) must not look like a person taking over (the guards,
                # ops._people_cmd_at, would stop retrying a pause or dock that didn't take).
                if actor != "guard" and cmd not in RUN_NEUTRAL | PERSON:
                    self.last_human_cmd_at = time.time()
                result = {"sent": True, "cmd": cmd, "payload": payload, "checks": checks, "route": route}
            except Refused as r:
                off = cmd not in PERSON and not self.enabled()       # Control is no switch of the device class
                result = {"sent": False, "cmd": cmd, "refused": r.reason, "checks": r.checks,
                          "why": ([why.control_off()] if off else [])
                          + (why.from_checks(r.checks, override=override and actor == "user") if r.checks else
                             [] if off and r.reason.startswith("control is switched off") else
                             [why.reason("refused", r.reason, "", source="control")])}
            except Exception as exc:
                result = {"sent": False, "cmd": cmd, "error": str(exc)}
                if cmd == "set_sentry_mode":
                    self.sentry_on_at = None        # it never went out
        # Confirmation runs outside the lock: a Pause pressed while a start is still being confirmed goes out now.
        background = result["sent"] and wait == "background"
        if background:
            last = {"cmd": cmd, "at": started, "actor": actor, "confirmed": None, "confirm": "checking", "done": False}
            if cmd not in RUN_NEUTRAL | PERSON:
                self.last = last        # else a camera-on would hide a Pause's result from the panel's toast
            result.update(confirmed=None, confirm="checking", at=started)
        elif result["sent"] and not wait:
            fut.cancel()
            result.update(confirmed=None, confirm="not waited for")
        elif result["sent"]:
            result.update(await self._confirm(cmd, fut, hold))
            reply = result.get("reply") or {}
            if cmd == RESTART and result.get("confirmed") is False and reply:
                self.restart_at = None          # the robot refused it: it is not restarting
            if cmd == "set_sentry_mode" and result.get("confirmed") is False and reply:
                self.sentry_on_at = None        # the robot refused it (state not 0): it is not switching on
            result.update(state=reply.get("state"), msg=reply.get("msg") or result["confirm"])
        result["latency_ms"] = round((time.time() - started) * 1000)
        # A command not yet proved on a robot says so in its log entry (ADR 0014, ADR 0025).
        logged = {**result, "untested": "untested on a robot"} if cmd in UNPROVED else result
        rowid = self.store.log_control(actor, result.get("route") or "none", cmd, json.dumps(args), logged)
        if background:
            task = asyncio.get_running_loop().create_task(self._watch(cmd, fut, last, rowid, dict(logged), hold))
        elif result.get("confirmed") is False and not result.get("reply"):
            task = asyncio.get_running_loop().create_task(self._watch_late(cmd, rowid, dict(logged), result, {}, hold))
        else:
            task = None
        if task is not None:
            self._tasks.add(task)                       # keep a reference until it finishes
            task.add_done_callback(self._tasks.discard)
        return result
