"""The robot's sound and its protections (ADR 0024; docs/dev/protocol.md → Device settings): read from its state,
saved as the Yarbo app saves them, read back from its state, and put back on a mismatch.

Sound ([static read] app 3.20.2): sound on/off and the volume go together, `{enable, vol, mode: 0}`, with the one not
changed sent as the robot has it; the voice goes alone, `{voice_locale}`. The robot answers each (state 0 is success)
and reports the settings in StateMSG (`enable_sound`, `volume` 0.0 to 1.0, `voice_locale`). Whether the reply carries
the new values is not known, so the panel reads them back from the robot's state, as ADR 0024 says.

Protections ([static read] app 3.20.2): `set_sentry_mode {state: bool}`, `set_child_lock {state: bool}` (sent only to
a Yarbo Mini) and `set_person_detect {state: 1}`, each answered, read back from StateMSG (`sentry_mode_status`,
`child_lock_status`, `person_detect_status`). Sentry Mode and the child lock go both ways; person detection only on.

Everything goes out through the controller (control.PERSON: a person only, the map-writing switch and the route,
anywhere the robot is; control.SAVED: only from here) and so into the control log; one save at a time. The page shows
the volume as a whole percentage, as the app does (it sends hundredths)."""
import asyncio
import time

from . import control

KEYS = ("enable_sound", "volume", "voice_locale")
PAIR = ("enable_sound", "volume")          # sent together, as {enable, vol}
LABELS = {"enable_sound": ("Sound", "The robot's voice and alerts."),
          "volume": ("Volume", None),
          "voice_locale": ("Voice", "Saved in a message of its own, as the Yarbo app sends it.")}
READBACK_S = 20.0                          # how long the robot gets to report the new values in its state
READ_EVERY_S = 3.0                         # ...asked for this often (get_device_msg, a read)


class Refused(Exception):
    """Nothing was sent: the save is refused before any send (409), or its input is wrong (ValueError is 400)."""


def percent(volume) -> int | None:
    """The robot's volume (0.0 to 1.0) as the whole percentage the app shows."""
    return None if volume is None else int(round(volume * 100))


def current(rec, now: float | None = None) -> dict:
    """{key: value} the robot last reported within the Robot online limit, None for each it hasn't; the volume as a
    percentage."""
    now = now or time.time()
    out = {}
    for key in KEYS:
        value, age = rec.device_setting(key, now)
        out[key] = value if age is not None and 0 <= age < control.ONLINE_S else None
    out["volume"] = percent(out["volume"])
    return out


def fields(values: dict) -> list[dict]:
    """The three rows for the settings editor, each with how it may be changed and why it can't (`why`). The pair is
    sent together, so both are read-only while either is not known."""
    pair_unknown = any(values.get(k) is None for k in PAIR)
    voice = values.get("voice_locale")
    rows = []
    for key in KEYS:
        label, help_ = LABELS[key]
        row = {"key": key, "label": label, "help": help_, "value": values.get(key), "why": None,
               "untested": "set_sound_param" in control.UNPROVED}
        if key == "enable_sound":
            row["type"] = "bool"
        elif key == "volume":
            row.update(type="number", min=0, max=100, step=1, unit="%")
        else:
            row.update(type="choice", options=[[k, name] for k, name in control.VOICES.items()])
        if key in PAIR and pair_unknown:
            row["why"] = ("the robot has not reported it" if values.get(key) is None
                          else "the robot has not reported its sound on/off and volume, which are saved together")
        elif key == "voice_locale" and voice is None:
            row["why"] = "the robot has not reported it"
        elif key == "voice_locale" and voice not in control.VOICES:
            row["why"] = f"the robot reports a voice the panel doesn't know ({voice[:20]})"
            row["options"] = [*row["options"], [voice, voice]]
        rows.append(row)
    return rows


