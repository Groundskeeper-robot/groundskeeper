"""One write sequence for the settings writers that save one record on the robot (docs/dev/map-writes.md → One write
sequence): the global settings (app/globalrecord.py), the dead-reckoning limits (app/lowcfd.py), the snow blower
settings (app/snowsettings.py) and a dead end's and a pathway's mow settings (app/mapwrite.py).

Under the map writer's lock, in this order:
1. the gate again (app/writegate.py, through the route's `check`), now that no other write can run;
2. the writer's own first refusal, if it has one (its feature still on a fresh map, say);
3. the record read fresh; a read that fails refuses the write;
4. the writer's save built from that read, with the change (bad input raises ValueError, a refusal WriteRefused);
   a change that changes nothing sends nothing;
5. the record as read kept in the panel's version history, before anything is sent;
6. a robot backup, for the writers that make one first;
7. the save, then a read-back compared with what was sent. A read-back that is still the record as it was is read
   once more (a late reply can hand back the old record);
8. on a mismatch the previous record is sent back and read back. Only that read-back decides whether it was put back
   (not the robot's reply to the put-back), and the result's `after` is the last read-back: the restored record
   when it could be read, otherwise the read that showed the mismatch (`rejected` is always the latter).
Every outcome after the send is an event: `<event>_written`, `<event>_failed` or `<event>_unverified`.

Areas' mow settings (app/areasettings.py) and an area's delete (app/areadelete.py) send more than one command and
keep their own sequences; plans (mapwrite.write_plan, delete_plan) write a list and keep theirs."""
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from .mapwrite import WriteRefused


@dataclass(frozen=True)
class Record:
    """One writer's record and how it is read, compared and put back.

    event: the prefix of its events. cmd: the save command (put back with the same command).
    read: async () -> (record, None) or (None, why); never raises.
    reading: what the refusal names when the first read fails ("could not read <reading> first (why)").
    wrong: (read-back, before, sent) -> the keys of the read-back that are wrong; empty when the save took.
    untouched: (read-back, before) -> True when the read-back is still the record as it was (looked at again).
    restore: before -> the put-back payload. restored: (read-back, before, put-back) -> True when it took.
    version: the version history's kind; keep: record -> what is kept there (the record itself by default).
    subject: what starts each event's detail ("pathway 3: "). thing: "previous <thing> restored" in the event.
    backup: what the robot backup made first is called, or None for no backup (then no `robot_backup` key).
    keep_after: a good save's read-back is kept as a version too. undo: a good save returns `undo`, the id of the
        version kept before it. check_hint: added to the `_unverified` event's detail.
    not_applied: (send result, note, what) -> (error, event detail): a read-back still the old record after the
        second look is reported as not applied and nothing is sent back. None: it is put back like any mismatch.

    Writers differ today in three ways that are kept as they are until decided (PROGRESS.md):
    reread: look again at a read-back that is still the old record. reread_replaces: the second look replaces the
        first (False: it counts only when it shows the save). rollback_route: the put-back may take another route if
        the write's is gone (MapWriter._send rollback=True). late_refusal: a refusal at the send itself (the robot
        left the charger while the backup was made) is returned as a failed result instead of raised."""
    event: str
    cmd: str
    read: Callable[[], Awaitable[tuple[dict | None, str | None]]]
    reading: str
    wrong: Callable[[dict, dict, dict], list]
    untouched: Callable[[dict, dict], bool]
    restore: Callable[[dict], dict]
    restored: Callable[[dict, dict, dict], bool]
    version: str
    keep: Callable[[dict], object] | None = None
    subject: str = ""
    thing: str = "settings"
    backup: str | None = None
    keep_after: bool = False
    undo: bool = False
    check_hint: str = ""
    not_applied: Callable[[dict, str, str], tuple[str, str]] | None = None
    reread: bool = True
    reread_replaces: bool = True
    rollback_route: bool = True
    late_refusal: bool = False


