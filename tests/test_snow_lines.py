"""Snow-throw direction lines on the map (#155): an area's, pathway's or sidewalk's snowPiles are lines drawn along its
edge in the app ([static read], docs/dev/map-writes.md), so the map draws them as lines, not polygons."""
from app import geo


def test_snow_piles_are_lines_and_a_single_point_is_dropped():
    ref = {"latitude": 39.0, "longitude": -76.5}                         # the synthetic Annapolis yard
    square = [{"x": 0, "y": 0}, {"x": 9, "y": 0}, {"x": 9, "y": 9}]
    line = {"range": [{"x": 1, "y": 1}, {"x": 3, "y": 1}], "ref": ref, "id": 1}
    raw = {"areas": [{"id": 1, "name": "Front", "ref": ref, "range": square,
                      "snowPiles": [line, {"range": [{"x": 5, "y": 5}], "ref": ref, "id": 2}, "junk"]}],
           "pathways": [{"id": 2, "name": "Path", "ref": ref, "range": [{"x": 0, "y": 0}, {"x": 5, "y": 0}],
                         "snowPiles": [{**line, "range": [*line["range"], {"x": 3, "y": 3}]}]}],
           "sidewalks": [{"id": 3, "name": "Walk", "ref": ref, "range": [{"x": 0, "y": 0}, {"x": 0, "y": 5}],
                          "snowPiles": [{"range": line["range"], "id": 3}]}]}          # no ref: its sidewalk's
    piles = [f for f in geo.map_to_geojson(raw, None)["features"] if f["properties"]["kind"] == "snowpiles"]
    assert [f["geometry"]["type"] for f in piles] == ["LineString"] * 3
    assert [len(f["geometry"]["coordinates"]) for f in piles] == [2, 3, 2]
    assert [f["properties"]["parent"] for f in piles] == ["Front", "Path", "Walk"]
    a, b = piles[0]["geometry"]["coordinates"]
    assert a[0] > b[0]                                                     # x is west: drawn order kept, x 1 -> 3
