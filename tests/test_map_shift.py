"""A whole-map shift in Map Studio's History (ADR 0027). Synthetic maps only."""
import copy

import pytest

from app import mapshift
from app.store import Store

REF = (10.0, 20.0)       # a made-up reference point, nowhere in particular


def square(x, y, s=10):
    return [{"x": x, "y": y}, {"x": x + s, "y": y}, {"x": x + s, "y": y + s}, {"x": x, "y": y + s}]


MAP = {"areas": [{"id": 1, "name": "A", "range": square(0, 0)}, {"id": 2, "name": "B", "range": square(30, 5)}],
       "nogozones": [{"id": 5, "range": square(3, 3, 2)}],
       "pathways": [{"id": 9, "range": [{"x": 10, "y": 5}, {"x": 30, "y": 8}]}]}


def moved(m, dx, dy, only=None):
    out = copy.deepcopy(m)
    for kind in ("areas", "nogozones", "pathways"):
        for f in out.get(kind, []):
            if only is None or f["id"] in only:
                for p in f["range"]:
                    p["x"] += dx
                    p["y"] += dy
    return out


def test_every_shape_moved_the_same_way_is_a_shift_with_distance_and_direction():
    s = mapshift.shift(MAP, moved(MAP, -0.3, 0.3), REF)        # x is west: -x is east
    assert s and s["shapes"] == 4 and s["m"] == pytest.approx(0.42, abs=0.02)
    assert s["direction"] == "north-east"
    assert s["east_m"] > 0 and s["north_m"] > 0


@pytest.mark.parametrize("dx, dy, word", [(0, 1, "north"), (0, -1, "south"), (1, 0, "west"), (-1, 0, "east"),
                                          (1, -1, "south-west")])
def test_the_direction_reads_the_robots_frame_x_west_y_north(dx, dy, word):
    assert mapshift.shift(MAP, moved(MAP, dx, dy), REF)["direction"] == word


def test_a_small_common_move_is_noise():
    assert mapshift.shift(MAP, moved(MAP, 0.1, 0.1), REF) is None             # 0.14 m < 0.2 m


def test_one_shape_moved_is_an_edit_not_a_shift():
    assert mapshift.shift(MAP, moved(MAP, 1, 0, only={1}), REF) is None


def test_an_uneven_move_is_not_a_shift():
    m = moved(MAP, 1, 0)
    m["areas"][1]["range"][0]["x"] += 0.3                                      # one point 0.3 m off the common move
    assert mapshift.shift(MAP, m, REF) is None


def test_a_shape_added_removed_or_reshaped_is_not_a_shift():
    m = moved(MAP, 1, 0)
    m["areas"].append({"id": 3, "range": square(50, 50)})
    assert mapshift.shift(MAP, m, REF) is None
    m = moved(MAP, 1, 0)
    m["areas"][0]["range"].append({"x": 5, "y": 12})
    assert mapshift.shift(MAP, m, REF) is None


def test_a_moved_reference_point_reads_as_the_same_shift():
    m = copy.deepcopy(MAP)
    for kind in ("areas", "nogozones", "pathways"):
        for f in m[kind]:
            f["ref"] = {"latitude": REF[0] + 5e-6, "longitude": REF[1]}           # about 0.56 m north
    s = mapshift.shift(MAP, m, REF)
    assert s and s["direction"] == "north" and s["m"] == pytest.approx(0.56, abs=0.03)


@pytest.mark.parametrize("bad", [None, {}, {"areas": [{"id": 1, "range": []}]}, "x"])
def test_maps_it_cant_read_are_no_shift(bad):
    assert mapshift.shift(MAP, bad, REF) is None and mapshift.shift(bad, MAP, REF) is None


def test_history_names_only_the_versions_that_are_a_shift(tmp_path):
    st = Store(str(tmp_path))
    st.save_version("map", MAP)
    st.save_version("map", moved(MAP, 1, 0, only={1}))          # an edit
    st.save_version("map", moved(moved(MAP, 1, 0, only={1}), 0, 0.5))   # then the whole map 0.5 m north
    vs = st.versions("map")
    h = mapshift.history(st, REF)
    assert list(h) == [vs[0]["id"]] and h[vs[0]["id"]]["direction"] == "north"
    assert mapshift.history(st, REF) == h                       # worked out once, then kept


def test_an_empty_shape_does_not_hide_a_shift_of_the_rest():
    with_empty = {**copy.deepcopy(MAP), "sidewalks": [{"id": 30, "range": []}]}
    assert mapshift.shift(with_empty, {**moved(MAP, -0.3, 0.3), "sidewalks": [{"id": 30, "range": []}]}, REF)
