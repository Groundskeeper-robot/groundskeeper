"""The scheduler (spec §8). The panel owns scheduling; the robot keeps schedules only if the Yarbo app saves one, and
then they start without the run rules, so the panel reads them (robot_schedules) and warns, but never writes them.

A window is "plan P may run on these days between HH:MM and HH:MM". A window whose end is earlier than its
start crosses midnight and ends the next morning (#241); such a night belongs to the day it starts on: its day in the list,
its one outcome, its skip and its notification all name the evening it began. Inside a window the gates are evaluated every
minute; when they all pass the scheduler raises a pending start (notify-to-confirm by default). A window that ends
without passing is logged as skipped with the reasons. If the panel is down, nothing runs (the stated trade-off).

A snow window may also have start conditions (app/startconds.py, #156): until they are met it waits quietly, and
only conditions met on measured readings, without a break for AUTO_HOLD_S, let an auto-start window start by itself
(otherwise it asks). A snow window set to repeat may start again the same day only after a clear that finished its
plan since its last start, its conditions seen unmet after that clear and met again, and at least REPEAT_GAP_S after
the last start: readings that flap around a threshold, or a clear that never finishes, never start it again.
"""
import json
import logging
import re
import time
import uuid
from datetime import datetime, timedelta

from . import heads, startconds, why

log = logging.getLogger(__name__)

PENDING_TTL_S = 30 * 60
REPEAT_GAP_S = startconds.REPEAT_GAP_S
DAY_BITS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")    # read_schedules' week_day: bit 0 = Sunday (map-writes.md)
PATROL_TYPE = 4               # read_schedules' schedule_type for a Smart Cover patrol ([static read], tentative; #321)


def robot_schedules(reply) -> list[dict] | None:
    """The robot's own schedules from a read_schedules reply (None = no usable answer). The panel never writes them
    (design §8.1): one saved in the Yarbo app starts mows without the run rules, so the Schedule page warns about it.
    Times are the robot's UTC "HH:MM:SS", shown as they are. `patrol`: a Smart Cover patrol schedule (`schedule_type`
    4; [static read] app 3.20.2, the decoding tentative: docs/dev/protocol.md → Smart Cover), listed apart (#321)."""
    if not isinstance(reply, dict) or reply.get("state") not in (None, 0):
        return None
    data = reply.get("data")
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        mask = it.get("week_day") if isinstance(it.get("week_day"), int) else 0
        out.append({"id": it.get("id"), "name": str(it.get("name") or ""), "enabled": bool(it.get("enable")),
                    "plan_id": it.get("plan_id"), "days": [d for i, d in enumerate(DAY_BITS) if mask >> i & 1],
                    "start_utc": it.get("start_time"), "end_utc": it.get("end_time"),
                    "patrol": type(it.get("schedule_type")) is int and it.get("schedule_type") == PATROL_TYPE})
    return out


def snow_switches(reply) -> dict | None:
    """The app's two snow schedule switches from a read_global_params reply ([static read] app 3.20.2; ADR 0016):
    Snowfall Notification (`enable_weather_schedule`) and Automatically Schedules (`enable_no_notice`), which the app
    shows only while the first is on and says creates schedules by itself. None = no usable answer; a key missing or
    not a bool is None (unknown). `creates_schedules`: both on (True), either off (False), otherwise unknown."""
    if not isinstance(reply, dict) or reply.get("state") not in (None, 0):
        return None
    data = reply.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    if not isinstance(data, dict):
        return None
    notify, auto = (data.get(k) if isinstance(data.get(k), bool) else None
                    for k in ("enable_weather_schedule", "enable_no_notice"))
    creates = True if notify and auto else False if notify is False or auto is False else None
    return {"snowfall_notification": notify, "automatically_schedules": auto, "creates_schedules": creates}


