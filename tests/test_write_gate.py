"""The one write gate (app/writegate.py, ADR 0017): its reasons in order, and no second copy of it in the app."""
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import writegate

APP = Path(__file__).resolve().parent.parent / "app"


class Store:
    def __init__(self, on):
        self.on = on

    def setting(self, key, default=None):
        assert key == "map_write_enabled"
        return self.on


def gate(on=True, route=None, age=5.0, run_id=None, active=False, charging=2, locked=False, settling=None, **kw):
    rec = SimpleNamespace(store=Store(on), snapshot_at=None if age is None else time.time() - age, run_id=run_id,
                          plan_active=lambda: active, t={} if charging is None else {"charging": charging})
    ops = SimpleNamespace(link=SimpleNamespace(why_no_writes=lambda: route),
                          map_writer=SimpleNamespace(lock=SimpleNamespace(locked=lambda: locked)),
                          controller=SimpleNamespace(start_settling=lambda: settling))
    return writegate.why(rec, ops, **kw)


@pytest.mark.parametrize("kw, why", [
    ({"on": False}, writegate.SWITCH_OFF),
    ({"route": "no route to the robot"}, "no route to the robot"),
    ({"age": None}, "no recent data from the robot"),
    ({"age": 999.0}, "no recent data from the robot"),
    ({"run_id": 7}, "a plan is running"),
    ({"active": True}, "a plan is running"),
    ({"active": None}, "the robot's plan state is unknown"),
    ({"charging": 0}, "the robot must be on its charger"),
    ({"charging": None}, "the robot must be on its charger"),
    ({"locked": True, "lock_free": True}, "another write to the robot is in progress"),
    ({"settling": "a start was just sent"}, "a start was just sent"),
    ({}, None),
    ({"locked": True}, None),                                    # the caller holds the lock itself
])
def test_each_reason_blocks_and_unknown_fails_closed(kw, why):
    assert gate(**kw) == why


def test_bookkeeping_needs_only_the_switch_and_the_route():
    assert gate(docked=False, age=None, active=None, charging=0) is None
    assert gate(docked=False, on=False) == writegate.SWITCH_OFF
    assert gate(docked=False, route="cloud down") == "cloud down"


def test_the_backup_routes_point_to_map_studio_when_writing_is_off():
    """Backups are made in Map Studio → Yard, so their refusal says so, for bookkeeping and a restore alike."""
    for docked in (False, True):
        assert gate(docked=docked, on=False, switch_off=writegate.SWITCH_OFF_BACKUP) == writegate.SWITCH_OFF_BACKUP


def test_the_writer_also_reads_the_planning_flag():
    rec = SimpleNamespace(run_id=None, plan_active=lambda: False, t={"charging": 2, "planning": 3})
    assert writegate.docked_idle(rec) is None
    assert writegate.docked_idle(rec, planning_flag=True) == "a plan is running"
    rec.t["planning"] = -12                                      # the last plan's error code, not a plan going
    assert writegate.docked_idle(rec, planning_flag=True) is None


def test_no_second_copy_of_the_gate():
    """The switch and the charger are checked as a gate only in app/writegate.py."""
    copies = []
    patterns = [r'if not [^\n]*setting\("map_write_enabled"', r"if not on_charger\([^)]*\):\s*$"]
    for f in APP.rglob("*.py"):
        if f.name == "writegate.py":
            continue
        text = f.read_text(encoding="utf-8")
        copies += [f"{f.name}: {p}" for p in patterns if re.search(p, text, re.M)]
    assert copies == []
