"""The Smart Cover's settings for an area, a pathway or a patrol line, read only (#321).

**[static read]** (Yarbo app 3.20.2; docs/dev/protocol.md → Smart Cover): `read_sam_area_params {id}` and
`read_sam_pathway_params {id}` answer `{id, first_clean_params, double_clean_params, clean_times, patrol_level,
patrol_turn_mode, patrol_custom_push_freq, patrol_ped_or_ani, patrol_photo, single_alert_or_five_sec,
detected_abnormal_push_options, turning_mode, mapping_module_type, custom_app_title, contract_dis, plan_speed,
en_trimmer}`; a patrol line (a sidewalk of head 4) is read with `read_sidewalk_params {id}` and shows its turn mode,
trimmer and speed. The panel names each value as the app does where the read settled it, marks what is inferred, and
shows the raw number where the meaning is not known. Nothing here writes: Smart Cover changes stay in the app.
"""
from .snowsettings import SnowReadError, record_of

READS = {"areas": "read_sam_area_params", "pathways": "read_sam_pathway_params", "sidewalks": "read_sidewalk_params"}
NOUN = {"areas": "area", "pathways": "pathway", "sidewalks": "patrol line"}
LEVELS = {1: "Low", 2: "Medium", 3: "High", 4: "Customize"}           # 1-4 inferred from the app's widget index
DETECT = {1: "People", 2: "Animals", 3: "People and animals"}         # inferred
ALERT = {1: "Instant", 2: "Continuously"}
PUSH_BITS = ((1, "Voice prompt"), (2, "App"), (4, "Email"))           # the bit order is inferred
INFERRED = "inferred from the Yarbo app's code"
RAW = "what this value means is not known yet; the robot's number is shown"
# Inferred, not settled: the answer can carry Speed and Trimmer both at the top and under first_clean_params.
NESTED = "inferred: the value under first_clean_params is shown when there is one, else the top-level one"

__all__ = ["READS", "NOUN", "record_of", "SnowReadError", "rows"]


def _whole(v) -> bool:
    return type(v) is int


def _named(v, names: dict) -> str | None:
    return names.get(v) if _whole(v) else None


def _raw(key, v) -> str:
    return "—" if v is None else f"{key} {v}"


def _every(seconds) -> str | None:
    if not _whole(seconds) or seconds <= 0:
        return None
    if seconds % 3600 == 0:
        return f"{seconds // 3600} h"
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def _push(v) -> str | None:
    if not _whole(v) or v < 0 or v >= 8:
        return None
    return "None" if v == 0 else ", ".join(name for bit, name in PUSH_BITS if v & bit)


def _first(rec: dict, key: str):
    """first_clean_params' own value when it has one, else the top-level key (NESTED: inferred, not settled)."""
    first = rec.get("first_clean_params")
    return first.get(key) if isinstance(first, dict) and key in first else rec.get(key)


def _speed(rec: dict):
    v = _first(rec, "plan_speed")
    return f"{v:g} m/s" if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _trimmer(rec: dict):
    v = _first(rec, "en_trimmer")
    return {True: "On", False: "Off"}.get(v) if isinstance(v, bool) else None


def _row(key, label, shown, raw, note=None):
    """One read-only row: the app's name for the value (or the raw number when the panel can't name it)."""
    return {"key": key, "label": label, "shown": shown if shown is not None else _raw(key, raw),
            "named": shown is not None, "note": note if shown is not None or raw is None else RAW}


def rows(kind: str, rec: dict) -> list[dict]:
    """The rows Map Studio shows for this feature's Smart Cover settings, in the app's order."""
    get = rec.get
    turn = _row("patrol_turn_mode", "Turn", None, get("patrol_turn_mode"))
    if kind == "sidewalks":
        return [turn, _row("en_trimmer", "Trimmer", _trimmer(rec), _first(rec, "en_trimmer"), NESTED),
                _row("plan_speed", "Speed", _speed(rec), _first(rec, "plan_speed"), NESTED)]
    level = get("patrol_level")
    out = [_row("patrol_level", "Patrol level", _named(level, LEVELS), level, INFERRED)]
    if level == 4 or get("custom_app_title"):
        title = get("custom_app_title")
        out.append(_row("custom_app_title", "Custom level name", title if isinstance(title, str) and title else None,
                        title))
    out += [
        _row("patrol_ped_or_ani", "Detect", _named(get("patrol_ped_or_ani"), DETECT), get("patrol_ped_or_ani"),
             INFERRED),
        _row("single_alert_or_five_sec", "Alert", _named(get("single_alert_or_five_sec"), ALERT),
             get("single_alert_or_five_sec")),
        _row("detected_abnormal_push_options", "Push", _push(get("detected_abnormal_push_options")),
             get("detected_abnormal_push_options"), "the order of voice prompt, app and email is inferred"),
        _row("patrol_custom_push_freq", "Push at most every", _every(get("patrol_custom_push_freq")),
             get("patrol_custom_push_freq")),
        turn,
        _row("patrol_photo", "Photo", None, get("patrol_photo")),
        _row("en_trimmer", "Trimmer", _trimmer(rec), _first(rec, "en_trimmer"), NESTED),
        _row("plan_speed", "Speed", _speed(rec), _first(rec, "plan_speed"), NESTED),
    ]
    out[-3]["note"] = "no page in the Yarbo app sets it; the robot's number is shown"
    return out


def view(kind: str, fid: int, name: str, rec: dict) -> dict:
    return {"kind": kind, "id": fid, "name": name, "noun": NOUN[kind], "rows": rows(kind, rec),
            # An answer with id 0: for mower and snow areas that is "never saved" (captured); for the Smart Cover it is
            # inferred only, so the page says what came, not what it means.
            "id_zero": rec.get("id") == 0, "read_only": True}
