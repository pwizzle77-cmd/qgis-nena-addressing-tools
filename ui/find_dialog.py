# -*- coding: utf-8 -*-
"""Type a house number and street, an intersection, or a milepost, and zoom there."""

from qgis.core import QgsCoordinateTransform, QgsPointXY, QgsProject, QgsRectangle
from qgis.PyQt.QtWidgets import QDialogButtonBox, QHBoxLayout, QLineEdit, QVBoxLayout

from ..compat import py_value
from ..core.finder import match_addresses, match_crossings, match_miles, parse_query
from ..core.geometry_utils import metres_to_layer_units
from ..core.streets import names as N
from .widgets import NormalDialog, hint
from ..i18n import tr

_NAME_PARTS = ("St_PreMod", "St_PreDir", "St_PreTyp", "St_PreSep", "St_Name", "St_PosTyp", "St_PosDir", "St_PosMod")


class FindDialog(NormalDialog):
    def __init__(self, parent, iface, centerline, address, mile, notify):
        super().__init__(parent)
        self.iface = iface
        self.centerline = centerline
        self.address = address
        self.mile = mile
        self.notify = notify
        self.setWindowTitle(tr("Find"))
        lay = QVBoxLayout(self)
        lay.addWidget(hint("123 Main St, Main and 1st, or mile 14, SR 47"))
        row = QHBoxLayout()
        self.ed = QLineEdit()
        self.ed.setPlaceholderText(tr("123 Main St"))
        self.ed.returnPressed.connect(self._find)
        row.addWidget(self.ed, 1)
        buttons = QDialogButtonBox()
        go = buttons.addButton(tr("Find"), QDialogButtonBox.ButtonRole.AcceptRole)
        go.clicked.connect(self._find)
        buttons.rejected.connect(self.reject)
        buttons.addButton(QDialogButtonBox.StandardButton.Close)
        row.addWidget(buttons)
        lay.addLayout(row)

    def _find(self):
        parsed = parse_query(self.ed.text())
        if parsed is None:
            self.notify("Info", tr("Type a house number and street, two streets (Main and 1st), "
                                "or a milepost (mile 14, SR 47)."))
            return
        kind = parsed["kind"]
        if kind == "address":
            self._address(parsed)
        elif kind == "intersection":
            self._crossing(parsed)
        else:
            self._mile(parsed)

    def _address(self, parsed):
        rows = []
        layer = self.address
        if layer is None:
            self.notify("Warning", tr("Choose the address layer in the Addresses window first."))
            return
        for feat in layer.getFeatures():
            if not feat.hasGeometry():
                continue
            number = _int(_text(feat, layer, "Add_Number"))
            if number is None:
                continue
            name = _text(feat, layer, "FullName") or _joined(feat, layer)
            point = _point(feat.geometry())
            if point is None:
                continue
            rows.append((feat.id(), number, _text(feat, layer, "AddNum_Suf"), name, point))
        hits = match_addresses(rows, parsed["number"], parsed["street"], parsed["suffix"])
        if not hits:
            self.notify("Info", tr('No address matched {0}.').format(self.ed.text().strip()))
            return
        fid, _number, _suffix, name, point = hits[0]
        layer.selectByIds([fid])
        _zoom(self.iface, layer, point)
        extra = f" {len(hits)} matches; showing the first." if len(hits) > 1 else ""
        self.notify("Success", f"{parsed['number']}{parsed['suffix']} {name}.{extra}")

    def _crossing(self, parsed):
        layer = self.centerline
        if layer is None:
            self.notify("Warning", tr("Choose the centerline layer in a NENA window first."))
            return
        roads = []
        for feat in layer.getFeatures():
            if not feat.hasGeometry():
                continue
            roads.append((feat.id(), _text(feat, layer, "FullName") or _joined(feat, layer), feat.geometry()))
        hits = match_crossings(roads, parsed["a"], parsed["b"])
        if not hits:
            self.notify("Info", tr('No crossing of {0} and {1}.').format(parsed['a'], parsed['b']))
            return
        fid_a, fid_b, point = hits[0]
        layer.selectByIds([fid_a, fid_b])
        _zoom(self.iface, layer, point)
        extra = f" {len(hits)} crossings; showing the first." if len(hits) > 1 else ""
        self.notify("Success", tr('{0} and {1}.{2}').format(parsed['a'], parsed['b'], extra))

    def _mile(self, parsed):
        layer = self.mile
        if layer is None:
            self.notify("Warning", tr("Add mile markers first. Click Miles, then a road."))
            return
        rows = []
        for feat in layer.getFeatures():
            mile = _float(_text(feat, layer, "Mile"))
            if mile is None or not feat.hasGeometry():
                continue
            point = _point(feat.geometry())
            if point is None:
                continue
            rows.append((feat.id(), mile, _text(feat, layer, "Route"), point))
        hits, exact = match_miles([(row[0], row[1], row[2]) for row in rows], parsed["mile"], parsed["route"])
        if not hits:
            self.notify("Info", tr('No mile marker matched {0}.').format(self.ed.text().strip()))
            return
        chosen = next(row for row in rows if row[0] == hits[0][0])
        layer.selectByIds([chosen[0]])
        _zoom(self.iface, layer, chosen[3])
        note = "" if exact else f" Mile {chosen[1]:g} is the nearest marker."
        self.notify("Success", tr('Mile {0:g} on {1}.{2}').format(chosen[1], chosen[2], note))


def _text(feat, layer, name) -> str:
    idx = layer.fields().lookupField(name)
    if idx < 0:
        return ""
    return N.clean(py_value(feat.attribute(idx)))


def _joined(feat, layer) -> str:
    return N.full_name({part: _text(feat, layer, part) for part in _NAME_PARTS})


def _int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _point(geom):
    if geom is None or geom.isEmpty():
        return None
    if geom.isMultipart() and hasattr(geom, "asMultiPoint"):
        pts = list(geom.asMultiPoint() or [])
        return pts[0] if pts else None
    return geom.asPoint()


def _zoom(iface, layer, point):
    canvas = iface.mapCanvas()
    dest = canvas.mapSettings().destinationCrs()
    pt = QgsPointXY(point)
    source = layer.crs() if layer is not None else dest
    if source.isValid() and dest.isValid() and source != dest:
        pt = QgsCoordinateTransform(source, dest, QgsProject.instance()).transform(pt)
    step = metres_to_layer_units(250.0, dest if dest.isValid() else source)
    if step <= 0:
        step = 250.0
    canvas.setExtent(QgsRectangle(pt.x() - step, pt.y() - step, pt.x() + step, pt.y() + step))
    canvas.refresh()
