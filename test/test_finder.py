# -*- coding: utf-8 -*-
"""Find an address, a crossing, or a milepost from one line of text."""

from qgis.core import QgsGeometry, QgsPointXY

from nena_addressing_and_rcl_tools.core.finder import (
    match_addresses, match_crossings, match_miles, names_match, parse_query, preview_text)


def _line(pts):
    return QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in pts])


def test_the_three_queries_parse():
    mile = parse_query("mile 14, SR 47")
    assert mile == {"kind": "mile", "mile": 14.0, "route": "SR 47"}
    post = parse_query("milepost 14.2 Main Street")
    assert post["kind"] == "mile" and post["mile"] == 14.2 and post["route"] == "Main Street"
    cross = parse_query("Main and 1st")
    assert cross == {"kind": "intersection", "a": "Main", "b": "1st"}
    amp = parse_query("Main & 1st Ave")
    assert amp["b"] == "1st Ave"
    addr = parse_query("123 Main Street")
    assert addr == {"kind": "address", "number": 123, "suffix": "", "street": "Main Street"}
    suffix = parse_query("123A Main")
    assert suffix["number"] == 123 and suffix["suffix"] == "A" and suffix["street"] == "Main"


def test_a_short_name_matches_the_stored_name():
    assert names_match("main", "north main")
    assert names_match("Main St", "Main Street")
    assert not names_match("SR 47", "State Route 47")


def test_address_and_mile_matches():
    rows = [(1, 123, "", "Main Street"), (2, 123, "A", "Main Street"), (3, 50, "", "Oak Ave")]
    # A query with no suffix keeps 123 and 123A. The suffix is used only when typed.
    assert [row[0] for row in match_addresses(rows, 123, "Main St")] == [1, 2]
    assert [row[0] for row in match_addresses(rows, 123, "Main", "A")] == [2]
    miles = [(1, 14, "SR 47"), (2, 15, "SR 47"), (3, 14, "US 19")]
    exact, is_exact = match_miles(miles, 14, "sr 47")
    assert is_exact and [row[0] for row in exact] == [1]
    near, is_exact = match_miles(miles, 14.4, "SR 47")
    assert not is_exact and near[0][0] == 1


def test_two_roads_return_their_crossing():
    roads = [(1, "Main", _line([(0, 0), (100, 0)])),
             (2, "1st", _line([(40, -20), (40, 30)])),
             (3, "Oak", _line([(0, 50), (10, 50)]))]
    hits = match_crossings(roads, "Main", "1st")
    assert len(hits) == 1
    assert abs(hits[0][2].x() - 40) < 1e-6


def test_preview_names_both_sides_and_writes_nothing():
    text = preview_text("Main St", [
        ("L", 151, {"MSAGComm": "Lake City", "ESN": "12"}),
        ("R", 150, {"MSAGComm": "Lake City"}),
    ])
    assert "Left 151" in text and "Lake City" in text and "12" in text and "Right 150" in text
    assert text.endswith("Nothing was written.")
