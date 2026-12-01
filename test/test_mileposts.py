# -*- coding: utf-8 -*-
"""Whole-mile placement and the address-block check. No QGIS window."""

from qgis.core import QgsGeometry, QgsPointXY

from nena_addressing_and_rcl_tools.core.mileposts import (
    METRES_PER_MILE, block_phrase, compare_marker, numbers_per_mile, posts_on_run, whole_miles)
from nena_addressing_and_rcl_tools.core.project_config import ProjectConfig
from nena_addressing_and_rcl_tools.core.schema_pack import CREATABLE_LAYERS, SCHEMA_LAYERS, defs_for


class _Measure:
    def __init__(self, geom, length):
        self.segs = {1: (geom, length, 0.0)}
        self.run = {1: 0}


def test_whole_miles_follow_the_known_point_and_the_direction():
    mile = METRES_PER_MILE
    assert whole_miles(3 * mile, 0, 10, True) == [(10, 0.0), (11, mile), (12, 2 * mile), (13, 3 * mile)]
    forward = [item[0] for item in whole_miles(5 * mile, 2.5 * mile, 12.4, True)]
    assert forward == [10, 11, 12, 13, 14]
    backward = whole_miles(3 * mile, 3 * mile, 0, False)
    assert backward[0] == (0, 3 * mile)
    assert backward[-1] == (3, 0.0)


def test_five_point_two_eight_feet_is_one_thousand_numbers_per_mile():
    assert numbers_per_mile(5.28, "feet") == 1000


def test_a_mile_must_sit_in_its_address_block():
    assert compare_marker(12, "SR 47", 1000, [("L", 12100)]) is None
    bad = compare_marker(12, "SR 47", 1000, [("L", 8100)])
    assert bad[0] == "MILE_RANGE"
    assert "the 12000s" in bad[1] and "wrong end" in bad[1]
    assert compare_marker(12, "SR 47", 1000, [("L", 12100), ("R", 8000)]) is None
    empty = compare_marker(12, "SR 47", 1000, [("L", None), ("R", None)])
    assert empty[0] == "MILE_NO_RANGE"
    assert block_phrase(12, 1000) == "the 12000s"
    assert block_phrase(12, 1609.344).startswith("about ")


def test_posts_land_on_the_line():
    mile = METRES_PER_MILE
    geom = QgsGeometry.fromPolylineXY([QgsPointXY(0, 0), QgsPointXY(2 * mile, 0)])
    measure = _Measure(geom, 2 * mile)
    placed, _total = posts_on_run(measure, 1, mile, 12.4, True)
    assert [item[0] for item in placed] == [12, 13]
    twelve = next(point for marker, _fid, point in placed if marker == 12)
    assert abs(twelve.x() - 0.6 * mile) < 1
    back, _total = posts_on_run(measure, 1, mile, 12.4, False)
    twelve = next(point for marker, _fid, point in back if marker == 12)
    assert abs(twelve.x() - 1.4 * mile) < 1


def test_mile_layer_is_extra_and_old_projects_still_load():
    assert [spec.key for spec in SCHEMA_LAYERS][:4] == ["centerline", "streets", "address", "driveway"]
    spec = next(item for item in CREATABLE_LAYERS if item.key == "mile")
    assert (spec.table, spec.wkb, spec.versioned) == ("MileMarker", "Point", False)
    assert [item.name for item in defs_for("mile")][:4] == ["Route", "Mile", "Direction", "StreetID"]
    landmark = next(item for item in CREATABLE_LAYERS if item.key == "landmark")
    assert (landmark.table, landmark.wkb, landmark.versioned) == ("Landmark", "Point", False)
    assert [item.name for item in defs_for("landmark")][:2] == ["Name", "Type"]
    assert "Site_NGUID" in [item.name for item in defs_for("landmark")]
    cfg = ProjectConfig.from_dict({"addresses": {"create_driveway": True}})
    assert cfg.addresses.mile_layer_id == ""
    assert cfg.addresses.mile_layer_source == ""
    assert cfg.addresses.landmark_layer_id == ""