def _hhmm(value) -> str | None:
    """"HH:MM:SS" (or "H:MM", "HH:MM") as "HH:MM"; None for anything else."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", value.strip()) if isinstance(value, str) else None
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    return f"{int(m[1]):02d}:{int(m[2]):02d}"


def _utc_offset(value) -> int | None:
    """A period's "timezone", "-5:00" or "+5:30" (the phone's UTC offset when it was saved), in minutes; None for
    an empty or unreadable one."""
    m = re.fullmatch(r"([+-]?)(\d{1,2})(?::?(\d{2}))?", value.strip()) if isinstance(value, str) else None
    if not m or int(m[2]) > 14 or int(m[3] or 0) > 59:
        return None
    minutes = int(m[2]) * 60 + int(m[3] or 0)
    return -minutes if m[1] == "-" else minutes


def no_charge_periods(reply) -> list[dict] | None:
    """The robot's no-charging periods from a read_no_charge_period reply (None = no usable answer; [] = none).
    Each is daily (protocol.md); one whose end is before its start runs into the next day. A person may change them
    from Robot → Settings → Charging (app/nocharge.py, ADR 0029). `judged` is False when a time or the offset can't be read, or start and end are equal: such a period is
    listed but never used to say the robot is in one. A missing `enable` is on, as the app reads it; one that is
    neither a bool nor a whole number is not known (`enabled` None) and not judged either."""
    if not isinstance(reply, dict) or reply.get("state") not in (None, 0):
        return None
    data = reply.get("data")
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        start, end, offset = _hhmm(it.get("start_time")), _hhmm(it.get("end_time")), _utc_offset(it.get("timezone"))
        on = it.get("enable", True)
        # None (not known) for any other type ("true", 1.0): shown as "?", never judged
        enabled = on if isinstance(on, bool) else bool(on) if isinstance(on, int) else True if on is None else None
        out.append({"id": it.get("id"), "start": start, "end": end, "enabled": enabled,
                    "next_day": bool(start and end and end < start),
                    "utc_offset_min": offset, "timezone": str(it.get("timezone") or ""),
                    "judged": bool(start and end and start != end and offset is not None and enabled is not None)})
    return out


def _period_end(p: dict, ts: float) -> float | None:
    """The time the enabled, judged period `p` ends if `ts` is inside it, else None."""
    if not (p.get("enabled") and p.get("judged")):
        return None
    sh, sm = map(int, p["start"].split(":"))
    eh, em = map(int, p["end"].split(":"))
    start, end = (sh * 60 + sm) * 60, (eh * 60 + em) * 60
    local = (ts + p["utc_offset_min"] * 60) % 86400          # seconds since midnight at the period's own offset
    inside = start <= local < end if start < end else (local >= start or local < end)
    return ts + (end - local) % 86400 if inside else None


def no_charge_until(periods: list[dict] | None, ts: float) -> float | None:
    """When the no-charging time that `ts` is inside ends (epoch seconds), joining periods that overlap or touch;
    None when `ts` is in no enabled period. Capped at two days, for periods that cover the whole day between them."""
    until = ts
    for _ in range(2 * len(periods or []) + 2):
        ends = [e for e in (_period_end(p, until) for p in periods or []) if e is not None]
        if not ends or until - ts >= 2 * 86400:
            break
        until = max(ends)
    return until if until > ts else None


HEADS = {"mower": set(heads.ids(group="mower")), "snow": set(heads.ids(group="snow")), "any": None}   # app/heads.py
# The heads a window may run with: a snow window also runs with the Plower (ADR 0016), which HEADS above leaves out,
# so its runs are not counted, worded or maintained as the Snow Blower's.
WINDOW_HEADS = {"mower": set(heads.ids(window="mower")), "snow": set(heads.ids(window="snow")), "any": None}


def new_window(**kw) -> dict:
    w = {"id": uuid.uuid4().hex[:8], "name": "", "enabled": True, "days": [1, 4], "start": "09:00", "end": "14:00",
         "plan_id": None, "head": "mower", "auto_start": False, "conditions": None, "repeat": False}
    w.update({k: v for k, v in kw.items() if k in w})
    return w


def validate(w: dict) -> dict:
    out = new_window(**w)
    out["id"] = w.get("id") or out["id"]
    out["days"] = sorted({int(d) for d in out["days"] if 0 <= int(d) <= 6})
    for key in ("start", "end"):
        hh, mm = str(out[key]).split(":")
        if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
            raise ValueError(f"bad {key} time")
        out[key] = f"{int(hh):02d}:{int(mm):02d}"
    if out["start"] == out["end"]:
        raise ValueError("a window can't start and end at the same time")
    if out["head"] not in HEADS:
        raise ValueError("head must be mower, snow or any")
    out["plan_id"] = int(out["plan_id"]) if out["plan_id"] is not None else None
    out["enabled"], out["auto_start"] = bool(out["enabled"]), bool(out["auto_start"])
    out["conditions"] = startconds.validate(out["conditions"])
    if out["conditions"] and out["head"] != "snow":
        raise ValueError("start conditions are for snow windows only")
    if not isinstance(out["repeat"], bool):
        raise ValueError("repeat: true or false")
    if out["repeat"] and not out["conditions"]:
        raise ValueError("a window repeats only on start conditions (it would start again at once)")
    return out


def crosses_midnight(w: dict) -> bool:
    return w["end"] < w["start"]


def _span(w: dict, day: datetime) -> tuple[datetime, datetime]:
    """The occurrence that starts on `day`'s date: its start and end, wall-clock times (an overnight one ends the next
    day; on the night the clocks change it is an hour longer or shorter)."""
    hh, mm = map(int, w["start"].split(":"))
    ehh, emm = map(int, w["end"].split(":"))
    start = day.replace(hour=hh, minute=mm, second=0, microsecond=0)
    end = day.replace(hour=ehh, minute=emm, second=0, microsecond=0)
    if crosses_midnight(w):
        end = (day + timedelta(days=1)).replace(hour=ehh, minute=emm, second=0, microsecond=0)
    return start, end


def active_occurrence(w: dict, now: datetime) -> str | None:
    """The date key (YYYY-MM-DD) of the window occurrence containing `now` (local time), or None. An overnight
    occurrence's key is the date it started on, so 02:00 on Tuesday is in Monday's window."""
    if not w.get("enabled"):
        return None
    for d in (0, -1) if crosses_midnight(w) else (0,):
        day = now + timedelta(days=d)
        if day.weekday() not in w["days"]:
            continue
        start, end = _span(w, day)
        if start <= now < end:
            return day.strftime("%Y-%m-%d")
    return None


def occurrence_date(w: dict, now: datetime) -> str:
    """The date key a window's outcome is logged under now: its running occurrence's, else today's."""
    return active_occurrence(w, now) or now.strftime("%Y-%m-%d")


