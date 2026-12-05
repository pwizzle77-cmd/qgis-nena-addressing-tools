# -*- coding: utf-8 -*-
"""Copy features from an existing layer into a schema layer."""

import contextlib

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureRequest,
                       QgsFeatureSink, QgsGeometry, QgsMessageLog, QgsPointXY, QgsProject, QgsVectorDataProvider,
                       QgsWkbTypes)

from ..compat import msg_level, py_value, tell
from .layer_access import ConfigError
from .schema import normalize_name
from .schema_pack import convert_value
from .streets.names import NAME_PARTS, index_master_names, lookup_master_name

BATCH = 2000

_SKIP_FIELDS = {
    "fid", "ogc_fid", "objectid", "object_id", "gdb_geomattr_data",
    "shape", "shape_length", "shape_area", "shape_len",
}


def destination_fields(layer) -> list:
    """Attribute names import may fill. Primary keys and geometry housekeeping are left out."""
    pk = set()
    try:
        pk = set(layer.primaryKeyAttributes() or [])
    except Exception:  # noqa: BLE001
        pk = set()
    names = []
    for i, fld in enumerate(layer.fields()):
        if i in pk or fld.name().lower() in _SKIP_FIELDS:
            continue
        names.append(fld.name())
    return names


def source_field_names(layer) -> list:
    return [f.name() for f in layer.fields()]


def _spatial(layer) -> bool:
    if layer is None:
        return False
    try:
        if layer.wkbType() == Qgis.WkbType.NoGeometry:
            return False
    except Exception:  # noqa: BLE001
        return False
    null = getattr(Qgis.GeometryType, "Null", None)
    unknown = getattr(Qgis.GeometryType, "Unknown", None)
    return layer.geometryType() not in (null, unknown)


def _geom_label(layer) -> str:
    try:
        return QgsWkbTypes.displayString(layer.wkbType())
    except Exception:  # noqa: BLE001
        return "another geometry type"


def geometry_problem(source, dest) -> str:
    """Empty when a copy from source to dest is possible."""
    if source is None or dest is None:
        return ""
    if source.id() == dest.id():
        return "The source and the destination are the same layer."
    if _spatial(dest) and not _spatial(source):
        return f"'{source.name()}' has no geometry, so it cannot fill '{dest.name()}'."
    if _spatial(dest) and _spatial(source) and source.geometryType() != dest.geometryType():
        return (f"'{source.name()}' is {_geom_label(source)} and '{dest.name()}' is {_geom_label(dest)}. "
                f"Choose a {_geom_label(dest)} source.")
    return ""


def _can_add(layer) -> bool:
    provider = layer.dataProvider()
    if provider is None:
        return False
    enum = getattr(QgsVectorDataProvider, "Capability", QgsVectorDataProvider)
    flag = getattr(enum, "AddFeatures", None)
    if flag is None:
        return True
    return bool(provider.capabilities() & flag)


def _kind_of(field) -> str:
    name = (field.typeName() or "").lower()
    if any(k in name for k in ("date", "time")):
        return "datetime"
    if any(k in name for k in ("double", "real", "float", "numeric", "decimal")):
        return "double"
    if any(k in name for k in ("char", "text", "string", "varchar", "nvarchar")):
        return "string"
    if "int" in name or name in ("long", "short", "integer64", "smallint", "bigint"):
        return "int"
    with contextlib.suppress(Exception):
        from qgis.PyQt.QtCore import QMetaType
        kind = field.type()
        ints = {QMetaType.Type.Int, QMetaType.Type.Long, QMetaType.Type.LongLong,
                QMetaType.Type.UInt, QMetaType.Type.ULong, QMetaType.Type.ULongLong, QMetaType.Type.Short}
        floats = {QMetaType.Type.Double, QMetaType.Type.Float}
        dates = {QMetaType.Type.QDate, QMetaType.Type.QDateTime, QMetaType.Type.QTime}
        if kind in ints:
            return "int"
        if kind in floats:
            return "double"
        if kind in dates:
            return "datetime"
    return "string"


def _street_name_blank(pairs, name_idx, feat) -> bool:
    """True when this row would create a master street with no street name."""
    src_i = next((si for di, si, _kind in pairs if di == name_idx), None)
    if src_i is None:
        return True
    return not str(_plain(feat.attribute(src_i)) or "").strip()


def _plain(value):
    value = py_value(value)
    if value is None:
        return None
    to_py = getattr(value, "toPyDateTime", None)
    if callable(to_py):
        try:
            return to_py()
        except Exception:  # noqa: BLE001
            to_s = getattr(value, "toString", None)
            if callable(to_s):
                return to_s("yyyy-MM-dd HH:mm:ss")
    to_date = getattr(value, "toPyDate", None)
    if callable(to_date):
        with contextlib.suppress(Exception):
            return to_date()
    return value


def _transform(source, dest):
    if not _spatial(source) or not _spatial(dest):
        return None
    if not source.crs().isValid() or not dest.crs().isValid():
        return None
    if source.crs() == dest.crs():
        return None
    return QgsCoordinateTransform(source.crs(), dest.crs(), QgsProject.instance().transformContext())


