# -*- coding: utf-8 -*-
"""
Mile markers. Click a road, type the mile at that click, and the other whole
miles are added from the length of the connected road.
"""

from qgis.core import QgsFeatureRequest, QgsGeometry, QgsMessageLog, QgsPointLocator, QgsPointXY
from qgis.gui import QgsMapTool, QgsSnapIndicator, QgsVertexMarker
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QComboBox, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QVBoxLayout

from ..compat import msg_level
from ..core.addressing import engine as E
from ..core.geometry_utils import metres_to_layer_units
from ..core.layer_access import ConfigError
from ..core.mileposts import METRES_PER_MILE, apply_posts, posts_on_run, run_pieces
from ..core.project_tables import ensure_extra_layers
from ..core.streets import names as N
from ..core.styles import style_mile
from .widgets import NormalDialog, hint
from ..i18n import tr


class MileDialog(NormalDialog):
    """The mile at the click, and which way the miles increase."""

    def __init__(self, parent, road: str, length_miles: float):
        super().__init__(parent)
        self.setWindowTitle(tr("Mile markers"))
        lay = QVBoxLayout(self)
        lay.addWidget(hint(f"<b>{road}</b> is {length_miles:.2f} miles on this connected stretch. "
                           "Whole miles that fall on it are added. Markers already on this stretch are replaced."))
        form = QFormLayout()
        self.sp = QDoubleSpinBox()
        self.sp.setRange(-1000, 100000)
        self.sp.setDecimals(2)
        self.sp.setValue(0)
        self.sp.setToolTip(tr("The mile at the point you clicked. 12.4 places mile 12 and mile 13 around it."))
        form.addRow(tr("Mile at this click"), self.sp)
        self.cb = QComboBox()
        self.cb.addItem(tr("Miles increase toward the end of the road (From → To)"), True)
        self.cb.addItem(tr("Miles increase toward the start of the road (To → From)"), False)
        form.addRow(tr("Direction"), self.cb)
        lay.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add mile markers")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self):
        return float(self.sp.value()), bool(self.cb.currentData())


class MileTool(QgsMapTool):
    """Click the road where a mile is known. The other whole miles follow from the length."""

    def __init__(self, canvas, get_context, notify):
        super().__init__(canvas)
        self.get_context = get_context
        self.notify = notify
        self.snap = QgsSnapIndicator(canvas)
        self.marker = QgsVertexMarker(canvas)
        icons = getattr(QgsVertexMarker, "IconType", QgsVertexMarker)
        self.marker.setIconType(icons.ICON_CIRCLE)
        self.marker.setColor(QColor(20, 70, 120))
        self.marker.setIconSize(14)
        self.marker.setPenWidth(3)
        self.marker.hide()
        self.setCursor(Qt.CursorShape.CrossCursor)

    def canvasMoveEvent(self, event):  # noqa: N802
        try:
            ctx = self.get_context()
        except ConfigError:
            return
        pt = self.toLayerCoordinates(ctx.rcl, event.mapPoint())
        snapped = E.snap_access(ctx, pt)
        if snapped is None:
            self.marker.hide()
            return
        self.marker.setCenter(self.toMapCoordinates(ctx.rcl, snapped[1]))
        self.marker.show()

    def canvasReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self.canvas().unsetMapTool(self)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        try:
            ctx = self.get_context()
        except ConfigError as exc:
            self.notify("Warning", str(exc))
            return
        pt = self.toLayerCoordinates(ctx.rcl, event.mapPoint())
        snapped = E.snap_access(ctx, pt)
        if snapped is None:
            self.notify("Info", tr("Click a road."))
            return
        segment_fid, access = snapped
        gap = QgsGeometry.fromPointXY(pt).distance(QgsGeometry.fromPointXY(access))
        if gap > self._radius(ctx) * 3:
            self.notify("Info", tr("Click a road."))
            return
        self._place(ctx, segment_fid, access)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.canvas().unsetMapTool(self)
            event.accept()
            return
        event.ignore()

    def _radius(self, ctx):
        radius = QgsMapTool.searchRadiusMU(self.canvas())
        origin = self.toLayerCoordinates(ctx.rcl, QgsPointXY(0, 0))
        other = self.toLayerCoordinates(ctx.rcl, QgsPointXY(radius, 0))
        return max(abs(other.x() - origin.x()), abs(other.y() - origin.y()), 1e-9)

    def _place(self, ctx, segment_fid, access):
        feat = next(ctx.rcl.getFeatures(QgsFeatureRequest().setFilterFid(segment_fid)), None)
        if feat is None:
            self.notify("Warning", tr("Centerline not found."))
            return
        measure = ctx.measure_for(feat)
        loc = measure.locate(access, only_fid=segment_fid)
        if loc is None:
            self.notify("Warning", tr("Could not measure along this road."))
            return
        known_m = loc[0]
        _sid, parts = ctx.street_of(feat)
        road = N.full_name(parts) or "This road"
        pieces = run_pieces(measure, segment_fid)
        total = max((start + length for _f, _g, length, start in pieces), default=0.0)
        dlg = MileDialog(self.canvas().window(), road, total / METRES_PER_MILE)
        if not dlg.exec():
            return
        known_mile, forward = dlg.values()
        placed, _total = posts_on_run(measure, segment_fid, known_m, known_mile, forward)
        if not placed:
            self.notify("Info", tr('No whole mile falls on this {0:.2f} mile stretch.').format(total / METRES_PER_MILE))
            return
        try:
            layers, _created = ensure_extra_layers(ctx.pcfg, ctx.rcl)
            layer = layers.get("mile")
            if layer is None:
                raise ConfigError("Choose the centerline layer in a NENA window first.")
            tol = metres_to_layer_units(20.0, ctx.rcl.crs()) or 20.0
            street_id = _sid
            n = apply_posts(layer, road, street_id, "FT" if forward else "TF",
                            [(mile, point) for mile, _fid, point in placed], pieces, tol)
        except ConfigError as exc:
            self.notify("Warning", str(exc))
            return
        style_mile(layer)
        layer.triggerRepaint()
        miles = [mile for mile, _fid, _point in placed]
        way = "toward the end of the road" if forward else "toward the start of the road"
        self.notify("Success", tr('Added {0} mile marker(s) on {1}, miles {2:g}–{3:g}. Miles increase {4}.').format(n, road, min(miles), max(miles), way))

    def deactivate(self):
        self.marker.hide()
        self.snap.setMatch(QgsPointLocator.Match())
        super().deactivate()

    def cleanup(self):
        try:
            self.canvas().scene().removeItem(self.marker)
        except (RuntimeError, AttributeError) as err:
            QgsMessageLog.logMessage(
                f"mile_tool.cleanup: marker was already removed: {err!r}",
                "NENA Addressing and RCL Tools", msg_level("Info"))
