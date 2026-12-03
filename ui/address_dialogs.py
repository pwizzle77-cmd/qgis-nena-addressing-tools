# -*- coding: utf-8 -*-
"""Dialogs: confirm a new address, re-address after a partial rename, database integrity SQL."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (QAbstractItemView, QComboBox, QDialogButtonBox, QFormLayout,
                                 QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                                 QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..core.addressing.ssap import PLACEMENT_VALUES
from ..core.landmarks import LANDMARK_TYPES
from .widgets import NormalDialog, hint
from ..i18n import tr


class AddressDialog(NormalDialog):
    """Review the calculated address before it is written."""

    def __init__(self, parent, plan, placement="Structure", _driveway_available=True, _create_driveway=False,
                 unit_types=(), statuses=(), types=(), placements=(), defaults=None):
        # The extra arguments stay so older callers still load.
        # Place address does not draw a driveway. Draw driveway is its own tool.
        super().__init__(parent)
        self.setWindowTitle(tr("New address"))
        self.plan = plan
        lay = QVBoxLayout(self)
        res = plan.result
        side = "left" if plan.side == "L" else "right"
        lay.addWidget(QLabel(f"<b>{res.label or '?'} {plan.full_name}</b>"))
        lay.addWidget(hint(f"{side} side ({'odd' if plan.parity == 'O' else 'even' if plan.parity == 'E' else 'any'})"
                           f", {plan.distance_m:.0f} m from this segment's numbering origin"
                           + (f" (raw {res.raw:.1f})" if res.raw is not None else "")))
        form = QFormLayout()
        row = QHBoxLayout()
        self.sp_number = QSpinBox()
        self.sp_number.setRange(0, 9999999)
        self.ed_suffix = QLineEdit(res.suffix)
        self.ed_suffix.setMaximumWidth(60)
        self.cb_choice = QComboBox()
        if res.needs_choice and res.options:
            self.cb_choice.addItems(res.options)
            self.cb_choice.currentTextChanged.connect(self._choice)
            self._choice(res.options[0])
        else:
            self.cb_choice.setVisible(False)
            self.sp_number.setValue(res.number or 0)
        row.addWidget(self.sp_number)
        row.addWidget(QLabel(tr("suffix")))
        row.addWidget(self.ed_suffix)
        row.addWidget(self.cb_choice)
        form.addRow(tr("Number"), row)
        self.cb_unit_type = QComboBox()
        self.cb_unit_type.addItem("", "")
        for code, label in unit_types or ():
            self.cb_unit_type.addItem(label, code)
        form.addRow(tr("Unit type"), self.cb_unit_type)
        self.ed_unit = QLineEdit()
        form.addRow(tr("Unit"), self.ed_unit)
        self.ed_landmark = QLineEdit()
        self.ed_landmark.setPlaceholderText(tr("optional name, when this address is also a landmark"))
        form.addRow(tr("Landmark"), self.ed_landmark)
        self.ed_mile = QLineEdit()
        self.ed_mile.setPlaceholderText(tr("optional"))
        form.addRow(tr("Milepost"), self.ed_mile)
        defaults = defaults or {}
        # Status and type start on the value ticked as Default in Lookup tables.
        self.cb_status = self._pick_list(statuses, defaults.get("AddressStatus", ""))
        form.addRow(tr("Status"), self.cb_status)
        self.cb_type = self._pick_list(types, defaults.get("AddressType", ""))
        form.addRow(tr("Type"), self.cb_type)
        self.cb_place = QComboBox()
        for code, label in (placements or [(p, p) for p in PLACEMENT_VALUES]):
            self.cb_place.addItem(label, code)
        index = self.cb_place.findData(placement)
        if index < 0:
            self.cb_place.addItem(placement, placement)
            index = self.cb_place.count() - 1
        self.cb_place.setCurrentIndex(index)
        form.addRow(tr("Placement"), self.cb_place)
        lay.addLayout(form)
        if plan.community:
            lay.addWidget(hint("Community fields: " + ", ".join(f"<b>{k}</b> {v}" for k, v in plan.community.items())))
        msgs = list(plan.messages) + list(plan.community_notes)
        if msgs:
            lay.addWidget(hint("<span style='color:#d35400'>" + "<br>".join(msgs) + "</span>"))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Create address")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def _pick_list(choices, default):
        box = QComboBox()
        box.addItem("", "")
        for code, label in choices or ():
            box.addItem(label, code)
        index = box.findData(default) if default else -1
        if default and index < 0:
            box.addItem(default, default)
            index = box.count() - 1
        box.setCurrentIndex(max(index, 0))
        box.setVisible(bool(choices) or bool(default))
        return box

    def _choice(self, text):
        digits = "".join(ch for ch in text if ch.isdigit())
        self.sp_number.setValue(int(digits or 0))
        self.ed_suffix.setText("".join(ch for ch in text if ch.isalpha()))

    def values(self):
        return dict(number=self.sp_number.value(), suffix=self.ed_suffix.text().strip().upper(),
                    unit=self.ed_unit.text().strip(), unit_type=self.cb_unit_type.currentData() or "",
                    placement=self.cb_place.currentData() or self.cb_place.currentText(),
                    address_status=self.cb_status.currentData() or "",
                    address_type=self.cb_type.currentData() or "",
                    landmark=self.ed_landmark.text().strip(),
                    milepost=self.ed_mile.text().strip(),
                    create_driveway=False)


class LandmarkDialog(NormalDialog):
    """Name a place that has no house number. The side and community are already chosen."""

    def __init__(self, parent, plan, nearby=(), link_index=0):
        super().__init__(parent)
        self.setWindowTitle(tr("Place landmark"))
        self.plan = plan
        lay = QVBoxLayout(self)
        side = "left" if plan.side == "L" else "right"
        lay.addWidget(hint(f"<b>{plan.full_name}</b>, {side} side. Saved in the landmark table, "
                           "not as an address point."))
        form = QFormLayout()
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText(tr("City Hall"))
        form.addRow(tr("Name"), self.ed_name)
        self.cb_type = QComboBox()
        self.cb_type.setEditable(True)
        for name in LANDMARK_TYPES:
            self.cb_type.addItem(name)
        form.addRow(tr("Type"), self.cb_type)
        self.cb_link = None
        if nearby:
            self.cb_link = QComboBox()
            self.cb_link.addItem(tr("Don't link"), "")
            for nguid, label, distance in nearby:
                self.cb_link.addItem(f"{label} ({distance})", nguid)
            self.cb_link.setCurrentIndex(link_index)
            form.addRow(tr("Link to address"), self.cb_link)
        lay.addLayout(form)
        if nearby:
            lay.addWidget(hint("Linking stores that address's Site_NGUID on the landmark. "
                               "Don't link leaves it blank."))
        if plan.community:
            lay.addWidget(hint("Community fields: " + ", ".join(
                f"<b>{k}</b> {v}" for k, v in plan.community.items())))
        self.lbl_need = hint("Type the landmark name and choose a type.")
        self.lbl_need.setVisible(False)
        lay.addWidget(self.lbl_need)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Place landmark")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _accept(self):
        if not self.ed_name.text().strip() or not self.cb_type.currentText().strip():
            self.lbl_need.setVisible(True)
            self.ed_name.setFocus()
            return
        self.accept()

    def values(self):
        nguid = ""
        if self.cb_link is not None:
            nguid = self.cb_link.currentData() or ""
        return self.ed_name.text().strip(), self.cb_type.currentText().strip(), nguid


class ReaddressDialog(NormalDialog):
    """Part of a road was renamed: keep numbers, re-address all, or only the ticked addresses."""
    KEEP, ALL, TICKED = 0, 1, 2

    def __init__(self, parent, rows, new_name):
        super().__init__(parent)
        self.setWindowTitle(tr("Renaming part of a road"))
        self.resize(560, 420)
        self.rows = rows
        self.choice = self.KEEP
        lay = QVBoxLayout(self)
        lay.addWidget(hint(f"<b>{len(rows)}</b> address point(s) on the renamed segments now belong to "
                           f"<b>{new_name}</b>. Their names were updated. Should their numbers be recalculated "
                           "for the new street?"))
        self.table = QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels([tr("Re-address"), tr("Current"), tr("New")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for r, (fid, old, plan) in enumerate(rows):
            chk = QTableWidgetItem()
            chk.setFlags(chk.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            chk.setCheckState(Qt.CheckState.Checked if plan.result.number is not None else Qt.CheckState.Unchecked)
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, QTableWidgetItem(f"{old} {new_name}"))
            new = plan.result.label or "(choose manually)"
            self.table.setItem(r, 2, QTableWidgetItem(f"{new} {plan.full_name}"
                                                      + (f"  – {plan.result.message}" if plan.result.message else "")))
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        for text, choice in (("Keep numbers", self.KEEP), ("Re-address all", self.ALL),
                             ("Re-address ticked", self.TICKED)):
            b = QPushButton(text)
            b.clicked.connect(lambda *_, c=choice: self._done(c))
            row.addWidget(b)
        lay.addLayout(row)

    def _done(self, choice):
        self.choice = choice
        self.accept()

    def selected(self):
        """[(fid, plan)] to re-address according to the choice."""
        if self.choice == self.KEEP:
            return []
        out = []
        for r, (fid, _old, plan) in enumerate(self.rows):
            if plan.result.number is None:
                continue
            if self.choice == self.ALL or self.table.item(r, 0).checkState() == Qt.CheckState.Checked:
                out.append((fid, plan))
        return out


class SqlDialog(NormalDialog):
    """Show database-integrity SQL; copy it or run it on the database."""

    def __init__(self, parent, sql, can_run):
        super().__init__(parent)
        self.setWindowTitle(tr("Database integrity (PostgreSQL)"))
        self.resize(720, 520)
        self.run = False
        lay = QVBoxLayout(self)
        lay.addWidget(hint("This SQL makes the database enforce the street-name links for every client: a unique "
                           "StreetID, foreign keys, a trigger that cascades renames and one that copies name parts "
                           "when a StreetID is set. Review it, then copy it to your DBA or run it here (needs "
                           "ALTER/CREATE rights). Save pending QGIS edits first."))
        self.text = QPlainTextEdit(sql)
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        b = QPushButton(tr("Copy"))
        b.clicked.connect(lambda *_: QGuiApplication.clipboard().setText(sql))
        row.addWidget(b)
        b = QPushButton(tr("Run on the database"))
        b.setEnabled(can_run)
        b.clicked.connect(lambda *_: self._run())
        row.addWidget(b)
        row.addStretch(1)
        c = QPushButton(tr("Close"))
        c.clicked.connect(self.reject)
        row.addWidget(c)
        lay.addLayout(row)

    def _run(self):
        self.run = True
        self.accept()
