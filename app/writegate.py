"""The one gate every write to the robot passes (ADR 0017; AGENTS.md → Safety): map writing switched on, the cloud
route open, fresh data from the robot, no plan running and its plan state known, the robot on its charger, no other
write in progress and no start still settling. Backup bookkeeping (mapwrite.BOOKKEEPING) needs only the switch and
the route. Unknown fails closed: no data, no plan state or no charging state blocks.

The routes ask it before they start a write and again under the writer's lock (app/main.py); the writer's first send
asks the switch and the docked-and-idle part once more, with the robot's planning flag too (app/ops.py `write_hold`).
Nothing else writes the gate out: tests/test_write_gate.py looks for a second copy."""
import time

from .runs import on_charger
from .telemetry import whole_number

SWITCH_OFF = "map writing is switched off (Settings → Safety)"
SWITCH_OFF_BACKUP = "map writing is switched off (Map Studio → Yard, or Settings → Safety)"   # where backups are made
FRESH_S = 120                    # older data than this is no data


def switched_on(rec) -> bool:
    """The map-writing switch (Settings → Safety); off by default."""
    return bool(rec.store.setting("map_write_enabled", False))


def plan_busy(rec, planning_flag: bool = False, flag_known: bool = False) -> str | None:
    """A plan running (a run open, the plan state active or, with planning_flag, the robot's planning value above 0:
    a negative one is the last plan's error code) or the plan state unknown; None when it is known to be idle.
    flag_known: a planning value missing or not a whole number is unknown too, as control.check reads it for Sentry
    Mode and the child lock (the writer's hold reads a missing one as 0)."""
    active = rec.plan_active()
    if rec.run_id or active or (planning_flag and (rec.t.get("planning") or 0) > 0):
        return "a plan is running"
    if active is None:
        return "the robot's plan state is unknown"
    if flag_known and whole_number(rec.t.get("planning")) is None:
        return "the robot's planning flag is unknown"
    return None


def docked_idle(rec, planning_flag: bool = False) -> str | None:
    """Why the robot is not docked and idle (ADR 0017); None when it is. No charging state reported is not docked."""
    return plan_busy(rec, planning_flag) or (None if on_charger(rec.t) else "the robot must be on its charger")


def why(rec, ops, *, docked: bool = True, lock_free: bool = False, switch_off: str = SWITCH_OFF) -> str | None:
    """Why a write may not go now; None when it may. ops: the app's Ops (its link, controller and map writer are
    looked at only as far as the gate gets). docked=False for backup bookkeeping (the switch and the route only).
    lock_free: refuse while another write holds the writer's lock (a caller that holds it itself leaves this off).
    switch_off: the refusal while map writing is off, naming where the page's people switch it on."""
    if not switched_on(rec):
        return switch_off
    no_route = ops.link.why_no_writes()
    if no_route:
        return no_route
    if not docked:
        return None
    age = time.time() - rec.snapshot_at if rec.snapshot_at else None
    if age is None or age > FRESH_S:
        return "no recent data from the robot"
    busy = docked_idle(rec)
    if busy:
        return busy
    if lock_free and ops.map_writer.lock.locked():
        return "another write to the robot is in progress"
    return ops.controller.start_settling()