def _check(changes: dict, now: dict) -> dict:
    """The changes as they will be sent (the volume as a whole percentage); ValueError for anything else."""
    if not isinstance(changes, dict) or not changes or not set(changes) <= set(KEYS):
        raise ValueError(f"changes: some of {', '.join(KEYS)}")
    rows = {f["key"]: f for f in fields(now)}
    for key, v in changes.items():
        if rows[key]["why"]:
            raise Refused(f"{rows[key]['label']}: {rows[key]['why']}")
        if key == "enable_sound" and not isinstance(v, bool):
            raise ValueError("Sound: true or false")
        if key == "volume" and (type(v) is not int or not 0 <= v <= 100):
            raise ValueError("Volume: a whole number from 0 to 100")
        if key == "voice_locale" and (not isinstance(v, str) or v not in control.VOICES):     # [] is unhashable
            raise ValueError(f"Voice: one of {', '.join(control.VOICES)}")
    return dict(changes)


def messages(values: dict, changes: dict) -> list[dict]:
    """The set_sound_param messages for these changes from these values, as the app sends them: the pair when sound or
    volume changes (the other as the robot has it), then the voice alone when it changes."""
    out = []
    if any(k in changes and changes[k] != values[k] for k in PAIR):
        new = {**{k: values[k] for k in PAIR}, **{k: changes[k] for k in PAIR if k in changes}}
        out.append({"enable": new["enable_sound"], "vol": round(new["volume"] / 100, 2)})
    if "voice_locale" in changes and changes["voice_locale"] != values["voice_locale"]:
        out.append({"voice_locale": changes["voice_locale"]})
    return out


def _differs(want: dict, have: dict) -> list[str]:
    return [k for k, v in want.items() if have.get(k) != v]


async def _send(controller, msgs: list[dict], cmd: str = "set_sound_param") -> tuple[str | None, int, int]:
    """Send each message and wait for its reply: (the first problem or None, how many went out, how many of those the
    robot did not refuse). Stops at the first that was refused before it went, or that the robot refused (a reply
    with a state other than 0: the app takes that as nothing changed). No reply is not a refusal: the read-back
    decides."""
    went = taken = 0
    for args in msgs:
        token = control.IN_DEVICE_SAVE.set(True)    # the controller sends these settings only from here
        try:
            r = await controller.send(cmd, args, actor="user")
        finally:
            control.IN_DEVICE_SAVE.reset(token)
        if not r.get("sent"):
            return r.get("refused") or r.get("error") or "not sent", went, taken
        went += 1
        if r.get("confirmed") is False:
            return r.get("confirm") or "the robot refused it", went, taken
        taken += 1
    return None, went, taken


def _sound_shown(key: str, raw):
    return percent(raw) if key == "volume" else raw


async def _read_back(rec, read, want: dict, timeout: float, every: float, shown=_sound_shown) -> dict | None:
    """What the robot reports of `want`'s keys (the volume as a percentage) in reports that came after this read-back
    asked for the first time, once it all matches `want` or the time is up; None when none came. Called once the
    save's own reply is in, so a read sent before it (a routine poll) whose answer lands during the send doesn't
    count. A report counts as new when the recorder stored a new one, not by its time: the clock may be too coarse
    to tell two reports a few milliseconds apart."""
    end = time.time() + timeout
    mark = {k: rec.device.get(k) for k in want}     # what the recorder held when this read-back first asked
    seen: dict | None = None
    while True:
        try:
            await read()
        except Exception:
            pass                                    # no answer to this read: the next one, or the time, decides
        fresh = {k: shown(k, rec.device[k][0]) for k in want
                 if rec.device.get(k) is not None and rec.device[k] is not mark[k]}
        if fresh:
            seen = {**(seen or {}), **fresh}
            if seen.keys() >= want.keys() and not _differs(want, seen):
                return seen
        if time.time() + every > end:
            return seen
        await asyncio.sleep(every)


