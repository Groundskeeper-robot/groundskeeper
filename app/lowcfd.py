"""How far the robot may drive without an RTK fix (#51): the robot's dead-reckoning limits.

What the app does ([static read] Yarbo app 3.20.2, docs/dev/map-writes.md → Dead-reckoning limits): its "PPVS (Beta)"
screen under Yarbo Lab reads `read_low_cfd_config {}` and saves with `save_low_cfd_config`, sending the WHOLE record as
it read it with the screen's changes (`area_low_cfd_configs` only when it isn't empty). Distances are metres, each a
0-100 m slider. Per-area values go through `save_area_params {id, path_max_low_cfd_dis, area_max_low_cfd_dis}`, the
snow area command with only those keys; whether the robot merges or replaces such a partial save is not known, so this
panel doesn't send it: per-area values stay the app's.

The panel changes the three distances only. The two switches (PPVS, the app's "advanced fusion", and Global Apply) are
shown: what the robot does with them is inferred from their labels alone. A write reads the record fresh under the
writer's lock, saves it whole with the change, reads it back and compares every key it sent; on a mismatch the
previous record goes back."""
import copy
import time

from .mapwrite import WriteRefused, _same

READ, SAVE = "read_low_cfd_config", "save_low_cfd_config"
DISTANCES = ("path_max_low_cfd_dis", "area_max_low_cfd_dis", "draw_path_max_low_cfd_dis")
SWITCHES = ("enable_advanced_fusion", "use_global_low_cfd_dis")
KEYS = set(DISTANCES) | set(SWITCHES)
TABLE = "area_low_cfd_configs"
MAX_M = 100.0                       # the app's sliders: 0-100 m

# In the app's order and words (its descriptions end "... without GPS signal").
FIELDS = [
    {"key": "area_max_low_cfd_dis", "label": "In-area travel distance", "unit": "m", "min": 0, "max": MAX_M, "step": 1,
     "editable": True, "help": "How far the robot may drive inside a working area without an RTK fix before it stops."},
    {"key": "path_max_low_cfd_dis", "label": "Boundary travel distance", "unit": "m", "min": 0, "max": MAX_M, "step": 1,
     "editable": True, "help": "How far it may drive along a boundary or a pathway without an RTK fix before it stops."},
    {"key": "draw_path_max_low_cfd_dis", "label": "Drawing travel distance", "unit": "m", "min": 0, "max": MAX_M,
     "step": 1, "editable": True, "help": "How far it may drive without an RTK fix while a map is being drawn."},
    {"key": "enable_advanced_fusion", "label": "PPVS (Beta)", "type": "bool", "editable": False,
     "help": "The app's PPVS switch (Precise Positioning Vision System). Set in the Yarbo app: Yarbo Lab."},
    {"key": "use_global_low_cfd_dis", "label": "Global apply", "type": "bool", "editable": False,
     "help": "In the app, a change on its per-area page then applies to every area of the map. Set in the Yarbo app."},
]


def read_problem(rec) -> str | None:
    """A read this panel can't save back whole: missing keys, keys it doesn't know (a save could drop them), or a
    per-area table that isn't the app's shape."""
    if not isinstance(rec, dict):
        return "the robot returned no limits"
    missing = sorted(KEYS - set(rec))
    extra = sorted(set(rec) - KEYS - {TABLE})
    if missing:
        return f"the robot's limits lack {', '.join(missing)}"
    if extra:
        return f"the robot reports fields this panel does not know ({', '.join(extra)}); a save could reset them"
    if TABLE in rec and not isinstance(rec[TABLE], dict):
        return "the robot's per-area limits are not a table this panel can send back"
    return None


def payload(current: dict, changes: dict) -> dict:
    """The save: the record as read, with the checked changes; the per-area table only when it isn't empty (as the
    app sends it). ValueError for anything but a distance in 0-100 m, or a read that can't be saved back whole."""
    why = read_problem(current)
    if why:
        raise ValueError(why)
    out = {k: copy.deepcopy(v) for k, v in current.items() if k != TABLE}
    if current.get(TABLE):
        out[TABLE] = copy.deepcopy(current[TABLE])
    labels = {f["key"]: f["label"] for f in FIELDS}
    for k, v in changes.items():
        if k not in DISTANCES:
            raise ValueError(f"{labels.get(k, k)} cannot be changed here")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= MAX_M:
            raise ValueError(f"{labels[k]}: 0 to {MAX_M:g} m")
        out[k] = float(round(v, 1))
    return out


