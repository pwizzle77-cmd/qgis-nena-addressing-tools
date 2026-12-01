# -*- coding: utf-8 -*-
"""
Mile markers on a road centerline.

A marker is a point on the line: the road, the whole mile, and whether miles
increase with the line (From toward To) or against it. This is not a route
measure system. The check only asks whether mile 12 sits with the address
range in that mile's block (the 12000s when the county uses 1000 numbers
per mile).
"""

import math
from typing import List, Optional, Sequence, Tuple

from .ranging import to_meters
from .schema import OPTIONAL, T_INT, T_STRING, FieldDef

METRES_PER_MILE = 1609.344

MILE_FIELDS = (
    FieldDef("Route", OPTIONAL, T_STRING, 150, "Road the mile is on"),
    FieldDef("Mile", OPTIONAL, T_INT, 0, "Whole mile"),
    FieldDef("Direction", OPTIONAL, T_STRING, 2, "FT: miles increase From to To. TF: the other way"),
    FieldDef("StreetID", OPTIONAL, T_STRING, 38, "Street this mile belongs to"),
)


def numbers_per_mile(distance_per_number: float, units: str = "feet") -> float:
    """How many address numbers one mile holds at this spacing. 5.28 ft is 1000."""
    metres = to_meters(float(distance_per_number or 0), units or "feet")
    if metres <= 0:
        return 1000.0
    return METRES_PER_MILE / metres


def whole_miles(length_m: float, known_m: float, known_mile: float, forward: bool) -> List[Tuple[int, float]]:
    """
    Whole miles that fall on a line.

    ``known_m`` is the distance from the start of the line to the known point.
    ``known_mile`` is the mile there, and may be fractional. ``forward`` means
    miles increase toward the end of the line. Each result is ``(mile, distance_m)``.
    """
    length_m = float(length_m or 0)
    if length_m <= 0:
        return []
    known_m = min(length_m, max(0.0, float(known_m)))
    known_mile = float(known_mile)
    sign = 1.0 if forward else -1.0

    def mile_at(distance: float) -> float:
        return known_mile + sign * (distance - known_m) / METRES_PER_MILE

    def distance_at(mile: float) -> float:
        return known_m + (mile - known_mile) / sign * METRES_PER_MILE

    start_mile, end_mile = mile_at(0.0), mile_at(length_m)
    lo, hi = (start_mile, end_mile) if start_mile <= end_mile else (end_mile, start_mile)
    first, last = math.ceil(lo - 1e-9), math.floor(hi + 1e-9)
    posts = []
    for mile in range(first, last + 1):
        distance = distance_at(mile)
        if -1e-6 <= distance <= length_m + 1e-6:
            posts.append((mile, min(length_m, max(0.0, distance))))
    return posts


def run_pieces(measure, fid) -> list:
    """Segments of the connected stretch that contains ``fid``, in order from its start."""
    run = measure.run.get(fid)
    pieces = [item for item in (
        (seg, geom, length, start) for seg, (geom, length, start) in measure.segs.items()
        if measure.run.get(seg) == run)]
    pieces.sort(key=lambda item: item[3])
    return pieces


def point_on_pieces(pieces, distance_m: float):
    """``(segment id, point)`` at a distance from the start of the stretch, or None."""
    if not pieces:
        return None
    for fid, geom, length, start in pieces:
        if distance_m <= start + length + 1e-4:
            frac = 0.0 if length <= 0 else min(1.0, max(0.0, (distance_m - start) / length))
            point = geom.interpolate(frac * (geom.length() or 1.0)).asPoint()
            return fid, point
    fid, geom, _length, _start = pieces[-1]
    return fid, geom.interpolate(geom.length() or 0.0).asPoint()


def posts_on_run(measure, fid, known_m: float, known_mile: float, forward: bool):
    """``([(mile, segment id, point)], length_m)`` for one connected stretch."""
    pieces = run_pieces(measure, fid)
    if not pieces:
        return [], 0.0
    total = max(start + length for _fid, _geom, length, start in pieces)
    placed = []
    for mile, distance in whole_miles(total, known_m, known_mile, forward):
        spot = point_on_pieces(pieces, distance)
        if spot is not None:
            placed.append((mile, spot[0], spot[1]))
    return placed, total