def _transform_ok(code) -> bool:
    success = getattr(getattr(Qgis, "GeometryOperationResult", None), "Success", 0)
    return code in (0, success, None)


def _conform(geom: QgsGeometry, dest_wkb) -> bool:
    """Match single/multi. Returns True when a multi-part geometry was reduced to its first part."""
    reduced = False
    dest_multi = QgsWkbTypes.isMultiType(dest_wkb)
    src_multi = QgsWkbTypes.isMultiType(geom.wkbType())
    if not dest_multi and src_multi:
        body = geom.constGet()
        reduced = body is not None and body.numGeometries() > 1
        geom.convertToSingleType()
    elif dest_multi and not src_multi:
        geom.convertToMultiType()
    return reduced


def _fast_flag():
    enum = getattr(QgsFeatureSink, "Flag", QgsFeatureSink)
    return getattr(enum, "FastInsert", 0)


def _add(provider, batch):
    flag = _fast_flag()
    if flag:
        try:
            return provider.addFeatures(batch, flag)
        except TypeError as err:
            QgsMessageLog.logMessage(
                f"importer._add: provider does not accept the fast-insert flag, retrying without it: {err!r}",
                "NENA Addressing and RCL Tools", msg_level("Info"))
    return provider.addFeatures(batch)


def _accepted(res, batch_len):
    if isinstance(res, tuple):
        ok = bool(res[0])
        feats = res[1] if len(res) > 1 else None
    else:
        ok, feats = bool(res), None
    if not ok:
        return False, 0
    if feats:
        return True, len(feats)
    return True, batch_len


COORDINATE_FIELDS = {"LONGITUDE", "LATITUDE"}
_FULL_ROAD = {
    "FULLNAME", "FULLSTREET", "STREETFULL", "FULLROAD", "FULLROADNAME",
    "STFULL", "FULLSTNAME", "RDFULL",
}


def _is_zero(value) -> bool:
    try:
        return float(value) == 0.0
    except (TypeError, ValueError):
        return False


def coordinates_to_write(lon, lat, xy, to_wgs):
    """Keep a real longitude/latitude pair. Fill an empty or zero value from the point."""
    def missing(value):
        return value is None or _is_zero(value)

    if not missing(lon) and not missing(lat):
        return lon, lat, False
    x, y = to_wgs(xy)
    return (x if missing(lon) else lon), (y if missing(lat) else lat), True


def _as_point(geom):
    if geom is None or geom.isEmpty():
        return None
    try:
        if geom.type() != Qgis.GeometryType.Point:
            return None
    except Exception:  # noqa: BLE001
        return None
    body = geom.centroid() if geom.isMultipart() else geom
    point = body.asPoint()
    return point.x(), point.y()


def _wgs84(layer, xy):
    src = layer.crs()
    if getattr(src, "authid", lambda: "")() == "EPSG:4326":
        return round(xy[0], 7), round(xy[1], 7)
    point = QgsCoordinateTransform(
        src, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance()).transform(QgsPointXY(xy[0], xy[1]))
    return round(point.x(), 7), round(point.y(), 7)


def _point_layer(layer) -> bool:
    try:
        return layer.geometryType() == Qgis.GeometryType.Point
    except Exception:  # noqa: BLE001
        return False


def _parts_unmapped(field_map) -> bool:
    mapped = {normalize_name(name) for name, src in (field_map or {}).items() if src}
    return not any(normalize_name(part) in mapped for part in NAME_PARTS)


def _full_name_field(dest_fields, field_map) -> int:
    for name, src in (field_map or {}).items():
        if src and normalize_name(name) in _FULL_ROAD:
            return dest_fields.lookupField(name)
    return -1


def _master_index(master, abbreviations):
    if master is None:
        return None
    from .streets.repository import StreetRepository
    try:
        records = StreetRepository(master).records()
    except ConfigError:
        return None
    return index_master_names(records, abbreviations)