def ended_occurrence(w: dict, now: datetime) -> str | None:
    """The date key of the window's latest occurrence that has ended by `now`, or None (none in the last week)."""
    for d in range(0, -8, -1):
        day = now + timedelta(days=d)
        if day.weekday() in w["days"] and _span(w, day)[1] <= now:
            return day.strftime("%Y-%m-%d")
    return None


def next_span(w: dict, now: datetime) -> tuple[datetime, datetime] | None:
    """The occurrence running now or the next one: (start, end), with start no earlier than `now`."""
    if not w.get("enabled") or not w["days"]:
        return None
    for d in range(-1 if crosses_midnight(w) else 0, 8):
        day = now + timedelta(days=d)
        if day.weekday() not in w["days"]:
            continue
        start, end = _span(w, day)
        if end > now:
            return max(start, now), end
    return None


def next_occurrence(w: dict, now: datetime) -> datetime | None:
    span = next_span(w, now)
    return span[0] if span else None


class Scheduler:
    def __init__(self, store):
        self.store = store
        self.last_eval: dict[str, dict] = {}   # window id -> {"at", "checks", "verdict"}
        # window id -> the ts of the start after which its conditions were seen unmet (a repeat needs it). In memory:
        # after a restart a repeating window waits to see them unmet again, the quiet direction.
        self._unmet_after: dict[str, float] = {}
        # window id -> since when its conditions have been met on measured readings without a break (an auto-start
        # waits startconds.AUTO_HOLD_S of it); and the window occurrences whose conditions were met at some point.
        # Both in memory: a restart waits again.
        self._met_since: dict[str, float] = {}
        self._met_seen: set[str] = set()
        # window id -> the date key of the occurrence the last tick found it in. raise_pending and auto_start log their
        # outcome under it (occurrence), not under a date worked out again after the checks' awaits: an overnight
        # window whose end passed meanwhile would otherwise log under the next night's date and lose it.
        self.acting: dict[str, str] = {}

    def occurrence(self, w: dict, now: datetime) -> str:
        """The date key a start or confirmation for `w` belongs to: the occurrence its tick was acting in."""
        return self.acting.get(w["id"]) or occurrence_date(w, now)

    def _conditions(self, w: dict, conditions) -> dict:
        """A window's conditions now; reading them failing is unmet (it waits), never an error for every window."""
        if conditions is not None:
            try:
                return conditions(w)
            except Exception:
                log.exception("reading the start conditions of window %s failed", w.get("id"))
        return startconds.evaluate(w["conditions"], {})

    def windows(self) -> list[dict]:
        return self.store.setting("schedule_windows", []) or []

    def save_windows(self, windows: list[dict]) -> list[dict]:
        clean = [validate(w) for w in windows]
        self.store.set_setting("schedule_windows", clean)
        return clean

    def pending(self) -> dict | None:
        p = self.store.setting("schedule_pending")
        if p and time.time() - p["created"] > PENDING_TTL_S:
            self.store.log_schedule(p["window_id"], p["date"], "expired", {"note": "not confirmed in 30 min"})
            self.store.set_setting("schedule_pending", None)
            return None
        return p

    def clear_pending(self) -> None:
        self.store.set_setting("schedule_pending", None)

    async def tick(self, now: datetime, head_type, evaluate, raise_pending, auto_start, on_skip=None,
                   conditions=None) -> None:
        """evaluate(window) -> (ok, checks, reason) (async); raise_pending(window, checks) and auto_start(window);
        on_skip(window, reasons) when a window ends without a start (async, optional); conditions(window) -> a
        startconds.evaluate result (sync, optional: without it a window with conditions never finds them met)."""
        for w in self.windows():
            date = active_occurrence(w, now)
            if date is None:
                # Window just ended without a decision: log a skip with the last reasons we saw, under the date the
                # occurrence started on (the evening before, for one that crossed midnight).
                self._unmet_after.pop(w["id"], None)
                self._met_since.pop(w["id"], None)
                ended = ended_occurrence(w, now)
                if ended is None:
                    continue
                key = f"{w['id']}:{ended}"
                ev = self.last_eval.pop(key, None)
                self._met_seen.discard(key)
                if ev and w.get("enabled") and not self.store.schedule_last(w["id"], ended):
                    self.store.log_schedule(w["id"], ended, "skipped",
                                            {"reason": ev["reason"], "why": ev.get("why") or []})
                    if on_skip:
                        await on_skip(w, ev.get("why") or [], ev.get("reason") or "")
                continue
            key = f"{w['id']}:{date}"
            self.acting[w["id"]] = date
            last = self.store.schedule_last(w["id"], date)
            done = last["outcome"] if last else None
            again = done in ("started", "confirmed") and bool(w.get("repeat") and w.get("conditions"))
            if done in ("started", "pending", "confirmed", "dismissed", "expired", "skipped", "failed") and not again:
                continue
            wanted = WINDOW_HEADS[w["head"]]
            if wanted is not None and head_type is not None and int(head_type) not in wanted:
                if not again:
                    self.last_eval[key] = {"at": time.time(), "checks": [], "ok": False,
                                           "reason": f"attached head is not a {w['head']} head",
                                           "why": [why.wrong_head(w["head"])]}
                continue
            cond = None
            if w.get("conditions"):
                cond = self._conditions(w, conditions)
                t = time.time()
                if cond["met"] and cond["measured_only"]:
                    self._met_since.setdefault(w["id"], t)
                else:
                    self._met_since.pop(w["id"], None)
                if again:
                    # A repeat needs a clear that finished its plan since the last start, and the conditions seen
                    # unmet after it: readings that flap around a threshold never start the robot again.
                    clear = self.store.last_clear_end()
                    if not cond["met"] and clear is not None and clear > last["ts"]:
                        self._unmet_after[w["id"]] = last["ts"]
                    if not cond["met"] or self._unmet_after.get(w["id"]) != last["ts"] or t - last["ts"] < REPEAT_GAP_S:
                        self.last_eval[key] = {"at": t, "checks": [], "ok": False, "conditions": cond,
                                               "reason": startconds.REPEAT_WAIT, "why": [why.repeat_waiting()]}
                        continue
                if not cond["met"]:
                    # Once they were met in this window, the reason it didn't start then (a failed check) stays the
                    # window's reason, so a skip at its end still says so and notifies.
                    if key not in self._met_seen:
                        self.last_eval[key] = {"at": t, "checks": [], "ok": False, "conditions": cond,
                                               "reason": startconds.UNMET, "why": [why.conditions_unmet(cond)]}
                    continue
                self._met_seen.add(key)
                held = t - self._met_since.get(w["id"], t)
                if w.get("auto_start") and cond["measured_only"] and held < startconds.AUTO_HOLD_S:
                    self.last_eval[key] = {"at": t, "checks": [], "ok": False, "conditions": cond,
                                           "reason": startconds.HOLDING, "why": [why.conditions_holding(held)]}
                    continue
            ok, checks, reason = await evaluate(w)
            self.last_eval[key] = {"at": time.time(), "checks": checks, "ok": ok, "reason": reason, "conditions": cond,
                                   "why": [] if ok else why.from_window(checks, reason)}
            if not ok or self.pending():
                continue
            if w.get("auto_start") and (cond is None or cond["measured_only"]):
                await auto_start(w)
            else:
                await raise_pending(w, checks)

    def upcoming(self, now: datetime) -> list[dict]:
        out = []
        for w in self.windows():
            span = next_span(w, now)
            date = occurrence_date(w, now)
            key = f"{w['id']}:{date}"
            out.append({"window": w, "next": span[0].timestamp() if span else None,
                        "next_end": span[1].timestamp() if span else None,
                        "active": active_occurrence(w, now) is not None,
                        "today": self.store.schedule_outcome(w["id"], date),
                        "last_eval": self.last_eval.get(key)})
        out.sort(key=lambda x: x["next"] or 9e12)
        return out