def on_stretch(point, pieces, tol: float) -> bool:
    """True when ``point`` is within ``tol`` of this stretch."""
    limit = float(tol) * float(tol)
    for _fid, geom, _length, _start in pieces:
        hit = geom.closestSegmentWithContext(point)
        if hit and hit[0] >= 0 and hit[0] <= limit:
            return True
    return False


def address_at(from_n, to_n, frac: float):
    """The address the From/To range gives at this fraction. None when the side has no range."""
    if from_n is None and to_n is None:
        return None
    if from_n is None or to_n is None:
        return float(from_n if from_n is not None else to_n)
    return float(from_n) + (float(to_n) - float(from_n)) * float(frac)


def in_mile_block(mile: float, address: float, per_mile: float) -> bool:
    """True when ``address`` is in this mile's block. A mile of 1000 numbers is the 12000s at mile 12."""
    if per_mile <= 0:
        return False
    lo = float(mile) * float(per_mile)
    slop = float(per_mile) * 0.02
    return (lo - slop) <= float(address) < (lo + float(per_mile) + slop)


def block_phrase(mile: float, per_mile: float) -> str:
    start = int(round(float(mile) * float(per_mile)))
    if int(round(per_mile)) == 1000:
        return f"the {start}s"
    return f"about {start}"


def compare_marker(mile, route: str, per_mile: float, sides: Sequence[Tuple[str, Optional[float]]]):
    """
    ``(code, message)`` when the marker does not sit in its address block, else None.

    ``sides`` is ``(side, address or None)``. A side with no range is skipped.
    shortcut: the marker passes when either side is in the block, so one empty
    side does not hide a good range. Check each side on its own if a county asks.
    """
    road = route or "this road"
    mile_n = int(round(float(mile)))
    known = [(side, addr) for side, addr in sides if addr is not None]
    if not known:
        return ("MILE_NO_RANGE", f"Mile {mile_n:g} on {road} has no address range to compare.")
    bad = [(side, addr) for side, addr in known if not in_mile_block(mile_n, addr, per_mile)]
    if len(bad) < len(known):
        return None
    shown = ", ".join(f"{side} about {int(round(addr))}" for side, addr in bad)
    per = int(round(per_mile))
    return ("MILE_RANGE",
            f"Mile {mile_n:g} on {road} sits where the range is {shown}, not {block_phrase(mile_n, per_mile)} "
            f"({per} numbers per mile). The road may be numbered from the wrong end.")


def mile_range_issues(ctx) -> list:
    """Compare each mile marker to the address range on the centerline at that point."""
    from qgis.core import QgsPointXY

    from .geometry_utils import metres_to_layer_units
    from .project_config import layer_for
    from .rules import WARNING, Issue
    from .schema import SIDE_FIELDS
    from .streets import names as N

    layer = layer_for(ctx.pcfg.addresses, "mile")
    if layer is None:
        return []
    per = numbers_per_mile(ctx.pcfg.addresses.distance_per_number, ctx.pcfg.addresses.distance_units)
    tol = metres_to_layer_units(20.0, ctx.rcl.crs())
    if tol <= 0:
        tol = 20.0
    issues = []
    measures = {}
    for feat in layer.getFeatures():
        if not feat.hasGeometry():
            continue
        mile = _number(_value(layer, feat, "Mile"))
        if mile is None:
            continue
        route = N.clean(_value(layer, feat, "Route"))
        sid = N.clean(_value(layer, feat, "StreetID"))
        point = _xy(feat.geometry())
        if point is None:
            continue
        key = sid or route.upper()
        if key not in measures:
            measures[key] = _measure_for(ctx, sid, route)
        measure = measures[key]
        loc = measure.locate(QgsPointXY(point)) if measure is not None and measure.segs else None
        if loc is None or loc[4] > tol * tol:
            issues.append(Issue(feat.id(), WARNING, "MILE_OFF_ROAD",
                                f"Mile {int(round(mile)):g} on {route or 'this road'} is not on a centerline."))
            continue
        _dist, seg_fid, frac, _direction, _sq = loc
        seg = next(ctx.rcl.getFeatures(_fid_request(seg_fid)), None)
        if seg is None:
            continue
        num_frac = measure.numbering_fraction(seg_fid, frac)
        sides = []
        for side in ("L", "R"):
            sides.append((side, address_at(ctx.rcl_acc.get_int(seg, SIDE_FIELDS[side]["from"]),
                                           ctx.rcl_acc.get_int(seg, SIDE_FIELDS[side]["to"]), num_frac)))
        found = compare_marker(mile, route or _road_name(ctx, seg), per, sides)
        if found:
            issues.append(Issue(feat.id(), WARNING, found[0], found[1]))
    return issues


