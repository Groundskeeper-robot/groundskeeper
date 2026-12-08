"""A whole-map shift between two map versions (ADR 0027): what the Yarbo app's drift correction does to a map.

The app's Correct Map Drift moves every area, pathway and no-go zone at once (inferred from the static read; ADR 0027
says what is not known). Map Studio's History names such a change a map shift, with its distance and direction,
instead of listing many edits. A change counts as one when every shape in both versions is there in the other with
as many points, and every point moved by the same offset give or take SPREAD_M, and that offset is at least MIN_M
(the maintainer's call, 2026-12-08). Anything else is an ordinary change. Positions are compared in metres on the
ground (each shape through its own reference point), so a shift made by moving the reference reads the same as one
that rewrote every point.
"""
import math

from . import geo

MIN_M = 0.2        # a smaller common move is noise, not a correction
SPREAD_M = 0.15    # how far any one point may be from the common move
KINDS = geo.POLYGON_KINDS + geo.LINE_KINDS
DIRECTIONS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")


def _points(raw: dict, gps_ref) -> dict | None:
    """{(kind, id): [(lon, lat), ...]} for every shape with an id and points (an empty one is left out, so it can't
    hide a shift of the rest); None when a shape's position can't be worked out."""
    out = {}
    for kind in KINDS:
        for f in raw.get(kind) or []:
            if not isinstance(f, dict) or f.get("id") is None:
                continue
            ref = geo.ref_of(f, gps_ref)
            pts = [p for p in (f.get("range") or []) if isinstance(p, dict) and "x" in p and "y" in p]
            if not pts:
                continue
            if ref is None:
                return None
            out[(kind, f["id"])] = [tuple(geo.to_lonlat(ref, p["x"], p["y"])) for p in pts]
    return out


def _metres(a, b) -> tuple[float, float]:
    """(east, north) in metres from lon/lat a to b (small distances)."""
    lat = math.radians((a[1] + b[1]) / 2)
    return ((b[0] - a[0]) * geo.METRES_PER_DEG_LAT * math.cos(lat), (b[1] - a[1]) * geo.METRES_PER_DEG_LAT)


def direction(east: float, north: float) -> str:
    """One of eight compass words for a move."""
    deg = (math.degrees(math.atan2(east, north)) + 360) % 360
    return DIRECTIONS[int((deg + 22.5) // 45) % 8]


def shift(old: dict, new: dict, gps_ref) -> dict | None:
    """{"m", "east_m", "north_m", "direction", "shapes"} when `new` is `old` moved as a whole; else None."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    a, b = _points(old, gps_ref), _points(new, gps_ref)
    if not a or not b or a.keys() != b.keys():
        return None
    moves = []
    for key, pts in a.items():
        if len(pts) != len(b[key]):
            return None
        moves += [_metres(p, q) for p, q in zip(pts, b[key])]
    east = sum(m[0] for m in moves) / len(moves)
    north = sum(m[1] for m in moves) / len(moves)
    dist = math.hypot(east, north)
    if dist < MIN_M or any(math.hypot(m[0] - east, m[1] - north) > SPREAD_M for m in moves):
        return None
    return {"m": round(dist, 2), "east_m": round(east, 2), "north_m": round(north, 2),
            "direction": direction(east, north), "shapes": len(a)}


_CACHE: dict[tuple, dict | None] = {}


def history(store, gps_ref, limit: int = 40) -> dict[int, dict]:
    """{version id: shift} for the newest `limit` map versions that are a whole-map shift of the one before them.
    Versions never change once kept, so each pair is worked out once."""
    vs = store.versions("map")[:limit + 1]
    out = {}
    for newer, older in zip(vs, vs[1:]):
        key = (newer["id"], newer["sha"], older["id"], older["sha"], gps_ref)
        if key not in _CACHE:
            try:
                _CACHE[key] = shift(store.version(older["id"])["json"], store.version(newer["id"])["json"], gps_ref)
            except Exception:                    # a version the panel can't read is no shift, never an error
                _CACHE[key] = None
        if _CACHE[key]:
            out[newer["id"]] = _CACHE[key]
    return out
