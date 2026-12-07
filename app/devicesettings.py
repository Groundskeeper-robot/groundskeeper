"""The robot's sound (ADR 0024; docs/dev/protocol.md → Device settings): read from its state, saved with
`set_sound_param` as the Yarbo app sends it, read back from its state, and put back on a mismatch.

What the app does ([static read] app 3.20.2): sound on/off and the volume go together, `{enable, vol, mode: 0}`, with
the one not changed sent as the robot has it; the voice goes alone, `{voice_locale}`. The robot answers each (state 0
is success) and reports the settings in StateMSG (`enable_sound`, `volume` 0.0 to 1.0, `voice_locale`). Whether the
reply carries the new values is not known, so the panel reads them back from the robot's state, as ADR 0024 says.

Everything goes out through the controller (control.DEVICE: a person only, the map-writing switch and the route,
anywhere the robot is) and so into the control log; one sound save at a time. The page shows the volume as a whole
percentage, as the app does (it sends hundredths)."""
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
        row = {"key": key, "label": label, "help": help_, "value": values.get(key), "why": None}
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
        if key == "voice_locale" and v not in control.VOICES:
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


async def _send(controller, msgs: list[dict]) -> tuple[str | None, int, int]:
    """Send each message and wait for its reply: (the first problem or None, how many went out, how many of those the
    robot did not refuse). Stops at the first that was refused before it went, or that the robot refused (a reply
    with a state other than 0: the app takes that as nothing changed). No reply is not a refusal: the read-back
    decides."""
    went = taken = 0
    for args in msgs:
        r = await controller.send("set_sound_param", args, actor="user")
        if not r.get("sent"):
            return r.get("refused") or r.get("error") or "not sent", went, taken
        went += 1
        if r.get("confirmed") is False:
            return r.get("confirm") or "the robot refused it", went, taken
        taken += 1
    return None, went, taken


async def _read_back(rec, read, want: dict, since: float, timeout: float, every: float) -> dict | None:
    """What the robot reports of `want`'s keys after `since` (the volume as a percentage), once it all matches `want`
    or the time is up; None when it reported none of them after `since`."""
    end = time.time() + timeout
    seen: dict | None = None
    while True:
        try:
            await read()
        except Exception:
            pass                                    # no answer to this read: the next one, or the time, decides
        fresh = {k: rec.device[k][0] for k in want if k in rec.device and rec.device[k][1] > since}
        if fresh:
            seen = {**(seen or {}), **fresh}
            if "volume" in fresh:
                seen["volume"] = percent(fresh["volume"])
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
        sent_at = time.time()
        msgs = messages(before, want)
        problem, went, taken = await _send(controller, msgs)
        if not went:
            raise Refused(problem)                  # refused before the first send: nothing went out
        if problem and not taken:
            # The robot refused the first message: by its answer nothing changed, and nothing more was sent.
            store.event("sound_failed", problem)
            return {"ok": False, "error": problem, "fields": None}
        seen = await _read_back(rec, read, want, sent_at, readback_s, read_every_s)
        if seen is None and not problem:
            store.event("sound_unverified", "saved, but the robot did not report its sound settings after it")
            return {"ok": False, "unverified": True,
                    "error": "the robot did not report its sound settings after the save", "fields": None}
        after = {**before, **(seen or {})}
        bad = _differs(want, after)
        if not bad and not problem:
            store.event("sound_written", ", ".join(f"{LABELS[k][0]} {before[k]} → {want[k]}" for k in want))
            return {"ok": True, "fields": fields(after)}
        # The robot did not keep them, or refused part: put back what it changed, then read it back again.
        error = problem or "the robot kept " + ", ".join(
            f"{LABELS[k][0].lower()} {after.get(k)} instead of {want[k]}" for k in bad)
        back = {k: before[k] for k in want}
        # From what the robot has now; a value it did not report is taken as before (the pair goes whole).
        undo = messages({k: before[k] if after.get(k) is None else after[k] for k in KEYS}, back)
        back_at = time.time()
        problem_back = (await _send(controller, undo))[0] if undo else None
        seen_back = await _read_back(rec, read, back, back_at, readback_s, read_every_s) if undo else {}
        now = {**after, **(seen_back or {})}
        ok_back = problem_back is None and seen_back is not None and not _differs(back, now)
        store.event("sound_failed", f"{error}; " + ("the old settings were put back" if ok_back
                                                     else "the old settings could not be put back"))
        return {"ok": False, "error": error, "rollback_ok": ok_back, "fields": fields(now) if ok_back else None}
