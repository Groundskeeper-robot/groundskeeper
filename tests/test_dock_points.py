"""Charging and start points on the map (#327 step 1): each dock, its start point, their headings and names, a point
switched off in the app drawn muted. Read only: nothing here writes them. Synthetic map."""
import math

import pytest

from app import geo, telemetry

REF = (10.0, 20.0)


def dock(**over):
    d = {"id": 1, "name": "Front dock", "enable": True, "hasChargingStation": True,
         "chargingPoint": {"x": 1.0, "y": 2.0, "phi": 0.5}, "startPoint": {"x": 1.0, "y": 4.0, "phi": 1.0},
         "straightPhi": 1.5}
    d.update(over)
    return {"allchargingData": [d]}


def points(raw):
    fc = geo.map_to_geojson(raw, REF)
    return {f["properties"]["kind"]: f["properties"] for f in fc["features"]}


def test_a_dock_and_its_start_point_with_their_headings_and_name():
    p = points(dock())
    assert p["charging"]["name"] == p["startpoint"]["name"] == "Front dock"
    assert p["charging"]["station"] is True and p["charging"]["enable"] is True
    assert p["charging"]["heading"] == telemetry.heading_deg(0.5)
    assert p["startpoint"]["heading"] == telemetry.heading_deg(1.5)          # straightPhi, when it is there


def test_the_start_heading_falls_back_to_its_own_phi():
    assert points(dock(straightPhi=None))["startpoint"]["heading"] == telemetry.heading_deg(1.0)


def test_a_point_switched_off_in_the_app_is_marked_off():
    p = points(dock(enable=False))
    assert p["charging"]["enable"] is False and p["startpoint"]["enable"] is False


@pytest.mark.parametrize("bad", [None, "x", float("nan"), True])
def test_no_heading_for_a_phi_that_is_not_a_number(bad):
    p = points(dock(chargingPoint={"x": 1.0, "y": 2.0, "phi": bad}, straightPhi=None, startPoint={"x": 1, "y": 3}))
    assert "heading" not in p["charging"] and "heading" not in p["startpoint"]


def test_points_it_cant_place_are_left_out():
    p = points(dock(startPoint=None, chargingPoint={"x": "1", "y": 2}))
    assert "charging" not in p and "startpoint" not in p
    assert geo.map_to_geojson({"allchargingData": ["junk", None]}, REF)["features"] == []


@pytest.mark.parametrize("phi", [0, math.pi / 2, -1.2, 3.0])
def test_headings_read_as_the_robots_own(phi):
    assert geo._heading(phi)["heading"] == telemetry.heading_deg(phi)
