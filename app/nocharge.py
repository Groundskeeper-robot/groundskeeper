"""No-charging periods: add, change, switch and delete them as the Yarbo app does (ADR 0029; #324).

[static read] app 3.20.2 (docs/dev/protocol.md → No-charging periods): `save_no_charge_period {id, start_time,
end_time, enable, timezone}` adds a period (the lowest free id from 1) or changes one, one period a message;
`enable_no_charge_period {id, enable}` switches one; `del_no_charge_period {id}` deletes one; each answered within
15 s, after which the app reads the list again (`read_no_charge_period`). Times are "HH:MM:00", daily; an end before
the start runs into the next day. `timezone` is the saving device's UTC offset ("-5:00", "+5:30"). A new period
from the panel carries the offset of its own local time (the clock its schedule windows run on) at that moment, and
none is added while that zone isn't set (zone_problem); a change keeps the period's own offset.

ADR 0029: a person only, behind the map-writing switch, on the charger, with no plan open, and only with a head the
app offers the page for (control.check, control.period_problem). The list is kept as a version before the send, read
again after it, and the one period compared: a change that didn't take is saved back as it was; an added period that
reads back wrong is deleted; a period still listed after a delete is reported, never sent again. Each write is marked
"untested on a robot" (control.UNPROVED) until its first proof on a disabled period at a free id.
"""
import asyncio
import os
import re
import time

from . import control
from .scheduler import _utc_offset
from .devicesettings import Refused, _send

READBACK_TRIES = 3          # reads of the list after a send, a few seconds apart, until the period matches
READBACK_EVERY_S = 3.0
VERSION_KIND = "no_charge_periods"
OPS = ("add", "change", "switch", "delete")
_HHMM = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def offset_text(minutes: int) -> str:
    """A UTC offset in minutes as the app writes it: "-5:00", "+5:30", "+0:00" (hours unpadded)."""
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60}:{abs(minutes) % 60:02d}"


def panel_offset(ts: float | None = None) -> str:
    """This panel's UTC offset now, as the app writes it."""
    lt = time.localtime(ts if ts is not None else time.time())
    return offset_text(round((lt.tm_gmtoff or 0) / 60))


def zone_problem() -> str | None:
    """Why a new period can't take this panel's time zone, or None. A container with no `TZ` runs on UTC whatever
    the yard's clock: a period saved at "+0:00" there would hold charging at the wrong hours. A panel really on UTC
    sets TZ=UTC; one whose clock comes from a mounted /etc/localtime has a non-zero offset."""
    if os.environ.get("TZ") or panel_offset() != "+0:00":
        return None
    return "the panel's time zone isn't set (it runs on UTC); set TZ in its environment, or add the period in the Yarbo app"


def _hhmm(v, what: str) -> str:
    if not isinstance(v, str) or not _HHMM.fullmatch(v.strip()):
        raise ValueError(f"{what}: a time as HH:MM")
    return v.strip()


def period_args(pid: int, start: str, end: str, enable: bool, timezone: str) -> dict:
    """One save_no_charge_period message, exactly as the app builds it."""
    return {"id": pid, "start_time": f"{start}:00", "end_time": f"{end}:00", "enable": enable, "timezone": timezone}


def free_id(periods: list[dict]) -> int:
    """The lowest id from 1 that no period has, as the app picks it."""
    used = {p.get("id") for p in periods}
    n = 1
    while n in used:
        n += 1
    return n


def _same(p: dict | None, start: str, end: str, enable: bool, off: int | None = None) -> bool:
    """The period as listed is this one: its times, its switch and, when `off` is given, its UTC offset (minutes)."""
    return (bool(p) and p.get("start") == start and p.get("end") == end and p.get("enabled") is enable
            and (off is None or p.get("utc_offset_min") == off))


def _find(periods, pid):
    return next((p for p in periods or [] if p.get("id") == pid), None)


def words(start: str, end: str) -> str:
    """What a period means, as the confirm and the log say it."""
    return f"{start} to {end}" + (" (ends the next day)" if end < start else "")