def import_layer(source, dest, field_map, selected_only: bool = False, progress=None,
                 master=None, abbreviations=None) -> dict:
    """
    Copy features into ``dest`` and save them immediately.

    ``field_map`` is destination field name -> source field name.
    When the road-name parts are not mapped and a full road name is, empty parts
    are filled from ``master`` (the street-name table).
    """
    problem = geometry_problem(source, dest)
    if problem:
        raise ConfigError(problem)
    if dest.isEditable():
        if dest.isModified():
            raise ConfigError(f"Save or discard edits on '{dest.name()}' before importing.")
        dest.rollBack()
    if not _can_add(dest):
        raise ConfigError(f"'{dest.name()}' cannot accept new features.")

    spatial = _spatial(dest)
    pairs = []
    dest_fields = dest.fields()
    src_fields = source.fields()
    for dest_name, src_name in (field_map or {}).items():
        if not src_name:
            continue
        di = dest_fields.lookupField(dest_name)
        si = src_fields.lookupField(src_name)
        if di < 0 or si < 0:
            continue
        pairs.append((di, si, _kind_of(dest_fields.field(di))))
    if not pairs and not spatial:
        raise ConfigError(f"No fields were mapped onto '{dest.name()}'.")

    transform = _transform(source, dest)
    req = QgsFeatureRequest()
    total = source.featureCount()
    if selected_only:
        ids = list(source.selectedFeatureIds())
        if not ids:
            raise ConfigError(f"'{source.name()}' has no selected features.")
        req.setFilterFids(ids)
        total = len(ids)

    written = skipped = null_geom = bad_values = multipart = blank = zero_coords = filled_coords = 0
    names_filled = names_unmatched = 0
    fill_lonlat = spatial and _point_layer(dest)
    full_i = _full_name_field(dest_fields, field_map) if _parts_unmapped(field_map) else -1
    name_index = _master_index(master, abbreviations) if full_i >= 0 else None
    part_idx = {part: dest_fields.lookupField(part) for part in NAME_PARTS} if name_index else {}
    sid_i = dest_fields.lookupField("StreetID") if name_index else -1
    lon_i = dest_fields.lookupField("Longitude") if fill_lonlat else -1
    lat_i = dest_fields.lookupField("Latitude") if fill_lonlat else -1
    coord_fields = {i for i in range(dest_fields.count())
                    if dest_fields.at(i).name().upper() in COORDINATE_FIELDS}
    seen = 0
    batch = []
    name_idx = dest_fields.lookupField("St_Name") if not spatial else -1

    def tick():
        if total and total > 0 and (seen % 200 == 0 or seen == total):
            tell(progress, 100.0 * seen / max(total, 1),
                 "Importing %s: %s of %s" % (dest.name(), f"{seen:,}", f"{total:,}"))

    def flush():
        nonlocal written, batch
        if not batch:
            return
        ok, count = _accepted(_add(dest.dataProvider(), batch), len(batch))
        if not ok:
            raise ConfigError(
                f"Import into '{dest.name()}' stopped after {written} feature(s). "
                f"The destination rejected a batch. The features already accepted are saved.")
        written += count
        batch = []

    for feat in source.getFeatures(req):
        seen += 1
        if name_idx >= 0 and _street_name_blank(pairs, name_idx, feat):
            blank += 1
            tick()
            continue
        nf = QgsFeature(dest_fields)
        zero_seen = False
        for di, si, kind in pairs:
            try:
                value = convert_value(_plain(feat.attribute(si)), kind)
            except (TypeError, ValueError):
                nf.setAttribute(di, None)
                bad_values += 1
                continue
            if di in coord_fields and value is not None and _is_zero(value):
                value, zero_seen = None, True     # 0, 0 is "not recorded", not a place in the ocean
            nf.setAttribute(di, value)
        if zero_seen:
            zero_coords += 1
        if spatial:
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                null_geom += 1
                tick()
                continue
            g = QgsGeometry(geom)
            if transform is not None:
                if not _transform_ok(g.transform(transform)):
                    skipped += 1
                    tick()
                    continue
            if _conform(g, dest.wkbType()):
                multipart += 1
            nf.setGeometry(g)
            xy = _as_point(g) if lon_i >= 0 and lat_i >= 0 else None
            if xy is not None:
                lon, lat, did = coordinates_to_write(
                    py_value(nf.attribute(lon_i)), py_value(nf.attribute(lat_i)), xy, lambda p: _wgs84(dest, p))
                if did:
                    nf.setAttribute(lon_i, lon)
                    nf.setAttribute(lat_i, lat)
                    filled_coords += 1
        if name_index is not None:
            text = _plain(nf.attribute(full_i))
            rec = lookup_master_name(text, name_index, abbreviations) if text else None
            if not text or rec is None:
                if text:
                    names_unmatched += 1
            else:
                wrote = False
                for part, di in part_idx.items():
                    if di < 0 or _plain(nf.attribute(di)):
                        continue
                    value = (rec.parts.get(part) or "").strip()
                    if not value:
                        continue
                    nf.setAttribute(di, value)
                    wrote = True
                if sid_i >= 0 and rec.street_id and not _plain(nf.attribute(sid_i)):
                    nf.setAttribute(sid_i, rec.street_id)
                    wrote = True
                if wrote:
                    names_filled += 1
        batch.append(nf)
        if len(batch) >= BATCH:
            flush()
        tick()
    flush()
    dest.updateExtents()
    with contextlib.suppress(Exception):  # the features are already stored
        dest.reload()
    dest.triggerRepaint()
    tell(progress, 100, "Imported %s" % dest.name())
    return {
        "written": written,
        "skipped": skipped,
        "blank": blank,
        "zero_coordinates": zero_coords,
        "coordinates_filled": filled_coords,
        "null_geometry": null_geom,
        "bad_values": bad_values,
        "multipart": multipart,
        "mapped": len(pairs),
        "names_filled": names_filled,
        "names_unmatched": names_unmatched,
    }