async def save(rec, controller, lock: asyncio.Lock, changes: dict, expect: dict | None, read,
               readback_s: float = READBACK_S, read_every_s: float = READ_EVERY_S) -> dict:
    """Change the robot's sound. read: async () -> asks the robot for its state (get_device_msg). expect: {key: value}
    the page showed; the robot's differing by now refuses the save. Raises Refused before anything is sent and
    ValueError for bad input; once something is sent it returns what happened, as the other robot settings saves do:
    {ok, unchanged, error, unverified, rollback_ok, fields}. Every outcome is an event."""
    store = controller.store
    async with lock:
        try:
            await read()
        except Exception:
            pass                                    # the last report, if it is recent enough, will do
        before = current(rec)
        changes = _check(changes, before)
        for k, v in (expect or {}).items():
            if k in changes and before.get(k) != v:
                raise Refused("the robot's sound settings changed since the page read them; check them and save again")
        want = {k: v for k, v in changes.items() if before[k] != v}
        if not want:
            return {"ok": True, "unchanged": True, "fields": fields(before)}
        msgs = messages(before, want)
        problem, went, taken = await _send(controller, msgs)
        if not went:
            raise Refused(problem)                  # refused before the first send: nothing went out
        if problem and not taken:
            # The robot refused the first message: by its answer nothing changed, and nothing more was sent.
            store.event("sound_failed", problem)
            return {"ok": False, "error": problem, "fields": None}
        seen = await _read_back(rec, read, want, readback_s, read_every_s) or {}
        # A report the recorder could not read (None) says nothing about the setting: unreported, not a mismatch to
        # put back (as save_switches).
        seen = {k: v for k, v in seen.items() if v is not None}
        unreported = [k for k in want if k not in seen]
        bad = _differs({k: want[k] for k in want if k in seen}, seen)
        if not bad and not problem:
            if not unreported:
                store.event("sound_written", ", ".join(f"{LABELS[k][0]} {before[k]} → {want[k]}" for k in want))
                return {"ok": True, "fields": fields({**before, **seen})}
            error = ("the robot did not report " + ", ".join(LABELS[k][0].lower() for k in unreported)
                     + " after the save, so what it has is not known")
            store.event("sound_unverified", error)
            return {"ok": False, "unverified": True, "rollback_ok": False, "error": error, "fields": None}
        # The robot did not keep them, or refused part: put back what it reported changed, then read it back again.
        after = {**before, **seen}
        error = problem or "the robot kept " + ", ".join(
            f"{LABELS[k][0].lower()} {after.get(k)} instead of {want[k]}" for k in bad)
        back = {k: before[k] for k in want}
        # From what the robot reported after the save; a value it did not report is taken as before (the pair goes
        # whole), so nothing is sent for it, and the save stays unverified below.
        undo = messages(after, back)
        undo_keys = [k for k in back if any((k in PAIR and "enable" in m) or k in m for m in undo)]
        problem_back = (await _send(controller, undo))[0] if undo else None
        seen_back = (await _read_back(rec, read, {k: back[k] for k in undo_keys}, readback_s, read_every_s)
                     if undo else {}) or {}
        now = {**after, **seen_back}
        # Put back only when the robot reported every saved key after the save, and every key put back after that.
        ok_back = (not unreported and problem_back is None and all(k in seen_back for k in undo_keys)
                   and not _differs(back, now))
        if unreported:
            error += ("; the robot did not report " + ", ".join(LABELS[k][0].lower() for k in unreported)
                      + " after the save, so whether the old settings are back is not known")
            store.event("sound_unverified", error)
            return {"ok": False, "unverified": True, "rollback_ok": False, "error": error, "fields": None}
        store.event("sound_failed", f"{error}; " + ("the old settings were put back" if ok_back
                                                     else "the old settings could not be put back"))
        return {"ok": False, "error": error, "rollback_ok": ok_back, "fields": fields(now) if ok_back else None}