async def _read(rec, tries: int, every: float, check) -> list | None:
    """Read the list up to `tries` times until check(list) holds; the last list the robot answered with (None: no
    answer at all)."""
    last = None
    for i in range(tries):
        try:
            got = await rec.read_no_charge_periods(strict=True)
        except Exception:               # the link dropped after the send: no answer, so the write is unverified
            got = None
        if got is not None:
            last = got
            if check(got):
                return got
        if i + 1 < tries:
            await asyncio.sleep(every)
    return last


async def save(rec, controller, lock, op: str, body: dict, tries: int = READBACK_TRIES,
               every: float = READBACK_EVERY_S) -> dict:
    """op: "add" {start, end, enable}, "change" {id, start, end, expect}, "switch" {id, enable, expect}, "delete"
    {id, expect}. `expect` is the period as the page showed it ({start, end, enabled}); the robot's differing by now
    refuses the write. Raises Refused before anything is sent, ValueError for bad input; once sent, returns
    {ok, error, unverified, rollback_ok, periods}. Every outcome is an event."""
    store = controller.store
    if op not in OPS:
        raise ValueError("op: add, change, switch or delete")
    async with lock:
        before = await rec.read_no_charge_periods(strict=True)
        if before is None:
            raise Refused("the robot did not answer with its no-charging periods; try again")
        pid = body.get("id")
        old = None
        if op == "add":
            start, end = _hhmm(body.get("start"), "Starts"), _hhmm(body.get("end"), "Ends")
            enable = body.get("enable", True)
            if not isinstance(enable, bool):
                raise ValueError("Switched on: true or false")
            if start == end:
                raise ValueError("Starts and Ends: not the same time")
            if any(type(p.get("id")) is not int or p.get("id") < 1 for p in before):
                # free_id would pick an id the robot may already use, and the save would overwrite that period.
                raise Refused("the robot lists a period without a whole-number id; add it in the Yarbo app")
            zone = zone_problem()
            if zone:
                raise Refused(zone)
            pid, tz = free_id(before), panel_offset()
        else:
            if type(pid) is not int or pid < 1:
                raise ValueError("id: a period's id")
            old = _find(before, pid)
            if old is None:
                raise Refused(f"the robot has no period {pid} now; check the list and try again")
            exp = body.get("expect")
            # Its time zone too: a change keeps it, so one changed in the app since would save at an offset the
            # page didn't show.
            if not isinstance(exp, dict) or any(old.get(k) != exp.get(k)
                                                for k in ("start", "end", "enabled", "utc_offset_min")):
                raise Refused("the robot's no-charging periods changed since the page read them; check them and try again")
            if op != "delete" and (not old.get("start") or not old.get("end") or old.get("enabled") is None):
                # Nothing to put back from: a period the panel can't read is deleted here or changed in the app.
                raise Refused(f"period {pid} is one the panel can't read in full; delete it, or change it in the Yarbo app")
            start, end = old.get("start"), old.get("end")
            if op == "change":
                start, end = _hhmm(body.get("start"), "Starts"), _hhmm(body.get("end"), "Ends")
                if start == end:
                    raise ValueError("Starts and Ends: not the same time")
                off = old.get("utc_offset_min")
                if type(off) is not int:
                    raise Refused(f"period {pid}'s time zone can't be read, so it could not be put back if the change "
                                  "failed; change it in the Yarbo app")
                # A change keeps the period's own time zone (in the app's form), never the panel's: the hours mean
                # what they meant when it was saved.
                enable, tz = old["enabled"], offset_text(off)
            elif op == "switch":
                enable = body.get("enable")
                if not isinstance(enable, bool):
                    raise ValueError("enable: true or false")
        undo_change = None
        if op == "change":
            # What a change that reads back wrong is put back with, checked before anything goes: the period as it
            # was, at its own offset in the app's form (the robot may list it as "-05:00").
            undo_change = period_args(pid, old["start"], old["end"], old["enabled"], tz)
            if control.period_args_problem("save_no_charge_period", undo_change):
                raise Refused(f"period {pid} could not be put back if the change failed; change it in the Yarbo app")
        if op in ("add", "change"):
            cmd, args = "save_no_charge_period", period_args(pid, start, end, enable, tz)
        elif op == "switch":
            cmd, args = "enable_no_charge_period", {"id": pid, "enable": enable}
        else:
            cmd, args = "del_no_charge_period", {"id": pid}
        store.save_version(VERSION_KIND, before)            # the list as it was, kept before the send
        problem, went, taken = await _send(controller, [args], cmd)
        if not went:
            raise Refused(problem)
        if op == "add":
            what = f"added period {pid}, {words(start, end)}" + ("" if enable else ", switched off")
        elif op == "change":
            what = f"period {pid} → {words(start, end)}"
        elif op == "switch":
            what = f"period {pid} switched {'on' if enable else 'off'}"
        else:
            what = f"period {pid} deleted"
        if cmd in control.UNPROVED:
            what += " (untested on a robot)"          # every outcome's event keeps the mark (ADR 0029)
        if problem and not taken:
            # The robot refused it: by its answer nothing changed, and nothing more is sent.
            store.event("no_charge_failed", f"{what}: {problem}")
            return {"ok": False, "error": problem, "periods": before}
        if op == "delete":
            after = await _read(rec, tries, every, lambda ps: _find(ps, pid) is None)
            if after is None:
                return _unverified(store, what, "the robot did not answer with its periods after the delete")
            if _find(after, pid) is not None:
                # Never sent again: a second delete of a period the robot kept would be a guess at why.
                error = "the period is still listed after the delete; the panel does not send it again"
                store.event("no_charge_failed", f"{what}: {error}")
                return {"ok": False, "error": error, "periods": after}
            store.event("no_charge_written", what)
            return {"ok": True, "periods": after}
        # A save is judged by the offset it sent too; a switch by the period's own (it sends none).
        want_off = _utc_offset(tz) if op in ("add", "change") else old.get("utc_offset_min")
        after = await _read(rec, tries, every, lambda ps: _same(_find(ps, pid), start, end, enable, want_off))
        if after is None:
            return _unverified(store, what, "the robot did not answer with its periods after the save")
        got = _find(after, pid)
        if _same(got, start, end, enable, want_off):
            store.event("no_charge_written", what)
            return {"ok": True, "periods": after}
        # Not as sent. An add is taken back by deleting it; a change or switch by sending the old period back.
        error = problem or ("the robot did not list the period" if got is None else
                            f"the robot lists {words(got.get('start') or '?', got.get('end') or '?')}, "
                            f"{'on' if got.get('enabled') else 'off'}, instead")
        if op == "add" and got is None:
            # Never deleted on a guess: a period under an id the panel didn't send is reported, not taken back.
            known = {p.get("id") for p in before}
            new = [p.get("id") for p in after if p.get("id") not in known]
            if new:
                error = f"the robot listed a new period under id {', '.join(map(str, new))} instead; check it"
                store.event("no_charge_failed", f"{what}: {error}")
                return {"ok": False, "error": error, "rollback_ok": False, "periods": after}
            store.event("no_charge_failed", f"{what}: {error}; nothing to take back")
            return {"ok": False, "error": error, "rollback_ok": True, "periods": after}
        if op == "add":
            undo = ("del_no_charge_period", {"id": pid})
            done = lambda ps: _find(ps, pid) is None                                      # noqa: E731
        else:
            undo = (("enable_no_charge_period", {"id": pid, "enable": old["enabled"]}) if op == "switch"
                    else ("save_no_charge_period", undo_change))
            done = lambda ps: _same(_find(ps, pid), old["start"], old["end"], old["enabled"],  # noqa: E731
                                    old.get("utc_offset_min"))
        try:
            problem_back = (await _send(controller, [undo[1]], undo[0]))[0]
        except Exception as exc:          # noqa: BLE001 - reported, never retried
            problem_back = str(exc) or "the put-back could not be sent"
        back = await _read(rec, tries, every, done)
        ok_back = problem_back is None and back is not None and done(back)
        store.event("no_charge_failed", f"{what}: {error}; " + ("put back" if ok_back else "could not be put back"))
        return {"ok": False, "error": error, "rollback_ok": ok_back, "periods": back if back is not None else after}


def _unverified(store, what, error) -> dict:
    store.event("no_charge_unverified", f"{what}: {error}")
    return {"ok": False, "unverified": True, "rollback_ok": False, "error": error, "periods": None}
