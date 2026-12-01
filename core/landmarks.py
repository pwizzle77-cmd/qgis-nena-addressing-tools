# -*- coding: utf-8 -*-
"""
Landmarks are their own points: a name, a type, and the side of the road.

They are not address points. A place with no house number stays out of the
site/structure table, so the address check does not flag it.

A landmark placed on or near an address can store that address's Site_NGUID.
The click offers the link. Leaving it blank stores no link.
"""

import math

from .schema import OPTIONAL, T_STRING, FieldDef

# shortcut: 15 m is "near" and 3 m is "on top of". A county that wants its own
# distance needs a setting; these two cover a building and its doorstep.
NEAR_M = 15.0
ON_TOP_M = 3.0

LANDMARK_TYPES = (
    "Government", "School", "Park", "Hospital", "Fire Station",
    "Police", "Church", "Tower", "Utility", "Other",
)

LANDMARK_FIELDS = (
    FieldDef("Name", OPTIONAL, T_STRING, 150, "Landmark name"),
    FieldDef("Type", OPTIONAL, T_STRING, 50, "What kind of place this is"),
    FieldDef("FullName", OPTIONAL, T_STRING, 254, "Road it sits on"),
    FieldDef("StreetID", OPTIONAL, T_STRING, 38, "Street this landmark belongs to"),
    FieldDef("Side", OPTIONAL, T_STRING, 1, "L or R, from the direction the road was drawn"),
    FieldDef("RCL_NGUID", OPTIONAL, T_STRING, 254, "Centerline it was placed from"),
    FieldDef("Site_NGUID", OPTIONAL, T_STRING, 254, "Address point this landmark is linked to"),
    FieldDef("MSAGComm", OPTIONAL, T_STRING, 100, "MSAG community"),
    FieldDef("ESN", OPTIONAL, T_STRING, 5, "Emergency service number"),
    FieldDef("Post_Code", OPTIONAL, T_STRING, 10, "ZIP code"),
    FieldDef("Post_Comm", OPTIONAL, T_STRING, 100, "Postal community"),
    FieldDef("Inc_Muni", OPTIONAL, T_STRING, 100, "Incorporated municipality"),
    FieldDef("Uninc_Comm", OPTIONAL, T_STRING, 100, "Unincorporated community"),
    FieldDef("Nbrhd_Comm", OPTIONAL, T_STRING, 100, "Neighborhood community"),
    FieldDef("County", OPTIONAL, T_STRING, 100, "County"),
    FieldDef("State", OPTIONAL, T_STRING, 2, "State"),
    FieldDef("Country", OPTIONAL, T_STRING, 2, "Country"),
    FieldDef("AddCode", OPTIONAL, T_STRING, 6, "Addressing code"),
    FieldDef("PSAP", OPTIONAL, T_STRING, 100, "PSAP"),
)


def nearby_addresses(layer, acc, point, tol):
    """
    Address points within ``tol`` (layer units) of ``point``.

    ``point`` is in the address layer's coordinates. Each hit is
    ``(Site_NGUID, label, distance)``. The nearest is first. An address with
    no Site_NGUID cannot be linked, so it is left out.
    """
    from qgis.core import QgsFeatureRequest, QgsRectangle

    if layer is None or acc is None or not acc.has("Site_NGUID") or tol <= 0:
        return []
    rect = QgsRectangle(point.x() - tol, point.y() - tol, point.x() + tol, point.y() + tol)
    hits = []
    for feat in layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
        nguid = str(acc.get(feat, "Site_NGUID") or "").strip()
        if not nguid or not feat.hasGeometry():
            continue
        xy = _xy(feat.geometry())
        if xy is None:
            continue
        dist = math.hypot(xy.x() - point.x(), xy.y() - point.y())
        if dist <= tol:
            hits.append((nguid, _address_label(acc, feat), dist))
    hits.sort(key=lambda item: item[2])
    return hits


def link_choice(nearby_m) -> int:
    """0 leaves the landmark unlinked. 1 selects the nearest when the click is on top of it."""
    if nearby_m and nearby_m[0][2] <= ON_TOP_M:
        return 1
    return 0


def _address_label(acc, feat) -> str:
    number = acc.get(feat, "Add_Number") if acc.has("Add_Number") else ""
    suffix = acc.get(feat, "AddNum_Suf") if acc.has("AddNum_Suf") else ""
    unit = acc.get(feat, "Unit") if acc.has("Unit") else ""
    name = acc.get(feat, "FullName") if acc.has("FullName") else ""
    bits = []
    if number not in (None, ""):
        bits.append(f"{number}{suffix or ''}")
    if unit not in (None, ""):
        bits.append(f"#{unit}")
    if name not in (None, ""):
        bits.append(str(name))
    return " ".join(bits) or "Address"


def _xy(geom):
    if geom is None or geom.isNull() or geom.isEmpty():
        return None
    if geom.isMultipart() and hasattr(geom, "asMultiPoint"):
        pts = list(geom.asMultiPoint() or [])
        return pts[0] if pts else None
    return geom.asPoint()


def write_landmark(layer, point, values) -> int:
    """Add one landmark point. ``values`` is field name to value. Returns the feature id."""
    from qgis.core import QgsGeometry, QgsVectorLayerUtils, QgsWkbTypes

    from .layer_access import ConfigError, ensure_editable

    ensure_editable(layer)
    layer.beginEditCommand("NENA: landmark")
    try:
        geom = QgsGeometry.fromPointXY(point)
        if QgsWkbTypes.isMultiType(layer.wkbType()):
            geom.convertToMultiType()
        fields = layer.fields()
        attrs = {}
        for name, value in values.items():
            if value in (None, ""):
                continue
            idx = fields.lookupField(name)
            if idx >= 0:
                attrs[idx] = value
        created = QgsVectorLayerUtils.createFeature(layer, geom, attrs, layer.createExpressionContext())
        if not layer.addFeature(created):
            raise ConfigError("The landmark layer refused the point.")
        layer.endEditCommand()
    except Exception:
        layer.destroyEditCommand()
        raise
    return created.id()