# -- the robot's protections ---------------------------------------------------------------------------------------
# key (the recorder's name for it) -> (command, label, help, both ways). The order is the order they are sent in.
SWITCHES = {
    "sentry": ("set_sentry_mode", "Sentry Mode",
               "Keeps the robot locked, connected and monitored while using little power.", True),
    "child_lock": ("set_child_lock", "Child lock", "The robot's own lock of its controls.", True),
    "person_detect": ("set_person_detect", "Person detection", "The robot's own person detection.", False),
}
OFF_IN_APP = "the panel only switches it on; switch it off in the Yarbo app"
NOT_MINI = "on this model the Yarbo app's child lock is a lock in the phone; the robot takes it only on a Yarbo Mini"
MODEL_UNKNOWN = "the panel can't tell this robot's model, and the robot takes it only on a Yarbo Mini"


def _switch_shown(key: str, raw):
    """A protection as the page shows it: True, False or None (not known). Person detection is on at 1 and off at 0
    ([static read]); any other value is not known."""
    if key == "person_detect":
        return True if raw == 1 and type(raw) is int else False if raw == 0 and type(raw) is int else None
    return raw if isinstance(raw, bool) else None


def switches_now(rec, now: float | None = None) -> dict:
    """{key: True / False / None} as the robot last reported them within the Robot online limit."""
    now = now or time.time()
    out = {}
    for key in SWITCHES:
        value, age = rec.device_setting(key, now)
        out[key] = _switch_shown(key, value) if age is not None and 0 <= age < control.ONLINE_S else None
    return out


def switch_fields(values: dict, mini: bool | None, plan_busy: str | None) -> list[dict]:
    """The rows for the Protections card, each with why it can't be changed now (`why`) or None. plan_busy: why a plan
    may be under way (open, the robot's planning flag, a start still settling, or its state unknown), None when idle:
    Sentry Mode and the child lock switch on only then."""
    rows = []
    for key, (cmd, label, help_, both) in SWITCHES.items():
        v = values.get(key)
        why = None
        if v is None:
            why = "the robot has not reported it"
        elif key == "child_lock" and mini is not True:
            why = NOT_MINI if mini is False else MODEL_UNKNOWN
        elif not both and v is True:
            why = OFF_IN_APP
        elif cmd in control.LOCKS_ON and v is False and plan_busy:
            why = f"{plan_busy}: switch it on once the robot is idle"
        rows.append({"key": key, "label": label, "help": help_, "value": v, "why": why, "type": "bool",
                     "both_ways": both, "untested": cmd in control.UNPROVED})
    return rows


_ONOFF = {True: "on", False: "off", None: "at a value the panel doesn't know"}


def _wire(key: str, on: bool) -> dict:
    return {"state": 1} if key == "person_detect" else {"state": on}