def test_a_landmark_point_keeps_its_name_and_type():
    from qgis.core import QgsField, QgsPointXY, QgsProject, QgsVectorLayer

    from nena_addressing_and_rcl_tools.core.landmarks import write_landmark

    QgsProject.instance().layers.clear()
    layer = QgsVectorLayer("x", "landmarks")
    for name in ("Name", "Type", "Side", "ESN"):
        layer.addAttribute(QgsField(name, "string"))
    QgsProject.instance().addMapLayer(layer)
    fid = write_landmark(layer, QgsPointXY(3, 4),
                         {"Name": "City Hall", "Type": "Government", "Side": "L", "ESN": "12"})
    feat = layer._feats[fid]
    assert feat.attribute(layer.fields().lookupField("Name")) == "City Hall"
    assert feat.attribute(layer.fields().lookupField("Type")) == "Government"
    assert feat.attribute(layer.fields().lookupField("ESN")) == "12"
    assert feat.geometry().asPoint().x() == 3


def test_a_landmark_stores_a_linked_address_nguid():
    from qgis.core import QgsField, QgsPointXY, QgsProject, QgsVectorLayer

    from nena_addressing_and_rcl_tools.compat import py_value
    from nena_addressing_and_rcl_tools.core.config import PluginConfig
    from nena_addressing_and_rcl_tools.core.landmarks import link_choice, nearby_addresses, write_landmark
    from nena_addressing_and_rcl_tools.core.layer_access import FieldAccessor

    QgsProject.instance().layers.clear()
    addr = QgsVectorLayer("x", "addresses")
    for name in ("Site_NGUID", "Add_Number", "AddNum_Suf", "Unit", "FullName"):
        addr.addAttribute(QgsField(name, "string"))
    cfg = PluginConfig()
    cfg.mapping = {name: name for name in ("Site_NGUID", "Add_Number", "AddNum_Suf", "Unit", "FullName")}
    acc = FieldAccessor(addr, cfg)
    click = QgsPointXY(0, 0)
    addr.add_committed(["NG-NEAR", "100", "", "", "Main St"], [(1, 1)])
    addr.add_committed(["", "200", "", "", "Blank"], [(0, 0)])
    addr.add_committed(["NG-FAR", "300", "", "", "Far Rd"], [(100, 0)])
    addr.add_committed(["NG-MID", "400", "B", "3", "Oak Ave"], [(10, 0)])

    hits = nearby_addresses(addr, acc, click, 15)
    assert [item[0] for item in hits] == ["NG-NEAR", "NG-MID"]
    assert hits[0][1] == "100 Main St"
    assert hits[1][1] == "400B #3 Oak Ave"
    assert hits[0][2] < hits[1][2]
    assert link_choice(hits) == 1
    assert link_choice([("NG-MID", "400 Oak Ave", 10.0)]) == 0
    assert link_choice([]) == 0
    assert nearby_addresses(addr, acc, click, 0) == []

    layer = QgsVectorLayer("x", "landmarks")
    for name in ("Name", "Type", "Site_NGUID"):
        layer.addAttribute(QgsField(name, "string"))
    QgsProject.instance().addMapLayer(layer)
    fid = write_landmark(layer, click, {"Name": "City Hall", "Type": "Government", "Site_NGUID": "NG-NEAR"})
    stored = layer._feats[fid].attribute(layer.fields().lookupField("Site_NGUID"))
    assert py_value(stored) == "NG-NEAR"
    blank = write_landmark(layer, click, {"Name": "Tower", "Type": "Tower", "Site_NGUID": None})
    empty = layer._feats[blank].attribute(layer.fields().lookupField("Site_NGUID"))
    assert py_value(empty) is None