def differs(read: dict, want: dict) -> list[str]:
    """The keys of a read that don't match: every key of the record, and the per-area table (an empty or missing table
    counts as the same)."""
    out = [k for k in sorted(KEYS) if not _same(read.get(k), want.get(k))]
    if not _same_table(read.get(TABLE), want.get(TABLE)):
        out.append(TABLE)
    return out


def _same_table(a, b) -> bool:
    a, b = a or {}, b or {}
    if not isinstance(a, dict) or not isinstance(b, dict) or set(map(str, a)) != set(map(str, b)):
        return False
    a, b = {str(k): v for k, v in a.items()}, {str(k): v for k, v in b.items()}
    for k in a:
        x, y = a[k], b[k]
        if isinstance(x, dict) and isinstance(y, dict):
            if set(x) != set(y) or not all(_same(x[j], y[j]) for j in x):
                return False
        elif not _same(x, y):
            return False
    return True


async def _read(read) -> tuple[dict | None, str | None]:
    try:
        rec = await read()
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return (rec, None) if isinstance(rec, dict) else (None, "the robot returned no limits")


async def write(writer, changes: dict, read, check=None, expect: dict | None = None) -> dict:
    """read: async () -> the record (read_low_cfd_config's data). expect: {distance: metres} the page showed for the
    keys it changes (what its "longer limit" warning compared with); a fresh read that differs refuses the write.
    Raises WriteRefused before anything is sent, ValueError for bad input; after the send it returns what happened."""
    async with writer.lock:
        why = check() if check else None
        if why:
            raise WriteRefused(why)
        before, err = await _read(read)
        if before is None:
            raise WriteRefused(f"could not read the limits first ({err})")
        moved = [k for k, v in (expect or {}).items() if k in DISTANCES and not _same(before.get(k), v)]
        if moved:
            raise WriteRefused("the robot's limits changed since the page read them; reload and check them")
        new = payload(before, changes)
        if not differs(before, new):
            return {"ok": True, "unchanged": True, "before": before, "after": before}
        what = ", ".join(f"{k} {before.get(k)} -> {new.get(k)} m" for k in changes if not _same(before.get(k), new.get(k)))
        writer.store.save_version("cfd", before)                          # kept before any send
        sent = await writer._send(SAVE, new)
        if not sent["sent"]:
            writer.store.event("low_cfd_failed", f"not sent ({sent.get('error')})")
            return {"ok": False, "error": f"not sent ({sent.get('error')})", "before": before}
        note = "" if sent["ok"] else f" (no confirmation from the robot: {sent.get('error') or sent.get('msg')})"
        after, err = await _read(read)
        if after is not None and differs(after, new) and not differs(after, before):
            again, _ = await _read(read)                                  # a late reply can hand back the old record
            after = again or after
        if after is None:
            writer.store.event("low_cfd_unverified", f"{what}; sent, but the read-back failed ({err})")
            return {"ok": False, "unverified": True, "before": before,
                    "error": f"sent, but could not read it back ({err}); reload to see what the robot has"}
        wrong = differs(after, new)
        if not wrong:
            writer.store.save_version("cfd", after)
            writer.store.event("low_cfd_written", f"{what}{note}")
            return {"ok": True, "before": before, "after": after, "at": time.time()}
        back = await writer._send(SAVE, payload(before, {}), rollback=True)
        restored, _ = await _read(read)
        rollback_ok = bool(back["ok"] and restored is not None and not differs(restored, before))
        writer.store.event("low_cfd_failed", f"read back differs ({', '.join(wrong)}); previous limits "
                                             f"{'restored' if rollback_ok else 'NOT restored - check the app'}")
        # the card shows `after` as the robot's limits: after a good rollback that is the restored record
        return {"ok": False, "error": f"the robot kept different values for {', '.join(wrong)}", "before": before,
                "after": restored if rollback_ok else after, "rejected": after, "rollback_ok": rollback_ok}