async def write(writer, rec: Record, prepare, check=None, first=None) -> dict:
    """Change one record. prepare: (record as read) -> (save, what) with `what` the change in words for the events,
    or None when nothing changes; raises ValueError for bad input and WriteRefused for a write that may not go.
    check: () -> the gate's reason to refuse, or None. first: async () -> the writer's own reason to refuse, or None,
    asked before the read. Raises WriteRefused before anything is sent; after the send it returns what happened."""
    async with writer.lock:
        why = check() if check else None            # the gate again, now that no other write can run
        if why:
            raise WriteRefused(why)
        if first:
            why = await first()
            if why:
                raise WriteRefused(why)
        before, err = await rec.read()
        if before is None:
            raise WriteRefused(f"could not read {rec.reading} first ({err})")
        new, what = prepare(before)
        if what is None:
            return {"ok": True, "unchanged": True, "before": before, "after": before}
        return await _save(writer, rec, before, new, what)


def _keep(rec: Record, record: dict):
    return rec.keep(record) if rec.keep else record


async def _save(writer, rec: Record, before: dict, new: dict, what: str) -> dict:
    store, at, failed = writer.store, rec.subject, f"{rec.event}_failed"
    store.save_version(rec.version, _keep(rec, before))                    # kept before anything is sent
    undo = {"undo": store.versions_like(rec.version)[0]["id"]} if rec.undo else {}
    extra = {"robot_backup": await writer.backup_first(rec.backup, rec.cmd)} if rec.backup is not None else {}
    try:
        sent = await writer._send(rec.cmd, new)
    except WriteRefused as exc:          # the robot left the charger (or a plan began) while the backup was made
        if not rec.late_refusal:
            raise
        store.event(failed, f"{at}not sent ({exc})")
        return {"ok": False, "error": f"not sent: {exc}", "before": before, **extra}
    if not sent["sent"]:
        store.event(failed, f"{at}not sent ({sent.get('error')})")
        return {"ok": False, "error": f"not sent ({sent.get('error')})", "before": before, **extra}
    note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
    after, err = await rec.read()
    if after is not None and rec.reread and rec.wrong(after, before, new) and rec.untouched(after, before):
        again, _ = await rec.read()                 # a late reply can hand back the old record: look again
        if again is not None and (rec.reread_replaces or not rec.wrong(again, before, new)):
            after = again
    if after is None:
        store.event(f"{rec.event}_unverified", f"{at}{what}; sent, but the read-back failed ({err}){rec.check_hint}")
        return {"ok": False, "unverified": True, "before": before, **extra,
                "error": f"sent, but could not read it back ({err}); reload to see what the robot has"}
    wrong = rec.wrong(after, before, new)
    if not wrong:
        if rec.keep_after:
            store.save_version(rec.version, _keep(rec, after))
        store.event(f"{rec.event}_written", f"{at}{what}{note}")
        return {"ok": True, "before": before, "after": after, "at": time.time(), **extra, **undo}
    if rec.not_applied and rec.untouched(after, before):    # the robot kept its record: nothing to put back
        error, detail = rec.not_applied(sent, note, what)
        store.event(failed, f"{at}{detail}")
        return {"ok": False, "error": error, "before": before, "after": after, **extra}
    old = rec.restore(before)
    await writer._send(rec.cmd, old, rollback=rec.rollback_route)
    restored, _ = await rec.read()
    rollback_ok = restored is not None and bool(rec.restored(restored, before, old))   # the read-back alone decides
    store.event(failed, f"{at}read back differs ({', '.join(wrong)}); previous {rec.thing} "
                        f"{'restored' if rollback_ok else 'NOT restored - check the app'}")
    return {"ok": False, "error": f"the robot kept different values for {', '.join(wrong)}", "before": before,
            "after": restored if restored is not None else after, "rejected": after, "rollback_ok": rollback_ok,
            **extra}