def apply_posts(layer, route: str, street_id: str, direction: str, placed, pieces, tol: float) -> int:
    """Replace markers of this street that sit on this stretch, then add ``placed`` points."""
    from qgis.core import QgsGeometry, QgsVectorLayerUtils, QgsWkbTypes

    from .layer_access import ConfigError, ensure_editable
    from .streets import names as N
    from .finder import names_match

    old = []
    for feat in layer.getFeatures():
        if not feat.hasGeometry():
            continue
        sid = N.clean(_value(layer, feat, "StreetID"))
        name = N.clean(_value(layer, feat, "Route"))
        same = (street_id and sid == street_id) or (not sid and names_match(route, name))
        point = _xy(feat.geometry())
        if same and point is not None and on_stretch(point, pieces, tol):
            old.append(feat.id())
    ensure_editable(layer)
    layer.beginEditCommand("NENA: mile markers")
    try:
        for fid in old:
            if not layer.deleteFeature(fid):
                raise ConfigError("Could not replace the mile markers already on this road.")
        multi = QgsWkbTypes.isMultiType(layer.wkbType())
        fields = layer.fields()
        for mile, point in placed:
            geom = QgsGeometry.fromPointXY(point)
            if multi:
                geom.convertToMultiType()
            attrs = {}
            for name, val in (("Route", route or None), ("Mile", int(mile)),
                              ("Direction", direction), ("StreetID", street_id or None)):
                idx = fields.lookupField(name)
                if idx >= 0:
                    attrs[idx] = val
            created = QgsVectorLayerUtils.createFeature(layer, geom, attrs, layer.createExpressionContext())
            if not layer.addFeature(created):
                raise ConfigError("The mile marker layer refused a point.")
        layer.endEditCommand()
    except Exception:
        layer.destroyEditCommand()
        raise
    return len(placed)


def _value(layer, feat, name):
    from ..compat import py_value
    idx = layer.fields().lookupField(name)
    if idx < 0:
        return None
    return py_value(feat.attribute(idx))


def _number(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _xy(geom):
    if geom is None or geom.isNull() or geom.isEmpty():
        return None
    if geom.isMultipart() and hasattr(geom, "asMultiPoint"):
        pts = list(geom.asMultiPoint() or [])
        return pts[0] if pts else None
    return geom.asPoint()


def _fid_request(fid):
    from qgis.core import QgsFeatureRequest
    return QgsFeatureRequest().setFilterFid(fid)


def _road_name(ctx, feat) -> str:
    from .streets import names as N
    _sid, parts = ctx.street_of(feat)
    return N.full_name(parts)


def _measure_for(ctx, street_id: str, route: str):
    from .finder import names_match
    from .streets import names as N

    if street_id:
        for feat in ctx.rcl.getFeatures():
            if N.clean(ctx.rcl_acc.get(feat, "StreetID")) == street_id:
                return ctx.measure_for(feat)
        return None
    for feat in ctx.rcl.getFeatures():
        _sid, parts = ctx.street_of(feat)
        if names_match(route, N.full_name(parts)):
            return ctx.measure_for(feat)
    return None
