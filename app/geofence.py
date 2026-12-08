"""The geo-fence notification switch (ADR 0024; docs/dev/protocol.md → Device settings): `enable_elec_fence` in the
robot's global settings record, switched on only, through the shared global-record writer (app/globalrecord.py) and
so on the charger with no plan (ADR 0017), read back, and put back on a mismatch.

What the app does ([static read] app 3.20.2): Device settings → General → Geo Fence has a switch whose text is "When
enabled, you will receive a notification if Yarbo exits the Geo-fence." It sets the work preference's
`enable_elec_fence` to the switch's bool (read as false when absent) and saves the work preference, which sends the
whole record with `save_global_params`. Off stays in the Yarbo app: the panel only switches protections on."""
from . import control, globalrecord
from .globalrecord import read_problem, record_of  # noqa: F401  (the routes read the record through here)

KEY = "enable_elec_fence"
LABEL = "Geo-fence alert"
HELP = "You get a notification if the robot leaves its geo-fence (drawn in the Yarbo app)."
OFF_IN_APP = "the panel only switches it on; switch it off in the Yarbo app"


def fields(rec: dict) -> list[dict]:
    """The one row: on, off or not known, and why it can't be switched now (on already, or a value the panel doesn't
    know)."""
    v = rec.get(KEY) if isinstance(rec, dict) else None
    known = v if isinstance(v, bool) else None
    why = ("the robot has not reported it" if v is None else OFF_IN_APP if v is True
           else f"the robot reports a value the panel doesn't know ({str(v)[:20]})" if known is None else None)
    return [{"key": KEY, "label": LABEL, "help": HELP, "value": known, "why": why, "type": "bool",
             "untested": KEY in control.UNPROVED}]


def _check(rec: dict, changes: dict) -> dict:
    if changes.get(KEY) is not True:
        raise ValueError(f"{LABEL}: the panel only switches it on; off stays in the Yarbo app")
    if rec.get(KEY) is not False:
        raise ValueError(f"{LABEL}: switched on only from off, as the robot reports it")
    return {KEY: True}


CALLER = globalrecord.Caller(event="geo_fence", keys=frozenset({KEY}), label=lambda k: LABEL, check=_check,
                             untested=KEY in control.UNPROVED)


async def write(writer, changes: dict, read, check=None, expect: dict | None = None) -> dict:
    """Switch the geo-fence alert on. read: async () -> the raw read_global_params reply. Raises WriteRefused before
    anything is sent and ValueError for anything but {enable_elec_fence: true}; after the send it returns what
    happened. Every outcome is an event (geo_fence_written, _failed, _unverified)."""
    return await globalrecord.write(writer, CALLER, changes, read, check=check, expect=expect)