async def save_switches(rec, controller, lock: asyncio.Lock, changes: dict, expect: dict | None, read, *,
                        mini: bool | None, plan_busy, confirmed: bool,
                        readback_s: float = READBACK_S, read_every_s: float = READ_EVERY_S) -> dict:
    """Switch the robot's protections. changes: {key: True/False}. plan_busy: () -> why a plan may be under way, or
    None (switch_fields). confirmed: the page asked with its confirm, needed for every change (ADR 0024).
    Raises Refused before anything is sent and ValueError for bad input. Sent in SWITCHES' order; each must be reported
    after the save. On a refusal or a mismatch the ones that took are put back, except person detection, which is
    never switched off from here: the result's `kept_on` names it, and rollback_ok then speaks for the rest only.
    Every outcome is an event."""
    store = controller.store
    if not isinstance(changes, dict) or not changes or not set(changes) <= set(SWITCHES):
        raise ValueError(f"changes: some of {', '.join(SWITCHES)}")
    if any(not isinstance(v, bool) for v in changes.values()):
        raise ValueError("each change: true or false")
    if not confirmed:
        raise ValueError("the robot's protections are switched only after the page's confirm (confirm: true)")
    async with lock:
        try:
            await read()
        except Exception:
            pass                                    # the last report, if it is recent enough, will do
        before = switches_now(rec)
        rows = {f["key"]: f for f in switch_fields(before, mini, plan_busy())}
        for k, v in (expect or {}).items():
            if k in changes and before.get(k) != v:
                raise Refused("the robot's protections changed since the page read them; check them and save again")
        want = {k: v for k, v in changes.items() if before[k] != v}
        if not want:
            return {"ok": True, "unchanged": True, "fields": list(rows.values())}
        for k, v in want.items():
            if rows[k]["why"]:
                raise Refused(f"{rows[k]['label']}: {rows[k]['why']}")
            if not SWITCHES[k][3] and v is False:
                raise Refused(f"{rows[k]['label']}: {OFF_IN_APP}")
        order = [k for k in SWITCHES if k in want]
        problem, sent = None, []
        for k in order:
            p, went, taken = await _send(controller, [_wire(k, want[k])], SWITCHES[k][0])
            if not went:
                if not sent:
                    raise Refused(p)                # refused before anything went out
                problem = p
                break
            if not taken:
                problem = p
                break
            sent.append(k)
        if not sent:
            store.event("protections_failed", problem)
            return {"ok": False, "error": problem, "fields": None}
        seen = await _read_back(rec, read, {k: want[k] for k in sent}, readback_s, read_every_s,
                                shown=_switch_shown) or {}
        # A report the recorder could not read (None) says nothing about the switch: unreported, not a mismatch.
        unreported = [k for k in sent if seen.get(k) is None]
        bad = [k for k in sent if seen.get(k) is not None and seen[k] != want[k]]
        what = ", ".join(f"{SWITCHES[k][1]} {'on' if want[k] else 'off'}" for k in sent)
        if not problem and not bad and not unreported and len(sent) == len(order):
            store.event("protections_written", what)
            return {"ok": True, "fields": switch_fields({**before, **seen}, mini, plan_busy())}
        error = problem
        if bad:
            kept = "the robot kept " + ", ".join(f"{SWITCHES[k][1].lower()} {_ONOFF[seen[k]]}" for k in bad)
            error = f"{error}; {kept}" if error else kept
        if unreported:
            error = ((error + "; ") if error else "") + "the robot did not report " + ", ".join(
                SWITCHES[k][1].lower() for k in unreported) + " after the save, so what it has is not known"
            store.event("protections_unverified", error)
            return {"ok": False, "unverified": True, "rollback_ok": False, "error": error, "fields": None}
        # Put back the ones the robot took, in reverse; never person detection off.
        took = [k for k in sent if seen.get(k) == want[k]]
        back = [k for k in reversed(took) if SWITCHES[k][3]]
        kept_on = [k for k in took if not SWITCHES[k][3]]
        problem_back = None
        for k in back:
            p, went, taken = await _send(controller, [_wire(k, before[k])], SWITCHES[k][0])
            if p:
                problem_back = p
                break
        seen_back = (await _read_back(rec, read, {k: before[k] for k in back}, readback_s, read_every_s,
                                      shown=_switch_shown) or {}) if back else {}
        ok_back = problem_back is None and all(seen_back.get(k) == before[k] for k in back)
        # kept_on: switched on by this save and left on (person detection): the put-back is partial, and says so.
        stays = "; person detection stays on (the panel never switches it off)" if kept_on else ""
        store.event("protections_failed", f"{error}; " + ("the old settings were put back" if ok_back
                                                          else "the old settings could not be put back") + stays)
        now = {**before, **seen, **seen_back}
        return {"ok": False, "error": error, "rollback_ok": ok_back, "kept_on": kept_on,
                "fields": switch_fields(now, mini, plan_busy()) if ok_back else None}
