"""PyQt6 Main Window for NexGen CAD Automation Mapper (v1.4).

New in v1.4:
- Highlight Room Boundaries using Rectangles (`Room Rect`) OR Lines/Polygon (`Room Poly`) and name them
  (with suggestions populated from the loaded Survey Sheet + standard room names, auto-category, double-click rename).
- Preserves manually highlighted rooms across re-detection; auto-placement respects highlighted polygons &
  places Keypads / Screens / Push Buttons on the RIGHT side of each room's door (90% architectural standard).
- Direct numeric Text Boxes (`QLineEdit`) for Floor Item Size (Toolbar + Right Panel) and Selected Item Scale.
- Live Routing Follow on Drag checkbox (`Follow Routing`): dragging any routed device or HA Panel stretches
  linked KNX Bus Loop, Parallel Aux Loop, Direct Screen Home-Runs, snapped manual cables, and callout leaders live.
"""
from __future__ import annotations
import os
import json
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QAction, QColor, QDoubleValidator, QKeyEvent, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from models import (
    FloorSheet,
    ProjectMetadata,
    QuoteItem,
    SurveySheetData,
    new_id,
)
from quote_parser import parse_quotation_pdf, parse_quotation_units
from survey_parser import parse_survey_sheet
from survey_placer import apply_survey_floor_deterministic, match_survey_floor_to_sheet
from cad_loader import find_oda_converter, load_floor_plan
from detectors import detect_doors, detect_rooms
from wall_detector import detect_drawing_scale, detect_walls_and_outer_envelope, snap_rooms_to_walls
from symbols import STANDARD_CALLOUT_PRESETS, SYMBOL_CATALOG
from keybindings import (
    ACTION_SPECS,
    ACTION_SPEC_BY_ID,
    DEFAULT_KEYMAP,
    find_conflicts,
    load_keymap,
    match_action,
    normalize_key_sequence,
    save_keymap,
)
from stats_placer import (
    _create_auto_ha_panel,
    auto_place_from_quotation,
    auto_place_pre_quotation,
    load_statistics_rules,
)
from auto_router import auto_place_callouts, auto_route_floor_cables, recompute_all_auto_cables
from canvas_widget import FloorCanvasView
from pdf_exporter import compute_auto_notes, export_floors_to_pdf
from theme import build_stylesheet, get_theme


DARK_STYLESHEET = build_stylesheet(get_theme("dark"))
LIGHT_STYLESHEET = build_stylesheet(get_theme("light"))

# Keep legacy constants replaced by ArcRobotics Theme.py (Atomica Dark / PMI Light)
_UNUSED_DARK_BLOCK = """
QMainWindow, QDialog, QWidget {
    background-color: #0B1120;
    color: #E2E8F0;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 12px;
}
QToolBar {
    background-color: #0F172A;
    border-bottom: 1px solid #1E293B;
    spacing: 4px;
    padding: 4px 6px;
}
QToolBar QToolButton, QPushButton {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 7px;
    font-weight: 600;
}
QToolBar QToolButton:hover, QPushButton:hover {
    background-color: #334155;
    border-color: #FACC15;
}
QPushButton:checked {
    background-color: #1D4ED8;
    border-color: #60A5FA;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn {
    background-color: #FACC15;
    color: #0B1120;
    border: 1px solid #EAB308;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background-color: #FDE047;
}
QPushButton#AccentBtn {
    background-color: #065F46;
    color: #ECFDF5;
    border: 1px solid #10B981;
    font-weight: 700;
}
QPushButton#AccentBtn:hover {
    background-color: #047857;
}
QPushButton#DangerBtn {
    background-color: #7F1D1D;
    color: #FEE2E2;
    border: 1px solid #EF4444;
    font-weight: 700;
}
QPushButton#DangerBtn:hover {
    background-color: #991B1B;
}
QGroupBox {
    border: 1px solid #1E293B;
    border-radius: 5px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: 700;
    color: #FACC15;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QTabWidget::pane {
    border: 1px solid #1E293B;
    background-color: #0F172A;
}
QTabBar::tab {
    background-color: #0F172A;
    color: #94A3B8;
    padding: 7px 12px;
    border: 1px solid #1E293B;
    border-bottom: none;
    margin-right: 2px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1E293B;
    color: #FACC15;
    border-top: 2px solid #FACC15;
}
QTableWidget, QListWidget, QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox, QSpinBox {
    background-color: #0F172A;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 4px;
    gridline-color: #1E293B;
    selection-background-color: #1D4ED8;
}
QHeaderView::section {
    background-color: #1E293B;
    color: #FACC15;
    padding: 4px;
    border: 1px solid #334155;
    font-weight: 700;
}
QStatusBar {
    background-color: #0F172A;
    color: #94A3B8;
    border-top: 1px solid #1E293B;
}
"""

_UNUSED_LIGHT_BLOCK = """
QMainWindow, QDialog, QWidget {
    background-color: #F8FAFC;
    color: #0F172A;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 12px;
}
QToolBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #CBD5E1;
    spacing: 4px;
    padding: 4px 6px;
}
QToolBar QToolButton, QPushButton {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    padding: 4px 7px;
    font-weight: 600;
}
QToolBar QToolButton:hover, QPushButton:hover {
    background-color: #F1F5F9;
    border-color: #0F172A;
}
QPushButton:checked {
    background-color: #DBEAFE;
    border-color: #2563EB;
    color: #1E3A8A;
}
QPushButton#PrimaryBtn {
    background-color: #0F172A;
    color: #FACC15;
    border: 1px solid #0F172A;
    font-weight: 700;
}
QPushButton#AccentBtn {
    background-color: #D1FAE5;
    color: #065F46;
    border: 1px solid #10B981;
    font-weight: 700;
}
QPushButton#DangerBtn {
    background-color: #FEE2E2;
    color: #991B1B;
    border: 1px solid #EF4444;
    font-weight: 700;
}
QGroupBox {
    border: 1px solid #CBD5E1;
    border-radius: 5px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: 700;
    color: #0F172A;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QTabWidget::pane {
    border: 1px solid #CBD5E1;
    background-color: #FFFFFF;
}
QTabBar::tab {
    background-color: #E2E8F0;
    color: #334155;
    padding: 7px 12px;
    border: 1px solid #CBD5E1;
    border-bottom: none;
    margin-right: 2px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #0F172A;
    border-top: 2px solid #F59E0B;
}
QTableWidget, QListWidget, QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox, QSpinBox {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    gridline-color: #E2E8F0;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
}
QHeaderView::section {
    background-color: #F1F5F9;
    color: #0F172A;
    padding: 4px;
    border: 1px solid #CBD5E1;
    font-weight: 700;
}
QStatusBar {
    background-color: #FFFFFF;
    color: #475569;
    border-top: 1px solid #CBD5E1;
}
"""


class AutoPlacementDialog(QDialog):
    """Unified Auto-Placement dialog supporting Deterministic (Survey Sheet) & Predictive (Statistics)."""

    def __init__(
        self,
        has_survey: bool,
        has_quotation: bool,
        stats_path: str,
        survey_floor_labels: Optional[List[str]] = None,
        default_survey_idx: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Auto-Component Placement (Deterministic / Predictive)")
        self.setMinimumWidth(530)

        lay = QVBoxLayout(self)

        mode_grp = QGroupBox("Placement Engine Mode")
        ml = QVBoxLayout(mode_grp)
        self.rb_survey = QRadioButton("Deterministic Mode (Survey Sheet) — Exact per-room devices, zero guesswork")
        self.rb_post = QRadioButton("Predictive Mode — Post-Quotation (Distribute Quotation BOM using Statistics)")
        self.rb_pre = QRadioButton("Predictive Mode — Pre-Quotation (Predict by % Threshold after DWG Detection)")

        if not has_survey:
            self.rb_survey.setEnabled(False)
            self.rb_survey.setText("Deterministic Mode (Load a Survey Sheet PDF/Excel first to enable)")
        if not has_quotation:
            self.rb_post.setEnabled(False)
            self.rb_post.setText("Predictive Mode — Post-Quotation (Load a Quotation PDF first to enable)")

        if has_survey:
            self.rb_survey.setChecked(True)
        elif has_quotation:
            self.rb_post.setChecked(True)
        else:
            self.rb_pre.setChecked(True)

        ml.addWidget(self.rb_survey)
        ml.addWidget(self.rb_post)
        ml.addWidget(self.rb_pre)
        lay.addWidget(mode_grp)

        cfg_grp = QGroupBox("Parameters")
        form = QFormLayout(cfg_grp)

        self.cmb_scope = QComboBox()
        self.cmb_scope.addItems(["Active Floor Only", "All Floors"])
        form.addRow("Target Scope:", self.cmb_scope)

        self.cmb_survey_floor = QComboBox()
        self.cmb_survey_floor.addItem("Auto-Match Survey Floor by Tab Name")
        for lbl in (survey_floor_labels or []):
            self.cmb_survey_floor.addItem(lbl)
        if 0 <= default_survey_idx < len(survey_floor_labels or []):
            self.cmb_survey_floor.setCurrentIndex(default_survey_idx + 1)
        form.addRow("Survey Floor Map:", self.cmb_survey_floor)

        self.spn_thresh = QSpinBox()
        self.spn_thresh.setRange(10, 100)
        self.spn_thresh.setSuffix(" %")
        self.spn_thresh.setValue(75)
        form.addRow("Min Probability (Pre-Quote):", self.spn_thresh)

        self.cmb_metric = QComboBox()
        self.cmb_metric.addItems(["Upper Bound % (e.g. 70-80 -> 80%)", "Midpoint % (e.g. 70-80 -> 75%)"])
        form.addRow("Range Scoring (Predictive):", self.cmb_metric)

        hl_xls = QHBoxLayout()
        self.txt_stats_xls = QLineEdit(stats_path)
        self.txt_stats_xls.setPlaceholderText("Bundled Smart home statistics.xlsx")
        btn_xls = QPushButton("Browse")
        btn_xls.clicked.connect(self._pick_xlsx)
        hl_xls.addWidget(self.txt_stats_xls, stretch=1)
        hl_xls.addWidget(btn_xls)
        form.addRow("Statistics Excel:", hl_xls)

        lay.addWidget(cfg_grp)

        opt_grp = QGroupBox("Options")
        ol = QVBoxLayout(opt_grp)
        self.chk_clear_auto = QCheckBox("Replace previously auto-placed components on target floor(s)")
        self.chk_clear_auto.setChecked(True)
        self.chk_stage_unmatched = QCheckBox("Stage unmatched survey rooms at bottom-left edge (never drop devices)")
        self.chk_stage_unmatched.setChecked(True)
        self.chk_ha = QCheckBox("Ensure Main HA Panel exists on floor (for auto-wiring)")
        self.chk_ha.setChecked(True)
        self.chk_also_route = QCheckBox("Also run Auto-Route Cables (KNX + Aux Loop + Direct Screens) & Auto Callouts")
        self.chk_also_route.setChecked(True)
        ol.addWidget(self.chk_clear_auto)
        ol.addWidget(self.chk_stage_unmatched)
        ol.addWidget(self.chk_ha)
        ol.addWidget(self.chk_also_route)
        lay.addWidget(opt_grp)

        def _sync_fields() -> None:
            is_surv = self.rb_survey.isChecked()
            is_pre = self.rb_pre.isChecked()
            self.cmb_survey_floor.setEnabled(is_surv and self.cmb_scope.currentIndex() == 0)
            self.chk_stage_unmatched.setEnabled(is_surv)
            self.spn_thresh.setEnabled(is_pre)
            self.cmb_metric.setEnabled(not is_surv)
            self.txt_stats_xls.setEnabled(not is_surv)

        for rb in (self.rb_survey, self.rb_post, self.rb_pre):
            rb.toggled.connect(lambda _c: _sync_fields())
        self.cmb_scope.currentIndexChanged.connect(lambda _i: _sync_fields())
        _sync_fields()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _pick_xlsx(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Smart Home Statistics Excel", "", "Excel Files (*.xlsx)")
        if p:
            self.txt_stats_xls.setText(p)


class KeyMappingDialog(QDialog):
    """Interactive keyboard shortcuts editor with live conflict detection and JSON persistence."""

    def __init__(self, current_keymap: Dict[str, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts / Key Mapping")
        self.resize(740, 560)
        self._draft: Dict[str, str] = {
            spec.action_id: normalize_key_sequence(current_keymap.get(spec.action_id, spec.default_key))
            for spec in ACTION_SPECS
        }
        self._edits: Dict[str, QKeySequenceEdit] = {}
        self._status_items: Dict[str, QTableWidgetItem] = {}

        lay = QVBoxLayout(self)
        intro = QLabel(
            "Click a Shortcut cell and press your preferred key combination. "
            "Conflicts are highlighted in red and must be resolved before saving."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.tbl = QTableWidget(len(ACTION_SPECS), 4)
        self.tbl.setHorizontalHeaderLabels(["Category", "Action", "Shortcut", "Status"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.setColumnWidth(2, 210)

        for row, spec in enumerate(ACTION_SPECS):
            cat_it = QTableWidgetItem(spec.category)
            cat_it.setFlags(cat_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            act_it = QTableWidgetItem(spec.label)
            act_it.setToolTip(spec.description)
            act_it.setFlags(act_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            st_it = QTableWidgetItem("OK")
            st_it.setFlags(st_it.flags() & ~Qt.ItemFlag.ItemIsEditable)

            self.tbl.setItem(row, 0, cat_it)
            self.tbl.setItem(row, 1, act_it)
            self.tbl.setItem(row, 3, st_it)
            self._status_items[spec.action_id] = st_it

            cell = QWidget()
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(2, 2, 2, 2)
            cl.setSpacing(4)
            ed = QKeySequenceEdit()
            ed.setMaximumSequenceLength(1)
            seq_val = self._draft[spec.action_id]
            if seq_val:
                ed.setKeySequence(QKeySequence(seq_val))
            ed.keySequenceChanged.connect(lambda qks, aid=spec.action_id: self._on_seq_changed(aid, qks))
            btn_clr = QPushButton("Clear")
            btn_clr.setFixedWidth(48)
            btn_clr.clicked.connect(lambda _c=False, e=ed, aid=spec.action_id: self._clear_binding(aid, e))
            cl.addWidget(ed, 1)
            cl.addWidget(btn_clr)
            self.tbl.setCellWidget(row, 2, cell)
            self._edits[spec.action_id] = ed
            self.tbl.setRowHeight(row, 34)

        lay.addWidget(self.tbl, 1)

        self.lbl_conflict = QLabel("")
        self.lbl_conflict.setStyleSheet("color: #EF4444; font-weight: 700;")
        self.lbl_conflict.setWordWrap(True)
        lay.addWidget(self.lbl_conflict)

        btn_row = QHBoxLayout()
        btn_reset = QPushButton("Reset to Defaults")
        btn_reset.clicked.connect(self._reset_defaults)
        btn_row.addWidget(btn_reset)
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("Save Shortcuts")
        self.btn_save.setObjectName("PrimaryBtn")
        self.btn_save.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        lay.addLayout(btn_row)

        self._validate_conflicts()

    def _on_seq_changed(self, action_id: str, qks: QKeySequence) -> None:
        raw = qks.toString(QKeySequence.SequenceFormat.PortableText)
        self._draft[action_id] = normalize_key_sequence(raw)
        self._validate_conflicts()

    def _clear_binding(self, action_id: str, edit: QKeySequenceEdit) -> None:
        edit.clear()
        self._draft[action_id] = ""
        self._validate_conflicts()

    def _reset_defaults(self) -> None:
        for spec in ACTION_SPECS:
            dkey = DEFAULT_KEYMAP[spec.action_id]
            self._draft[spec.action_id] = dkey
            ed = self._edits[spec.action_id]
            ed.blockSignals(True)
            ed.setKeySequence(QKeySequence(dkey) if dkey else QKeySequence())
            ed.blockSignals(False)
        self._validate_conflicts()

    def _validate_conflicts(self) -> None:
        conflicts = find_conflicts(self._draft)
        conflict_map: Dict[str, List[str]] = {}
        for seq, ids in conflicts.items():
            for aid in ids:
                others = [ACTION_SPEC_BY_ID[o].label for o in ids if o != aid]
                conflict_map[aid] = others

        for spec in ACTION_SPECS:
            st = self._status_items[spec.action_id]
            if spec.action_id in conflict_map:
                st.setText(f"Conflict: {', '.join(conflict_map[spec.action_id])}")
                st.setForeground(QColor("#EF4444"))
            elif not self._draft[spec.action_id]:
                st.setText("Unbound")
                st.setForeground(QColor("#94A3B8"))
            else:
                st.setText("OK")
                st.setForeground(QColor("#10B981"))

        if conflicts:
            summary = "; ".join(
                f"'{seq}' -> {', '.join(ACTION_SPEC_BY_ID[i].label for i in ids)}"
                for seq, ids in conflicts.items()
            )
            self.lbl_conflict.setText(f"Resolve duplicate shortcut(s) before saving: {summary}")
            self.btn_save.setEnabled(False)
        else:
            self.lbl_conflict.setText("")
            self.btn_save.setEnabled(True)

    def result_keymap(self) -> Dict[str, str]:
        return dict(self._draft)


class CollapsibleSection(QWidget):
    """Expand/collapse container with an arrow header button and bordered body frame."""

    def __init__(self, title: str, expanded: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.toggle_btn = QToolButton(self)
        self.toggle_btn.setObjectName("CollapsibleHeader")
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setChecked(expanded)
        self.toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle_btn.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.toggle_btn.setText(title.replace("&", "&&"))
        self.toggle_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toggle_btn.toggled.connect(self.set_expanded)
        root.addWidget(self.toggle_btn)

        self.body = QFrame(self)
        self.body.setObjectName("CollapsibleBody")
        self.content_layout = QVBoxLayout(self.body)
        self.content_layout.setContentsMargins(8, 6, 8, 8)
        self.content_layout.setSpacing(5)
        self.body.setVisible(expanded)
        root.addWidget(self.body)

    def set_expanded(self, expanded: bool) -> None:
        expanded = bool(expanded)
        if self.toggle_btn.isChecked() != expanded:
            self.toggle_btn.blockSignals(True)
            self.toggle_btn.setChecked(expanded)
            self.toggle_btn.blockSignals(False)
        self.toggle_btn.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.body.setVisible(expanded)
        self.updateGeometry()

    def is_expanded(self) -> bool:
        return bool(self.toggle_btn.isChecked())


class ArcCadMapperWindow(QMainWindow):
    def __init__(self, theme: str = "dark"):
        super().__init__()
        self.setWindowTitle("Arc CAD Automation Mapper v2.5.0")
        self.resize(1620, 940)

        self.theme_mode = "dark" if theme.lower() != "light" else "light"
        base_dir = os.path.dirname(os.path.abspath(__file__))
        default_stats = os.path.join(base_dir, "assets", "Smart home statistics.xlsx")
        self.meta = ProjectMetadata(
            date_str=datetime.now().strftime("%d-%m-%Y"),
            oda_converter_path=find_oda_converter() or "",
            assets_dir=os.path.join(base_dir, "assets", "symbols"),
            stats_excel_path=default_stats if os.path.isfile(default_stats) else "",
            prefer_asset_icons=True,
        )
        for cand in ("nexGenlogo.jpeg", "logo.jpeg", "logo.png"):
            for base in (os.getcwd(), base_dir, os.path.dirname(base_dir)):
                p = os.path.join(base, cand)
                if os.path.isfile(p):
                    self.meta.logo_path = p
                    break
            if self.meta.logo_path:
                break

        self.quote_items: List[QuoteItem] = []
        self.survey_data: Optional[SurveySheetData] = None
        self.floor_views: Dict[str, FloorCanvasView] = {}
        self.floor_order: List[str] = []
        self._suppress_notes_sync = False
        self._suppress_size_sync = False
        self._pending_ha_callback = None
        self.keymap: Dict[str, str] = load_keymap()
        self._menu_actions: Dict[str, Tuple[QAction, str]] = {}
        self._toolbar_action_btns: Dict[str, Tuple[QPushButton, str]] = {}

        self._build_menubar()
        self._build_toolbar()
        self._build_main_layout()
        self._build_statusbar()
        self._refresh_shortcut_labels()
        self.apply_theme(self.theme_mode)

        self.add_floor_tab("Ground Floor")

    # ------------------------------------------------------------------ UI Setup
    def _build_menubar(self) -> None:
        """Build native top menu bar displaying right-aligned dynamic shortcut hints.

        Note: We intentionally display shortcut hints using `label\\tkey` instead of
        `QAction.setShortcut()` so single-key bindings (like R, B, L, E) never intercept
        typing inside `QLineEdit` / `QSpinBox` / editable dialogs.
        """
        mb = self.menuBar()
        mb.clear()
        self._menu_actions.clear()

        def add_act(menu, label: str, slot, action_id: str = "", checkable: bool = False) -> QAction:
            act = QAction(label, self)
            act.setCheckable(checkable)
            if checkable:
                act.triggered.connect(slot)
            else:
                act.triggered.connect(lambda _c=False, fn=slot: fn())
            menu.addAction(act)
            if action_id:
                self._menu_actions[action_id] = (act, label)
            return act

        # File
        m_file = mb.addMenu("&File")
        add_act(m_file, "Load Survey Sheet...", self.on_load_survey)
        add_act(m_file, "Load Quotation PDF...", self.on_load_quotation)
        add_act(m_file, "Load Floor Plan (PDF/DXF/DWG)...", self.on_load_floor_plan)
        m_file.addSeparator()
        add_act(m_file, "Open Project...", self.on_open_project, action_id="open_project")
        add_act(m_file, "Save Project...", self.on_save_project, action_id="save_project")
        m_file.addSeparator()
        add_act(m_file, "Export Active Floor PDF...", self.on_export_active_pdf, action_id="export_pdf")
        add_act(m_file, "Export All Floors PDF...", self.on_export_all_pdf)
        add_act(m_file, "Export All 3D Components (.glb)...", self.on_export_all_glb)
        m_file.addSeparator()
        add_act(m_file, "Exit", self.close)

        # Edit
        m_edit = mb.addMenu("&Edit")
        add_act(m_edit, "Select Mode", self.on_select_mode, action_id="select_mode")
        add_act(m_edit, "Rotate Selected (45 deg)", lambda: self.on_rotate_selected(45.0), action_id="rotate_selected")
        add_act(m_edit, "Rotate Selected Fine (15 deg)", lambda: self.on_rotate_selected(15.0), action_id="rotate_selected_fine")
        add_act(m_edit, "Enlarge Selected / All Symbols", lambda: self.nudge_symbol_size(1.15), action_id="scale_up")
        add_act(m_edit, "Shrink Selected / All Symbols", lambda: self.nudge_symbol_size(1.0 / 1.15), action_id="scale_down")
        add_act(m_edit, "Delete Selected", self.on_delete_selected, action_id="delete_selected")
        m_edit.addSeparator()
        add_act(m_edit, "Keyboard Shortcuts / Key Mapping...", self.on_open_key_mapping_dialog)

        # Floor
        m_floor = mb.addMenu("&Floor")
        add_act(m_floor, "Add Floor...", self.on_add_floor_dialog)
        add_act(m_floor, "Rename Active Floor...", self.on_rename_floor)
        add_act(m_floor, "Delete Active Floor", self.on_delete_floor)
        m_floor.addSeparator()
        add_act(m_floor, "Run Detection", self.on_run_detectors, action_id="run_detect")
        add_act(m_floor, "Draw Room Rectangle", self.on_draw_room_rect_mode, action_id="draw_room_rect")
        add_act(m_floor, "Draw Room Polyline", self.on_draw_room_poly_mode, action_id="draw_room_poly")
        add_act(m_floor, "Draw Exclusion Area", self.on_draw_exclusion_mode, action_id="draw_exclusion")

        # Automation
        m_auto = mb.addMenu("&Automation")
        add_act(m_auto, "Auto-Place Devices", self.on_auto_place, action_id="auto_place")
        add_act(m_auto, "Auto-Route Cables", self.on_auto_route_cables, action_id="auto_route")
        add_act(m_auto, "Auto Callouts", self.on_auto_place_callouts)
        self.act_follow_routing = add_act(m_auto, "Follow Routing on Drag", self.on_follow_routing_toggled, checkable=True)
        m_auto.aboutToShow.connect(lambda: self.act_follow_routing.setChecked(self.chk_tb_follow_route.isChecked()))

        # View
        m_view = mb.addMenu("&View")
        add_act(m_view, "Fit Plan to View", self.on_fit_view, action_id="fit_view")
        m_view.addSeparator()
        self.act_show_rooms = add_act(m_view, "Show Rooms", lambda c: self.chk_show_rooms.setChecked(c), checkable=True)
        self.act_show_doors = add_act(m_view, "Show Doors", lambda c: self.chk_show_doors.setChecked(c), checkable=True)
        self.act_show_walls = add_act(m_view, "Show Walls", lambda c: self.chk_show_walls.setChecked(c), checkable=True)
        self.act_show_outer = add_act(m_view, "Show Outer Wall", lambda c: self.chk_show_outer.setChecked(c), checkable=True)
        self.act_hide_dims = add_act(m_view, "Hide Dimensions", lambda c: self.chk_hide_dims.setChecked(c), action_id="toggle_hide_dims", checkable=True)
        m_view.addSeparator()
        add_act(m_view, "Open 3D White-Wall Preview", self.on_open_3d_preview, action_id="open_3d_view")
        add_act(m_view, "Open 3D Component Gallery", self.on_open_3d_gallery, action_id="open_3d_gallery")
        m_view.addSeparator()
        add_act(m_view, "Toggle Dark / Light Theme", self.on_toggle_theme)

        def _sync_view_checks() -> None:
            self.act_show_rooms.setChecked(self.chk_show_rooms.isChecked())
            self.act_show_doors.setChecked(self.chk_show_doors.isChecked())
            self.act_show_walls.setChecked(self.chk_show_walls.isChecked())
            self.act_show_outer.setChecked(self.chk_show_outer.isChecked())
            self.act_hide_dims.setChecked(self.chk_hide_dims.isChecked())

        m_view.aboutToShow.connect(_sync_view_checks)

        # Help
        m_help = mb.addMenu("&Help")
        add_act(m_help, "Keyboard Shortcuts / Key Mapping...", self.on_open_key_mapping_dialog)
        add_act(m_help, "About Arc CAD Automation Mapper", self.on_about_dialog)

    def _refresh_shortcut_labels(self) -> None:
        """Sync right-aligned menu shortcut hints and toolbar button tooltips with `self.keymap`."""
        for action_id, (act, base_label) in self._menu_actions.items():
            seq = normalize_key_sequence(self.keymap.get(action_id, ""))
            act.setText(f"{base_label}\t{seq}" if seq else base_label)
        for action_id, (btn, base_tip) in self._toolbar_action_btns.items():
            seq = normalize_key_sequence(self.keymap.get(action_id, ""))
            btn.setToolTip(f"{base_tip} ({seq})" if seq else base_tip)

    def _build_toolbar(self) -> None:
        def make_btn(tb: QToolBar, text: str, slot, obj_name: str = "", checkable: bool = False, checked: bool = False, tip: str = "", action_id: str = "") -> QPushButton:
            b = QPushButton(text)
            if obj_name:
                b.setObjectName(obj_name)
            if tip:
                b.setToolTip(tip)
            if checkable:
                b.setCheckable(True)
                b.setChecked(checked)
                b.toggled.connect(slot)
            else:
                b.clicked.connect(slot)
            tb.addWidget(b)
            if action_id:
                self._toolbar_action_btns[action_id] = (b, tip or text)
            return b

        # Row 1: Project Files, Floors & CAD Drawing Tools
        tb_top = QToolBar("Project & CAD Tools", self)
        tb_top.setMovable(False)
        tb_top.setIconSize(QSize(16, 16))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb_top)

        make_btn(tb_top, "Load Survey", self.on_load_survey, obj_name="PrimaryBtn")
        make_btn(tb_top, "Load Quote", self.on_load_quotation)
        make_btn(tb_top, "Load Plan", self.on_load_floor_plan)
        tb_top.addSeparator()
        make_btn(tb_top, "+ Floor", self.on_add_floor_dialog)
        make_btn(tb_top, "Rename", self.on_rename_floor)
        make_btn(tb_top, "Del Floor", self.on_delete_floor)
        tb_top.addSeparator()
        make_btn(tb_top, "Detect", self.on_run_detectors, tip="Run Room / Door / Wall Detection", action_id="run_detect")
        make_btn(tb_top, "Room Rect", self.on_draw_room_rect_mode, obj_name="AccentBtn", tip="Draw Room Rectangle", action_id="draw_room_rect")
        make_btn(tb_top, "Room Poly", self.on_draw_room_poly_mode, obj_name="AccentBtn", tip="Draw Room Polyline", action_id="draw_room_poly")
        make_btn(tb_top, "Exclude", self.on_draw_exclusion_mode, obj_name="DangerBtn", tip="Draw Exclusion Area", action_id="draw_exclusion")
        self.btn_tb_rooms = make_btn(tb_top, "Rooms", self.on_tb_rooms_toggled, checkable=True, checked=True)
        self.btn_tb_doors = make_btn(tb_top, "Doors", self.on_tb_doors_toggled, checkable=True, checked=True)
        self.btn_tb_walls = make_btn(tb_top, "Walls", self.on_tb_walls_toggled, checkable=True, checked=True)
        self.btn_tb_outer = make_btn(tb_top, "Outer Wall", self.on_tb_outer_toggled, checkable=True, checked=True)
        self.btn_tb_hide_dims = make_btn(tb_top, "Hide Dims", self.on_tb_hide_dims_toggled, checkable=True, checked=False, tip="Toggle CAD Dimension Visibility", action_id="toggle_hide_dims")

        # Explicit row break so zero buttons ever collapse into '...' overflow menu
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)

        # Row 2: Automation, Sizing, Export & 3D
        tb_bot = QToolBar("Automation, Export & 3D", self)
        tb_bot.setMovable(False)
        tb_bot.setIconSize(QSize(16, 16))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb_bot)

        make_btn(tb_bot, "Auto-Place", self.on_auto_place, obj_name="PrimaryBtn", tip="Auto-Place Devices", action_id="auto_place")
        make_btn(tb_bot, "Auto-Route", self.on_auto_route_cables, tip="Auto-Route Cables", action_id="auto_route")
        make_btn(tb_bot, "Auto Callouts", self.on_auto_place_callouts)
        self.chk_tb_follow_route = QCheckBox("Follow Routing")
        self.chk_tb_follow_route.setChecked(True)
        self.chk_tb_follow_route.setToolTip("When checked, dragging a routed device dynamically updates its connected cables")
        self.chk_tb_follow_route.toggled.connect(self.on_follow_routing_toggled)
        tb_bot.addWidget(self.chk_tb_follow_route)
        tb_bot.addSeparator()

        tb_bot.addWidget(QLabel(" Size: "))
        make_btn(tb_bot, "-", lambda: self.nudge_symbol_size(0.80), tip="Shrink Selected or All Symbols", action_id="scale_down")
        self.txt_tb_sym_size = QLineEdit("18.0")
        self.txt_tb_sym_size.setFixedWidth(56)
        self.txt_tb_sym_size.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_tb_sym_size.setValidator(QDoubleValidator(0.5, 50000.0, 2, self))
        self.txt_tb_sym_size.setToolTip("Type exact item size in CAD units and press Enter")
        self.txt_tb_sym_size.editingFinished.connect(lambda: self._apply_floor_size_text(self.txt_tb_sym_size.text()))
        tb_bot.addWidget(self.txt_tb_sym_size)
        make_btn(tb_bot, "+", lambda: self.nudge_symbol_size(1.25), tip="Enlarge Selected or All Symbols", action_id="scale_up")

        make_btn(tb_bot, "Select", self.on_select_mode, tip="Select Mode", action_id="select_mode")
        make_btn(tb_bot, "Fit", self.on_fit_view, tip="Fit Floor Plan to View", action_id="fit_view")
        tb_bot.addSeparator()
        make_btn(tb_bot, "Save", self.on_save_project, tip="Save Project", action_id="save_project")
        make_btn(tb_bot, "Open", self.on_open_project, tip="Open Project", action_id="open_project")
        self.cmb_page_size = QComboBox()
        self.cmb_page_size.addItems(["A3", "A4"])
        self.cmb_page_size.setFixedWidth(48)
        tb_bot.addWidget(self.cmb_page_size)
        make_btn(tb_bot, "Export PDF", self.on_export_active_pdf, obj_name="PrimaryBtn", tip="Export Active Floor PDF", action_id="export_pdf")
        make_btn(tb_bot, "All PDF", self.on_export_all_pdf)
        make_btn(tb_bot, "3D View", self.on_open_3d_preview, obj_name="AccentBtn", tip="Open Interactive 3D White-Wall Preview", action_id="open_3d_view")
        make_btn(tb_bot, "3D Gallery", self.on_open_3d_gallery, tip="Open 3D Component Gallery", action_id="open_3d_gallery")
        self.btn_theme = make_btn(tb_bot, "Light", self.on_toggle_theme)

    def _build_main_layout(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.setCentralWidget(splitter)

        # ---- LEFT PANEL ----
        self.left_tabs = QTabWidget()
        self.left_tabs.setMinimumWidth(385)
        self.left_tabs.setMaximumWidth(520)
        splitter.addWidget(self.left_tabs)

        # Tab 1: BOM & Manual/Auto Placement
        bom_page = QWidget()
        bom_lay = QVBoxLayout(bom_page)
        bom_lay.setContentsMargins(6, 6, 6, 6)

        bom_hdr = QHBoxLayout()
        bom_hdr.addWidget(QLabel("Quotation BOM (Click Row to Place)"))
        btn_add_bom = QPushButton("+ Item")
        btn_add_bom.clicked.connect(self.on_add_manual_bom_item)
        btn_clr_auto = QPushButton("Clear Auto")
        btn_clr_auto.clicked.connect(self.on_clear_auto_devices)
        bom_hdr.addWidget(btn_add_bom)
        bom_hdr.addWidget(btn_clr_auto)
        bom_lay.addLayout(bom_hdr)

        self.tbl_bom = QTableWidget(0, 6)
        self.tbl_bom.setHorizontalHeaderLabels(["Use", "Device", "Model", "Quoted", "Floor", "Left"])
        self.tbl_bom.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_bom.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_bom.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_bom.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_bom.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_bom.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_bom.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_bom.cellClicked.connect(self.on_bom_row_clicked)
        self.tbl_bom.itemChanged.connect(self.on_bom_item_changed)
        bom_lay.addWidget(self.tbl_bom, stretch=3)

        util_grp = QGroupBox("Standard, Survey && Statistics Icons")
        util_lay = QVBoxLayout(util_grp)
        util_grid_rows = [
            [("HA Panel", "ha_panel"), ("Access Point", "access_point"), ("4\" Screen", "screen_4in"), ("8\" Screen", "screen_8in")],
            [("Keypad 4G", "switch_display_4g"), ("Push Btn 4G", "pushbutton_4g"), ("Dry Contact", "dry_contact"), ("Shutter", "shutter_motor")],
            [("Water (WS)", "flood_detector"), ("Gas Sensor", "gas_sensor"), ("Gas Valve", "gas_valve"), ("Smoke", "smoke_sensor")],
            [("PIR Motion", "pir_sensor"), ("Door Sensor", "door_sensor"), ("Siren", "siren"), ("Piano Stairs", "piano_stairs")],
            [("AC IR", "ir_ac_tx"), ("Heating", "heating_ctrl"), ("Speaker AV", "speaker"), ("Door Lock", "door_lock")],
        ]
        for row_defs in util_grid_rows:
            hl = QHBoxLayout()
            hl.setSpacing(3)
            for lbl, skey in row_defs:
                btn = QPushButton(lbl)
                btn.setStyleSheet("padding: 3px 4px; font-size: 11px;")
                btn.clicked.connect(lambda _checked=False, k=skey: self.activate_utility_symbol(k))
                hl.addWidget(btn)
            util_lay.addLayout(hl)
        bom_lay.addWidget(util_grp)

        cab_grp = QGroupBox("Cable Routing && Automatic Callouts")
        cab_lay = QVBoxLayout(cab_grp)

        self.chk_follow_route = QCheckBox("Follow Routing When Dragging Routed Devices")
        self.chk_follow_route.setChecked(True)
        self.chk_follow_route.toggled.connect(self.on_follow_routing_toggled)
        cab_lay.addWidget(self.chk_follow_route)

        self.chk_auto_reorder = QCheckBox("Auto-Reorder Loop to Eliminate Crossings on Drag")
        self.chk_auto_reorder.setChecked(True)
        self.chk_auto_reorder.setToolTip("Automatically swaps visit order (e.g., AC before/after Shutter) to uncross and shorten wires when dragging")
        self.chk_auto_reorder.toggled.connect(self.on_auto_reorder_toggled)
        cab_lay.addWidget(self.chk_auto_reorder)

        hl_cab1 = QHBoxLayout()
        for ckey, title in (("knx", "KNX Bus"), ("knx_aux", "Aux Loop"), ("knx_direct", "KNX Direct")):
            b = QPushButton(title)
            b.clicked.connect(lambda _checked=False, k=ckey: self.on_draw_cable(k))
            hl_cab1.addWidget(b)
        cab_lay.addLayout(hl_cab1)

        hl_cab2 = QHBoxLayout()
        for ckey, title in (("cat6", "Cat 6"), ("speaker", "Speaker"), ("power", "Power 220V")):
            b = QPushButton(title)
            b.clicked.connect(lambda _checked=False, k=ckey: self.on_draw_cable(k))
            hl_cab2.addWidget(b)
        cab_lay.addLayout(hl_cab2)

        hl_auto_rc = QHBoxLayout()
        b_ar = QPushButton("Auto-Route Loops")
        b_ar.clicked.connect(self.on_auto_route_cables)
        b_clr_c = QPushButton("Clear Auto Cables")
        b_clr_c.clicked.connect(self.on_clear_auto_cables)
        hl_auto_rc.addWidget(b_ar)
        hl_auto_rc.addWidget(b_clr_c)
        cab_lay.addLayout(hl_auto_rc)

        hl_call = QHBoxLayout()
        self.cmb_callout = QComboBox()
        self.cmb_callout.setEditable(True)
        self.cmb_callout.addItems(STANDARD_CALLOUT_PRESETS)
        hl_call.addWidget(self.cmb_callout, stretch=1)
        btn_call = QPushButton("Place")
        btn_call.clicked.connect(self.on_place_callout)
        hl_call.addWidget(btn_call)
        cab_lay.addLayout(hl_call)

        hl_acall = QHBoxLayout()
        b_ac = QPushButton("Auto Callouts (140cm + Cat6)")
        b_ac.clicked.connect(self.on_auto_place_callouts)
        b_clr_n = QPushButton("Clear Auto Callouts")
        b_clr_n.clicked.connect(self.on_clear_auto_callouts)
        hl_acall.addWidget(b_ac)
        hl_acall.addWidget(b_clr_n)
        cab_lay.addLayout(hl_acall)

        bom_lay.addWidget(cab_grp)
        self.left_tabs.addTab(bom_page, "BOM & Automation")

        # Tab 2: Survey Sheet (Deterministic Mode)
        surv_page = QWidget()
        surv_lay = QVBoxLayout(surv_page)
        surv_lay.setContentsMargins(6, 6, 6, 6)

        self.lbl_survey_info = QLabel("No Survey Sheet loaded.\nLoad an Arc Survey Sheet PDF/Excel for deterministic placement.")
        self.lbl_survey_info.setWordWrap(True)
        surv_lay.addWidget(self.lbl_survey_info)

        s_btn_row = QHBoxLayout()
        b_ld_s = QPushButton("Load Survey PDF/XLSX")
        b_ld_s.setObjectName("PrimaryBtn")
        b_ld_s.clicked.connect(self.on_load_survey)
        b_mk_fl = QPushButton("Create Floor Tabs")
        b_mk_fl.clicked.connect(self.on_create_floors_from_survey)
        s_btn_row.addWidget(b_ld_s)
        s_btn_row.addWidget(b_mk_fl)
        surv_lay.addLayout(s_btn_row)

        fl_sel_row = QHBoxLayout()
        fl_sel_row.addWidget(QLabel("Survey Floor:"))
        self.cmb_survey_tab_floor = QComboBox()
        self.cmb_survey_tab_floor.currentIndexChanged.connect(self.refresh_survey_table)
        fl_sel_row.addWidget(self.cmb_survey_tab_floor, stretch=1)
        surv_lay.addLayout(fl_sel_row)

        self.tbl_survey = QTableWidget(0, 4)
        self.tbl_survey.setHorizontalHeaderLabels(["Room", "Type", "Lights", "Exact Devices"])
        self.tbl_survey.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_survey.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_survey.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_survey.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_survey.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        surv_lay.addWidget(self.tbl_survey, stretch=1)

        s_apply_row = QHBoxLayout()
        b_apply_one = QPushButton("Apply Selected Floor (Deterministic)")
        b_apply_one.setObjectName("PrimaryBtn")
        b_apply_one.clicked.connect(self.on_apply_survey_active_floor)
        b_apply_all = QPushButton("Apply All Floors")
        b_apply_all.clicked.connect(self.on_apply_survey_all_floors)
        s_apply_row.addWidget(b_apply_one)
        s_apply_row.addWidget(b_apply_all)
        surv_lay.addLayout(s_apply_row)

        self.left_tabs.addTab(surv_page, "Survey Sheet")

        # Tab 3: Rooms, Exclusions, Detection & CAD Layers (Scrollable + Collapsible Sections)
        layer_scroll = QScrollArea()
        layer_scroll.setWidgetResizable(True)
        layer_scroll.setFrameShape(QFrame.Shape.NoFrame)
        layer_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        layer_page = QWidget()
        layer_lay = QVBoxLayout(layer_page)
        layer_lay.setContentsMargins(6, 6, 6, 6)
        layer_lay.setSpacing(6)

        # Manual Room Highlighting section
        sec_rooms = CollapsibleSection("Highlight & Name Room Boundaries", expanded=True)
        rm_lay = sec_rooms.content_layout
        rm_row1 = QHBoxLayout()
        b_rm_rect = QPushButton("Highlight Room (Rect)")
        b_rm_rect.setObjectName("AccentBtn")
        b_rm_rect.clicked.connect(self.on_draw_room_rect_mode)
        b_rm_poly = QPushButton("Highlight Room (Lines/Poly)")
        b_rm_poly.setObjectName("AccentBtn")
        b_rm_poly.clicked.connect(self.on_draw_room_poly_mode)
        rm_row1.addWidget(b_rm_rect)
        rm_row1.addWidget(b_rm_poly)
        rm_row2 = QHBoxLayout()
        b_rm_ren = QPushButton("Rename Selected Room")
        b_rm_ren.clicked.connect(self.on_rename_selected_room)
        b_rm_clr_auto = QPushButton("Clear Auto Rooms Only")
        b_rm_clr_auto.clicked.connect(self.on_clear_auto_rooms)
        rm_row2.addWidget(b_rm_ren)
        rm_row2.addWidget(b_rm_clr_auto)
        rm_lay.addLayout(rm_row1)
        rm_lay.addLayout(rm_row2)
        layer_lay.addWidget(sec_rooms)

        sec_excl = CollapsibleSection("Exclusion Areas (Skip Clutter in Detection & PDF)", expanded=False)
        ex_lay = sec_excl.content_layout
        ex_row = QHBoxLayout()
        b_ex_draw = QPushButton("Draw Exclude Area")
        b_ex_draw.setObjectName("DangerBtn")
        b_ex_draw.clicked.connect(self.on_draw_exclusion_mode)
        b_ex_clr = QPushButton("Clear Exclusions")
        b_ex_clr.clicked.connect(self.on_clear_exclusions)
        ex_row.addWidget(b_ex_draw)
        ex_row.addWidget(b_ex_clr)
        self.chk_show_exclusions = QCheckBox("Show Exclusion Zones (Select + Del to remove one)")
        self.chk_show_exclusions.setChecked(True)
        self.chk_show_exclusions.toggled.connect(self.on_overlay_toggled)
        ex_lay.addLayout(ex_row)
        ex_lay.addWidget(self.chk_show_exclusions)
        layer_lay.addWidget(sec_excl)

        sec_det = CollapsibleSection("Auto-Detection (Rooms, Doors, Walls & Complex Outer Wall)", expanded=True)
        det_lay = sec_det.content_layout
        self.chk_show_rooms = QCheckBox("Show Rooms (Auto + Highlighted)")
        self.chk_show_rooms.setChecked(True)
        self.chk_show_rooms.toggled.connect(self.on_overlay_toggled)
        self.chk_show_doors = QCheckBox("Show Auto-Detected Doors (Single & Double)")
        self.chk_show_doors.setChecked(True)
        self.chk_show_doors.toggled.connect(self.on_overlay_toggled)
        self.chk_show_walls = QCheckBox("Show Detected Walls (Interior + Outer)")
        self.chk_show_walls.setChecked(True)
        self.chk_show_walls.toggled.connect(self.on_overlay_toggled)
        self.chk_show_outer = QCheckBox("Show Complex Outer Wall Envelope (Villa/Apartment)")
        self.chk_show_outer.setChecked(True)
        self.chk_show_outer.toggled.connect(self.on_overlay_toggled)
        self.chk_snap_rooms_walls = QCheckBox("Snap Auto-Detected Rooms to Detected Walls")
        self.chk_snap_rooms_walls.setChecked(True)
        self.chk_snap_doors = QCheckBox("Snap Manual Switches Near Door Hinges")
        self.chk_snap_doors.setChecked(True)
        self.chk_snap_doors.toggled.connect(self.on_snap_toggled)

        rad_row = QHBoxLayout()
        rad_row.addWidget(QLabel("Door R:"))
        self.spn_door_rmin = QDoubleSpinBox()
        self.spn_door_rmin.setRange(0.0, 50000.0)
        self.spn_door_rmin.setSpecialValueText("Auto")
        self.spn_door_rmin.setValue(0.0)
        self.spn_door_rmin.setMinimumHeight(24)
        rad_row.addWidget(self.spn_door_rmin)
        rad_row.addWidget(QLabel("-"))
        self.spn_door_rmax = QDoubleSpinBox()
        self.spn_door_rmax.setRange(0.0, 50000.0)
        self.spn_door_rmax.setSpecialValueText("Auto")
        self.spn_door_rmax.setValue(0.0)
        self.spn_door_rmax.setMinimumHeight(24)
        rad_row.addWidget(self.spn_door_rmax)

        wth_row = QHBoxLayout()
        wth_row.addWidget(QLabel("Wall T:"))
        self.spn_wall_tmin = QDoubleSpinBox()
        self.spn_wall_tmin.setRange(0.0, 5000.0)
        self.spn_wall_tmin.setSpecialValueText("Auto")
        self.spn_wall_tmin.setValue(0.0)
        self.spn_wall_tmin.setMinimumHeight(24)
        wth_row.addWidget(self.spn_wall_tmin)
        wth_row.addWidget(QLabel("-"))
        self.spn_wall_tmax = QDoubleSpinBox()
        self.spn_wall_tmax.setRange(0.0, 5000.0)
        self.spn_wall_tmax.setSpecialValueText("Auto")
        self.spn_wall_tmax.setValue(0.0)
        self.spn_wall_tmax.setMinimumHeight(24)
        wth_row.addWidget(self.spn_wall_tmax)

        det_btns = QHBoxLayout()
        b_redetect = QPushButton("Re-Detect All")
        b_redetect.clicked.connect(self.on_run_detectors)
        b_clr_walls = QPushButton("Clear Walls")
        b_clr_walls.clicked.connect(self.on_clear_walls)
        b_clr_doors = QPushButton("Clear Doors")
        b_clr_doors.clicked.connect(self.on_clear_doors)
        b_clr_rooms = QPushButton("Clear Rooms")
        b_clr_rooms.clicked.connect(self.on_clear_rooms)
        det_btns.addWidget(b_redetect)
        det_btns.addWidget(b_clr_walls)
        det_btns.addWidget(b_clr_doors)
        det_btns.addWidget(b_clr_rooms)

        self.lbl_detect_stats = QLabel("Rooms: 0 | Doors: 0 | Walls: 0 (0 Out, 0 In) | Excl: 0")
        det_lay.addWidget(self.chk_show_rooms)
        det_lay.addWidget(self.chk_show_doors)
        det_lay.addWidget(self.chk_show_walls)
        det_lay.addWidget(self.chk_show_outer)
        det_lay.addWidget(self.chk_snap_rooms_walls)
        det_lay.addWidget(self.chk_snap_doors)
        det_lay.addLayout(rad_row)
        det_lay.addLayout(wth_row)
        det_lay.addLayout(det_btns)
        det_lay.addWidget(self.lbl_detect_stats)
        layer_lay.addWidget(sec_det)

        sec_layers = CollapsibleSection("CAD Layers (Active Floor)", expanded=True)
        lyr_v = sec_layers.content_layout

        self.txt_layer_filter = QLineEdit()
        self.txt_layer_filter.setPlaceholderText("Filter layers (e.g. DOOR, WALL, FURN)...")
        self.txt_layer_filter.textChanged.connect(self.on_filter_layers)
        lyr_v.addWidget(self.txt_layer_filter)

        hl_lb1 = QHBoxLayout()
        b_all = QPushButton("Show All")
        b_all.clicked.connect(lambda: self.set_all_layers_visible(True))
        b_hide_all = QPushButton("Hide All")
        b_hide_all.clicked.connect(lambda: self.set_all_layers_visible(False))
        b_invert = QPushButton("Invert")
        b_invert.clicked.connect(self.on_invert_layers)
        hl_lb1.addWidget(b_all)
        hl_lb1.addWidget(b_hide_all)
        hl_lb1.addWidget(b_invert)
        lyr_v.addLayout(hl_lb1)

        self.chk_hide_dims = QCheckBox("Hide Dimensions (Lines, Ticks & Numbers on Canvas + PDF)")
        self.chk_hide_dims.setChecked(False)
        self.chk_hide_dims.toggled.connect(self.on_hide_dims_toggled)
        lyr_v.addWidget(self.chk_hide_dims)

        b_clutter = QPushButton("Hide Clutter (Hatch / Dim / Furniture)")
        b_clutter.clicked.connect(self.on_hide_clutter_layers)
        lyr_v.addWidget(b_clutter)

        self.lst_layers = QListWidget()
        self.lst_layers.setMinimumHeight(130)
        self.lst_layers.itemChanged.connect(self.on_layer_item_changed)
        lyr_v.addWidget(self.lst_layers)
        layer_lay.addWidget(sec_layers)
        layer_lay.addStretch(1)

        layer_scroll.setWidget(layer_page)
        self.left_tabs.addTab(layer_scroll, "Rooms, Layers & Detection")

        # ---- CENTER PANEL ----
        self.floor_tabs = QTabWidget()
        self.floor_tabs.currentChanged.connect(self.on_active_floor_changed)
        splitter.addWidget(self.floor_tabs)

        # ---- RIGHT PANEL ----
        right_panel = QWidget()
        right_panel.setMinimumWidth(305)
        right_panel.setMaximumWidth(400)
        r_lay = QVBoxLayout(right_panel)
        r_lay.setContentsMargins(6, 6, 6, 6)

        sym_grp = QGroupBox("Component Sizing && Symbol Engine")
        sym_form = QFormLayout(sym_grp)

        self.cmb_sym_mode = QComboBox()
        self.cmb_sym_mode.addItems(["Assets (SVG/PNG) + Vector Fallback", "Pure Programmatic Vector"])
        self.cmb_sym_mode.currentIndexChanged.connect(self.on_symbol_prefs_changed)
        sym_form.addRow("Symbol Mode:", self.cmb_sym_mode)

        # Drawing Scale (Auto-detected or Manual preset) -> keeps icon & callout sizes proportional to real meters!
        self.cmb_scale_preset = QComboBox()
        self.cmb_scale_preset.addItems([
            "Auto-Detect Scale",
            "DXF Meters (1 u/m)",
            "DXF Centimeters (100 u/m)",
            "DXF Millimeters (1000 u/m)",
            "PDF 1:25 (~43.5 u/m)",
            "PDF 1:50 (~28.3 u/m)",
            "PDF 1:100 (~14.2 u/m)",
            "Custom Units/m",
        ])
        self.cmb_scale_preset.currentIndexChanged.connect(self.on_scale_preset_changed)
        sym_form.addRow("Drawing Scale:", self.cmb_scale_preset)

        hl_sc_val = QHBoxLayout()
        self.txt_upm = QLineEdit("0.0")
        self.txt_upm.setFixedWidth(72)
        self.txt_upm.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_upm.setValidator(QDoubleValidator(0.01, 100000.0, 2, self))
        self.txt_upm.setToolTip("Drawing scale in CAD/PDF units per 1.0 real meter")
        self.txt_upm.editingFinished.connect(self.on_manual_scale_committed)
        hl_sc_val.addWidget(self.txt_upm)
        hl_sc_val.addWidget(QLabel("u/m | Icon:"))
        self.txt_icon_m = QLineEdit("0.36")
        self.txt_icon_m.setFixedWidth(48)
        self.txt_icon_m.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_icon_m.setValidator(QDoubleValidator(0.05, 5.0, 2, self))
        self.txt_icon_m.setToolTip("Physical icon diameter in real meters (default 0.36 m)")
        self.txt_icon_m.editingFinished.connect(self.on_manual_scale_committed)
        hl_sc_val.addWidget(self.txt_icon_m)
        hl_sc_val.addWidget(QLabel("m"))
        sym_form.addRow("Scale / Size:", hl_sc_val)

        # Direct Text Box for Floor Item Size
        hl_sz = QHBoxLayout()
        btn_sm = QPushButton("-20%")
        btn_sm.setFixedWidth(44)
        btn_sm.clicked.connect(lambda: self.nudge_symbol_size(0.80))
        self.txt_sym_size = QLineEdit("18.0")
        self.txt_sym_size.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_sym_size.setValidator(QDoubleValidator(0.5, 50000.0, 2, self))
        self.txt_sym_size.setPlaceholderText("e.g. 18.0")
        self.txt_sym_size.editingFinished.connect(lambda: self._apply_floor_size_text(self.txt_sym_size.text()))
        btn_lg = QPushButton("+20%")
        btn_lg.setFixedWidth(44)
        btn_lg.clicked.connect(lambda: self.nudge_symbol_size(1.25))
        hl_sz.addWidget(btn_sm)
        hl_sz.addWidget(self.txt_sym_size, stretch=1)
        hl_sz.addWidget(btn_lg)
        sym_form.addRow("Item Size (Units):", hl_sz)

        # Direct Text Box for Selected Item Scale
        hl_sel_sz = QHBoxLayout()
        self.txt_sel_scale = QLineEdit("1.00")
        self.txt_sel_scale.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_sel_scale.setValidator(QDoubleValidator(0.10, 10.0, 2, self))
        self.txt_sel_scale.setPlaceholderText("1.00")
        self.txt_sel_scale.setEnabled(False)
        self.txt_sel_scale.editingFinished.connect(self.on_selected_scale_text_committed)
        btn_rst_sc = QPushButton("1.0x")
        btn_rst_sc.setFixedWidth(44)
        btn_rst_sc.clicked.connect(self.on_reset_selected_scale)
        hl_sel_sz.addWidget(self.txt_sel_scale, stretch=1)
        hl_sel_sz.addWidget(btn_rst_sc)
        sym_form.addRow("Selected Scale:", hl_sel_sz)

        hl_ast = QHBoxLayout()
        self.txt_assets_dir = QLineEdit(self.meta.assets_dir)
        btn_ast = QPushButton("...")
        btn_ast.setFixedWidth(32)
        btn_ast.clicked.connect(self.on_pick_assets_dir)
        hl_ast.addWidget(self.txt_assets_dir)
        hl_ast.addWidget(btn_ast)
        sym_form.addRow("Assets Dir:", hl_ast)

        hl_oda = QHBoxLayout()
        self.txt_oda_path = QLineEdit(self.meta.oda_converter_path)
        self.txt_oda_path.setPlaceholderText("Auto-detected or pick ODAFileConverter.exe")
        btn_oda = QPushButton("...")
        btn_oda.setFixedWidth(32)
        btn_oda.clicked.connect(self.on_pick_oda_exe)
        hl_oda.addWidget(self.txt_oda_path)
        hl_oda.addWidget(btn_oda)
        sym_form.addRow("ODA DWG Exe:", hl_oda)

        r_lay.addWidget(sym_grp)

        tb_grp = QGroupBox("Title Block Metadata")
        tb_form = QFormLayout(tb_grp)
        self.txt_project = QLineEdit(self.meta.project_name)
        self.txt_drg_title = QLineEdit()
        self.txt_pm = QLineEdit(self.meta.project_manager)
        self.txt_drawn_by = QLineEdit(self.meta.drawn_by)
        self.txt_date = QLineEdit(self.meta.date_str)
        self.txt_quote_no = QLineEdit(self.meta.quotation_number)

        for w in (self.txt_project, self.txt_drg_title, self.txt_pm, self.txt_drawn_by, self.txt_date, self.txt_quote_no):
            w.textChanged.connect(self.on_metadata_edited)

        tb_form.addRow("Project:", self.txt_project)
        tb_form.addRow("Floor Title:", self.txt_drg_title)
        tb_form.addRow("Project Mgr:", self.txt_pm)
        tb_form.addRow("Drawn By:", self.txt_drawn_by)
        tb_form.addRow("Date:", self.txt_date)
        tb_form.addRow("Quotation #:", self.txt_quote_no)

        hl_logo = QHBoxLayout()
        self.txt_logo = QLineEdit(self.meta.logo_path)
        btn_logo = QPushButton("Logo")
        btn_logo.clicked.connect(self.on_pick_logo)
        hl_logo.addWidget(self.txt_logo)
        hl_logo.addWidget(btn_logo)
        tb_form.addRow("Brand Logo:", hl_logo)

        r_lay.addWidget(tb_grp)

        notes_grp = QGroupBox("General Notes (Active Floor)")
        n_lay = QVBoxLayout(notes_grp)
        self.txt_notes = QTextEdit()
        self.txt_notes.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.txt_notes.textChanged.connect(self.on_notes_edited)
        n_lay.addWidget(self.txt_notes)
        btn_reset_notes = QPushButton("Reset to Auto Notes (From Placed Devices)")
        btn_reset_notes.clicked.connect(self.on_reset_auto_notes)
        n_lay.addWidget(btn_reset_notes)
        r_lay.addWidget(notes_grp, stretch=1)

        splitter.addWidget(right_panel)
        splitter.setSizes([410, 880, 325])

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        self.lbl_coords = QLabel("X: 0.0  Y: 0.0")
        self.lbl_status = QLabel(
            "Ready. Use 'Room Rect' / 'Room Poly' to highlight & name rooms, type exact 'Size:', and toggle 'Follow Routing' when dragging."
        )
        sb.addWidget(self.lbl_status, stretch=1)
        sb.addPermanentWidget(self.lbl_coords)

    # ------------------------------------------------------------------ Helpers
    def active_view(self) -> Optional[FloorCanvasView]:
        w = self.floor_tabs.currentWidget()
        return w if isinstance(w, FloorCanvasView) else None

    def _survey_room_suggestions(self) -> List[str]:
        if not self.survey_data or not self.survey_data.floors:
            return []
        if hasattr(self, "cmb_survey_tab_floor"):
            idx = self.cmb_survey_tab_floor.currentIndex()
            if 0 <= idx < len(self.survey_data.floors):
                return [rm.room_name for rm in self.survey_data.floors[idx].rooms]
        v = self.active_view()
        if not v:
            return []
        sf = match_survey_floor_to_sheet(self.survey_data, v.floor)
        return [rm.room_name for rm in sf.rooms] if sf else []

    def apply_theme(self, mode: str) -> None:
        self.theme_mode = "dark" if mode == "dark" else "light"
        self.setStyleSheet(DARK_STYLESHEET if self.theme_mode == "dark" else LIGHT_STYLESHEET)
        self.btn_theme.setText("Light" if self.theme_mode == "dark" else "Dark")
        for view in self.floor_views.values():
            view.apply_canvas_theme(self.theme_mode == "dark")

    def on_toggle_theme(self) -> None:
        self.apply_theme("light" if self.theme_mode == "dark" else "dark")

    def add_floor_tab(self, name: str, floor_sheet: Optional[FloorSheet] = None) -> FloorCanvasView:
        sheet = floor_sheet or FloorSheet(
            floor_id=new_id("fl"),
            name=name,
            drawing_title=f"{name} - Automation System",
        )
        view = FloorCanvasView(sheet, self)
        view.assets_dir = self.meta.assets_dir
        view.prefer_assets = self.meta.prefer_asset_icons
        view.show_rooms_overlay = self.chk_show_rooms.isChecked()
        view.show_doors_overlay = self.chk_show_doors.isChecked()
        view.show_walls_overlay = self.chk_show_walls.isChecked()
        view.show_outer_wall_overlay = self.chk_show_outer.isChecked()
        view.show_exclusions_overlay = self.chk_show_exclusions.isChecked()
        view.snap_to_doors = self.chk_snap_doors.isChecked()
        view.follow_routing_on_drag = self.chk_follow_route.isChecked()
        view.auto_reorder_on_drag = self.chk_auto_reorder.isChecked()
        view.room_name_suggestions_provider = self._survey_room_suggestions
        view.key_event_handler = self._dispatch_key_event
        view.apply_canvas_theme(self.theme_mode == "dark")
        view.hide_dimensions = self.chk_hide_dims.isChecked()
        view.state_changed.connect(self.on_canvas_state_changed)
        view.selection_changed.connect(self.on_canvas_selection_changed)
        view.ha_panel_placed.connect(self.on_ha_panel_placed)
        view.cursor_moved.connect(lambda x, y: self.lbl_coords.setText(f"X: {x:.1f}   Y: {y:.1f}"))
        view.status_message.connect(lambda msg: self.lbl_status.setText(msg))
        view.scale_all_requested.connect(self.nudge_symbol_size)

        self.floor_views[sheet.floor_id] = view
        self.floor_order.append(sheet.floor_id)
        idx = self.floor_tabs.addTab(view, sheet.name)
        self.floor_tabs.setCurrentIndex(idx)
        return view

    # ------------------------------------------------------------------ Room Highlighting & Exclusions
    def on_draw_room_rect_mode(self) -> None:
        v = self.active_view()
        if v:
            v.set_mode_draw_room_rect()

    def on_draw_room_poly_mode(self) -> None:
        v = self.active_view()
        if v:
            v.set_mode_draw_room_poly()

    def on_rename_selected_room(self) -> None:
        v = self.active_view()
        if not v:
            return
        ids = v.selected_room_ids()
        if not ids:
            QMessageBox.information(self, "Select a Room", "Click a highlighted room box/polygon on the canvas first (or double-click it directly).")
            return
        v.rename_room_by_id(ids[0])

    def on_clear_auto_rooms(self) -> None:
        v = self.active_view()
        if not v:
            return
        before = len(v.floor.rooms)
        v.floor.rooms = [r for r in v.floor.rooms if r.source == "manual"]
        v.refresh_overlays(self.chk_show_rooms.isChecked(), self.chk_show_doors.isChecked(), self.chk_show_exclusions.isChecked())
        self.refresh_detect_stats()
        self.lbl_status.setText(f"Cleared {before - len(v.floor.rooms)} auto-detected room(s); kept {len(v.floor.rooms)} manual room(s).")

    def on_draw_exclusion_mode(self) -> None:
        v = self.active_view()
        if v:
            v.set_mode_draw_exclusion()

    def on_clear_exclusions(self) -> None:
        v = self.active_view()
        if not v:
            return
        v.floor.exclusions.clear()
        recompute_all_auto_cables(v.floor, reoptimize_order=self.chk_auto_reorder.isChecked())
        v.rebuild_scene()
        self.refresh_detect_stats()
        self.lbl_status.setText(f"Cleared all exclusion zones on {v.floor.name} and refreshed cable routes.")

    def on_follow_routing_toggled(self, checked: bool) -> None:
        self.chk_tb_follow_route.blockSignals(True)
        self.chk_tb_follow_route.setChecked(checked)
        self.chk_tb_follow_route.blockSignals(False)
        self.chk_follow_route.blockSignals(True)
        self.chk_follow_route.setChecked(checked)
        self.chk_follow_route.blockSignals(False)
        for v in self.floor_views.values():
            v.follow_routing_on_drag = checked
        self.lbl_status.setText(
            "Follow Routing ON: dragging any routed device or HA Panel updates connected cables live."
            if checked
            else "Follow Routing OFF: devices move independently without altering cable routes."
        )

    def on_auto_reorder_toggled(self, checked: bool) -> None:
        for v in self.floor_views.values():
            v.auto_reorder_on_drag = checked
            if checked:
                recompute_all_auto_cables(v.floor, reoptimize_order=True)
                v.rebuild_scene()
        self.lbl_status.setText(
            "Auto-Reorder ON: loop order dynamically uncrosses & optimizes as you drag devices."
            if checked
            else "Auto-Reorder OFF: loop keeps its fixed device visit order while dragging."
        )

    # ------------------------------------------------------------------ Sizing Text Boxes
    def _sync_size_boxes(self, val: float) -> None:
        self._suppress_size_sync = True
        formatted = f"{val:.1f}"
        self.txt_tb_sym_size.setText(formatted)
        self.txt_sym_size.setText(formatted)
        self._suppress_size_sync = False
        self._pending_ha_callback = None

    def _apply_floor_size_text(self, text: str) -> None:
        if self._suppress_size_sync:
            return
        try:
            val = float(text.strip())
        except ValueError:
            v = self.active_view()
            if v:
                self._sync_size_boxes(v.floor.symbol_scale_world)
            return
        val = max(0.5, min(50000.0, val))
        self._sync_size_boxes(val)
        view = self.active_view()
        if view:
            view.update_symbol_preferences(val, self.meta.assets_dir, self.meta.prefer_asset_icons)
            self.lbl_status.setText(f"Floor item size set to {val:.1f} units.")

    def nudge_symbol_size(self, factor: float) -> None:
        view = self.active_view()
        if not view:
            return
        if view.selected_device_items() or view.selected_callout_items():
            view.scale_selected_items(factor)
            return
        new_val = max(0.5, min(50000.0, view.floor.symbol_scale_world * factor))
        self._sync_size_boxes(new_val)
        view.update_symbol_preferences(new_val, self.meta.assets_dir, self.meta.prefer_asset_icons)
        self.lbl_status.setText(f"Active floor item size set to {new_val:.1f} units.")

    def on_canvas_selection_changed(self) -> None:
        view = self.active_view()
        devs = view.selected_device_items() if view else []
        if devs:
            self.txt_sel_scale.setEnabled(True)
            self.txt_sel_scale.setText(f"{devs[0].device.scale:.2f}")
        else:
            self.txt_sel_scale.setEnabled(False)
            self.txt_sel_scale.setText("1.00")

    def on_selected_scale_text_committed(self) -> None:
        view = self.active_view()
        if not view or not view.selected_device_items():
            return
        try:
            val = float(self.txt_sel_scale.text().strip().rstrip("xX"))
        except ValueError:
            self.on_canvas_selection_changed()
            return
        val = max(0.10, min(10.0, val))
        self.txt_sel_scale.setText(f"{val:.2f}")
        view.set_selected_devices_scale(val)
        self.lbl_status.setText(f"Selected component scale set to {val:.2f}x.")

    def on_reset_selected_scale(self) -> None:
        self.txt_sel_scale.setText("1.00")
        self.on_selected_scale_text_committed()

    # ------------------------------------------------------------------ Survey Sheet (Deterministic Mode)
    def on_load_survey(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Arc Survey Sheet",
            "",
            "Survey Sheets (*.pdf *.xlsx);;PDF Files (*.pdf);;Excel Files (*.xlsx)",
        )
        if not path:
            return
        try:
            sdata = parse_survey_sheet(path)
        except Exception as exc:
            QMessageBox.critical(self, "Survey Sheet Parse Error", str(exc))
            return

        if not sdata.floors:
            QMessageBox.warning(self, "Empty Survey Sheet", "No floor/room rows could be extracted from this file.")
            return

        self.survey_data = sdata
        self.meta.survey_sheet_path = path
        if sdata.project_name and not self.txt_project.text().strip():
            self.meta.project_name = sdata.project_name
            self.txt_project.setText(sdata.project_name)
        if sdata.quotation_number and not self.txt_quote_no.text().strip():
            self.meta.quotation_number = sdata.quotation_number
            self.txt_quote_no.setText(sdata.quotation_number)
        if sdata.date_str:
            self.meta.date_str = sdata.date_str
            self.txt_date.setText(sdata.date_str)

        self.refresh_survey_ui()
        self.left_tabs.setCurrentIndex(1)
        self.lbl_status.setText(
            f"Loaded Survey Sheet ({sdata.format_name}): {len(sdata.floors)} floor(s), "
            f"{sdata.total_rooms()} rooms, {sdata.total_devices()} deterministic devices."
        )

    def refresh_survey_ui(self) -> None:
        self.cmb_survey_tab_floor.blockSignals(True)
        self.cmb_survey_tab_floor.clear()
        if not self.survey_data:
            self.lbl_survey_info.setText("No Survey Sheet loaded.")
            self.tbl_survey.setRowCount(0)
            self.cmb_survey_tab_floor.blockSignals(False)
            return

        s = self.survey_data
        self.lbl_survey_info.setText(
            f"Format: {s.format_name} | Ref: {s.quotation_number or '-'} | Client: {s.project_name or '-'}\n"
            f"Floors: {len(s.floors)} | Rooms: {s.total_rooms()} | Exact Field Devices: {s.total_devices()}"
        )
        for fl in s.floors:
            self.cmb_survey_tab_floor.addItem(f"{fl.floor_label} ({len(fl.rooms)} rooms)")
        self.cmb_survey_tab_floor.blockSignals(False)
        self._sync_survey_floor_dropdown_to_active_tab()
        self.refresh_survey_table()

    def _sync_survey_floor_dropdown_to_active_tab(self) -> None:
        if not self.survey_data:
            return
        v = self.active_view()
        if not v:
            return
        matched = match_survey_floor_to_sheet(self.survey_data, v.floor)
        if matched and matched in self.survey_data.floors:
            idx = self.survey_data.floors.index(matched)
            self.cmb_survey_tab_floor.blockSignals(True)
            self.cmb_survey_tab_floor.setCurrentIndex(idx)
            self.cmb_survey_tab_floor.blockSignals(False)

    def refresh_survey_table(self) -> None:
        self.tbl_survey.setRowCount(0)
        if not self.survey_data:
            return
        idx = self.cmb_survey_tab_floor.currentIndex()
        if idx < 0 or idx >= len(self.survey_data.floors):
            return
        sfloor = self.survey_data.floors[idx]
        for row_i, rm in enumerate(sfloor.rooms):
            self.tbl_survey.insertRow(row_i)
            self.tbl_survey.setItem(row_i, 0, QTableWidgetItem(rm.room_name))
            self.tbl_survey.setItem(row_i, 1, QTableWidgetItem(rm.room_category))
            l_it = QTableWidgetItem(str(rm.lighting_lines) if rm.lighting_lines else "-")
            l_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_survey.setItem(row_i, 2, l_it)
            parts = []
            for skey, qty in rm.devices.items():
                spec = SYMBOL_CATALOG.get(skey)
                lbl = spec.code if spec else skey
                parts.append(f"{lbl} x{qty}" if qty > 1 else lbl)
            self.tbl_survey.setItem(row_i, 3, QTableWidgetItem(", ".join(parts) if parts else "(Lighting only)"))

    def on_create_floors_from_survey(self) -> None:
        if not self.survey_data or not self.survey_data.floors:
            QMessageBox.information(self, "No Survey Sheet", "Load a Survey Sheet first.")
            return
        existing_names = {self.floor_views[fid].floor.name.lower() for fid in self.floor_order}
        created = 0
        if (
            len(self.floor_order) == 1
            and not self.floor_views[self.floor_order[0]].floor.source_path
            and not self.floor_views[self.floor_order[0]].floor.devices
        ):
            first_sf = self.survey_data.floors[0]
            v0 = self.floor_views[self.floor_order[0]]
            v0.floor.name = first_sf.floor_label
            v0.floor.drawing_title = f"{first_sf.floor_label} - Automation System"
            self.floor_tabs.setTabText(0, first_sf.floor_label)
            existing_names = {first_sf.floor_label.lower()}
            for sf in self.survey_data.floors[1:]:
                if sf.floor_label.lower() not in existing_names:
                    self.add_floor_tab(sf.floor_label)
                    existing_names.add(sf.floor_label.lower())
                    created += 1
        else:
            for sf in self.survey_data.floors:
                if sf.floor_label.lower() not in existing_names:
                    self.add_floor_tab(sf.floor_label)
                    existing_names.add(sf.floor_label.lower())
                    created += 1
        self.lbl_status.setText(f"Synced floor tabs from Survey Sheet ({len(self.survey_data.floors)} floors total, {created} added).")

    def on_apply_survey_active_floor(self) -> None:
        if not self.survey_data:
            QMessageBox.information(self, "No Survey Sheet", "Load a Survey Sheet first.")
            return
        v = self.active_view()
        if not v:
            return
        idx = self.cmb_survey_tab_floor.currentIndex()
        if idx < 0 or idx >= len(self.survey_data.floors):
            return
        sfloor = self.survey_data.floors[idx]
        rep = apply_survey_floor_deterministic(
            v.floor,
            sfloor,
            quote_items=self.quote_items,
            clear_existing_auto=True,
            include_ha_panel=True,
            stage_unmatched=True,
        )
        v.rebuild_scene()
        self.refresh_bom_table()
        self.refresh_notes_box()
        unm = f" | Staged unmatched: {', '.join(rep.unmatched_rooms)}" if rep.unmatched_rooms else ""
        self.lbl_status.setText(
            f"[Deterministic] Placed {rep.placed_devices} exact devices from '{sfloor.floor_label}' "
            f"into {len(rep.matched_rooms)} matched room(s){unm}."
        )

    def on_apply_survey_all_floors(self) -> None:
        if not self.survey_data:
            QMessageBox.information(self, "No Survey Sheet", "Load a Survey Sheet first.")
            return
        summary = []
        for fid in self.floor_order:
            v = self.floor_views[fid]
            sfloor = match_survey_floor_to_sheet(self.survey_data, v.floor)
            if not sfloor:
                continue
            rep = apply_survey_floor_deterministic(
                v.floor,
                sfloor,
                quote_items=self.quote_items,
                clear_existing_auto=True,
                include_ha_panel=True,
                stage_unmatched=True,
            )
            v.rebuild_scene()
            summary.append(f"{v.floor.name}: {rep.placed_devices}")
        self.refresh_bom_table()
        self.refresh_notes_box()
        self.lbl_status.setText("[Deterministic All Floors] " + " | ".join(summary))

    # ------------------------------------------------------------------ Unified Auto-Place
    def on_auto_place(self) -> None:
        view = self.active_view()
        if not view:
            return
        if not view.floor.rooms and all(not self.floor_views[fid].floor.rooms for fid in self.floor_order):
            QMessageBox.information(
                self,
                "No Rooms Defined",
                "Run 'Detect' or highlight rooms manually with 'Room Rect' / 'Room Poly' first.",
            )
            return

        sf_labels = [sf.floor_label for sf in self.survey_data.floors] if self.survey_data else []
        def_idx = 0
        if self.survey_data:
            matched = match_survey_floor_to_sheet(self.survey_data, view.floor)
            if matched and matched in self.survey_data.floors:
                def_idx = self.survey_data.floors.index(matched)

        dlg = AutoPlacementDialog(
            has_survey=bool(self.survey_data and self.survey_data.floors),
            has_quotation=bool(self.quote_items),
            stats_path=self.meta.stats_excel_path,
            survey_floor_labels=sf_labels,
            default_survey_idx=def_idx,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        clear_auto = dlg.chk_clear_auto.isChecked()
        use_all_floors = dlg.cmb_scope.currentIndex() == 1
        target_views = [self.floor_views[fid] for fid in self.floor_order] if use_all_floors else [view]
        need_ha = dlg.chk_ha.isChecked() or dlg.chk_also_route.isChecked()
        is_survey_mode = dlg.rb_survey.isChecked()
        is_pre_mode = dlg.rb_pre.isChecked()
        survey_idx = dlg.cmb_survey_floor.currentIndex()
        stage_unmatched = dlg.chk_stage_unmatched.isChecked()
        also_route = dlg.chk_also_route.isChecked()
        xls_path = dlg.txt_stats_xls.text().strip()
        metric = "max" if dlg.cmb_metric.currentIndex() == 0 else "mid"
        thresh = float(dlg.spn_thresh.value())

        def _execute_auto_place() -> None:
            summary_parts: List[str] = []
            if is_survey_mode and self.survey_data:
                for tv in target_views:
                    if not use_all_floors and survey_idx > 0:
                        sfloor = self.survey_data.floors[survey_idx - 1]
                    else:
                        sfloor = match_survey_floor_to_sheet(self.survey_data, tv.floor)
                    if not sfloor:
                        continue
                    rep = apply_survey_floor_deterministic(
                        tv.floor,
                        sfloor,
                        quote_items=self.quote_items,
                        clear_existing_auto=clear_auto,
                        include_ha_panel=need_ha,
                        stage_unmatched=stage_unmatched,
                    )
                    unm = f" ({len(rep.unmatched_rooms)} staged inside)" if rep.unmatched_rooms else ""
                    summary_parts.append(f"{tv.floor.name}: {rep.placed_devices} exact{unm}")
            else:
                if xls_path:
                    self.meta.stats_excel_path = xls_path
                rules = load_statistics_rules(self.meta.stats_excel_path)
                if is_pre_mode:
                    for tv in target_views:
                        added = auto_place_pre_quotation(
                            tv.floor,
                            rules,
                            threshold_pct=thresh,
                            metric=metric,
                            clear_existing_auto=clear_auto,
                            include_ha_panel=need_ha,
                        )
                        summary_parts.append(f"{tv.floor.name}: {len(added)} predicted")
                else:
                    all_devs = [d for fid in self.floor_order for d in self.floor_views[fid].floor.devices]
                    counts = auto_place_from_quotation(
                        [tv.floor for tv in target_views],
                        self.quote_items,
                        rules,
                        all_devs,
                        metric=metric,
                        clear_existing_auto=clear_auto,
                    )
                    for tv in target_views:
                        if need_ha and not any(d.symbol_key == "ha_panel" for d in tv.floor.devices):
                            occ = [(d.x, d.y) for d in tv.floor.devices]
                            tv.floor.devices.append(_create_auto_ha_panel(tv.floor, occ))
                        summary_parts.append(f"{tv.floor.name}: {counts.get(tv.floor.name, 0)} quoted")

            if also_route:
                for tv in target_views:
                    auto_route_floor_cables(
                        tv.floor,
                        clear_existing_auto=True,
                        include_cat6_star=True,
                        include_speaker_runs=True,
                    )
                    # Callouts disabled by default in v2.0.0 POC (still available manually via 'Auto Callouts')

            for tv in target_views:
                tv.rebuild_scene()

            self.refresh_bom_table()
            self.refresh_notes_box()
            mode_tag = "Deterministic Survey" if is_survey_mode else "Predictive Stats"
            self.lbl_status.setText(f"[{mode_tag}] " + " | ".join(summary_parts))

        if need_ha and not any(d.symbol_key == "ha_panel" for d in view.floor.devices):
            self._ensure_ha_panel_then(view, "Auto-Place & Auto-Route", _execute_auto_place)
        else:
            _execute_auto_place()

    def on_auto_route_cables(self) -> None:
        view = self.active_view()
        if not view:
            return

        def _do_route() -> None:
            stats, warn = auto_route_floor_cables(
                view.floor,
                clear_existing_auto=True,
                include_cat6_star=True,
                include_speaker_runs=True,
            )
            if warn:
                QMessageBox.warning(self, "Auto-Route", warn)
                return
            view.rebuild_scene()
            self.refresh_bom_table()
            self.refresh_notes_box()
            self.lbl_status.setText(
                f"Auto-Routed: KNX Loop ({stats['knx_loop_devices']} devs) + "
                f"Aux ({stats['aux_loop']}) + Screen Direct ({stats['screen_direct_runs']}) + "
                f"Cat 6 Star ({stats.get('cat6_star_runs', 0)}) + Speaker ({stats.get('speaker_runs', 0)})."
            )

        self._ensure_ha_panel_then(view, "Auto-Route", _do_route)

    def on_auto_place_callouts(self) -> None:
        view = self.active_view()
        if not view:
            return
        cnt = auto_place_callouts(view.floor, clear_existing_auto=True, include_ac_cat6=False)
        view.rebuild_scene()
        self.refresh_notes_box()
        self.lbl_status.setText(
            f"Auto-Placed {cnt} Arabic callout(s) (140 cm height for screens/keypads + Cat 6 from Rack for screens/APs)."
        )

    def on_clear_auto_devices(self) -> None:
        view = self.active_view()
        if not view:
            return
        before = len(view.floor.devices)
        view.floor.devices = [d for d in view.floor.devices if not d.auto_generated]
        view.rebuild_scene()
        self.refresh_bom_table()
        self.refresh_notes_box()
        self.lbl_status.setText(f"Cleared {before - len(view.floor.devices)} auto-placed device(s) on {view.floor.name}.")

    def on_clear_auto_cables(self) -> None:
        view = self.active_view()
        if not view:
            return
        before = len(view.floor.cables)
        view.floor.cables = [c for c in view.floor.cables if not c.auto_generated]
        view.rebuild_scene()
        self.lbl_status.setText(f"Cleared {before - len(view.floor.cables)} auto-routed cable(s) on {view.floor.name}.")

    def on_clear_auto_callouts(self) -> None:
        view = self.active_view()
        if not view:
            return
        before = len(view.floor.callouts)
        view.floor.callouts = [n for n in view.floor.callouts if not n.auto_generated]
        view.rebuild_scene()
        self.lbl_status.setText(f"Cleared {before - len(view.floor.callouts)} auto-placed callout(s) on {view.floor.name}.")

    # ------------------------------------------------------------------ Standard Actions
    def load_quotation_file(self, path: str, unit_key: Optional[str] = None) -> None:
        """Load a quotation PDF, prompting to bind a single unit when multiple apartments exist."""
        meta, units = parse_quotation_units(path)
        chosen_key = unit_key
        if not chosen_key:
            if len(units) > 1:
                labels = [
                    f"{k} ({len(v)} items)"
                    for k, v in units.items()
                ]
                sel, ok = QInputDialog.getItem(
                    self,
                    "Select Quotation Unit (Single-Unit POC)",
                    "This quotation contains multiple units. Select ONE unit to load:",
                    labels,
                    0,
                    False,
                )
                chosen_key = sel.split(" ", 1)[0] if (ok and sel) else next(iter(units.keys()))
            else:
                chosen_key = next(iter(units.keys()))

        items = units.get(chosen_key, [])
        self.quote_items = items
        if meta.project_name:
            self.meta.project_name = meta.project_name
            self.txt_project.setText(meta.project_name)
        if meta.quotation_number:
            self.meta.quotation_number = meta.quotation_number
            self.txt_quote_no.setText(meta.quotation_number)
        if meta.date_str:
            self.meta.date_str = meta.date_str
            self.txt_date.setText(meta.date_str)

        self.refresh_bom_table()
        unit_tag = f" [{chosen_key}]" if len(units) > 1 else ""
        self.lbl_status.setText(
            f"Parsed {len(items)} items{unit_tag} from quotation #{meta.quotation_number or '-'}."
        )

    def on_load_quotation(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select KNX Quotation PDF", "", "PDF Files (*.pdf)")
        if not path:
            return
        try:
            self.load_quotation_file(path)
        except Exception as exc:
            QMessageBox.critical(self, "Quotation Parse Error", str(exc))

    def on_load_floor_plan(self) -> None:
        view = self.active_view()
        if not view:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Select Floor Plan for {view.floor.name}",
            "",
            "CAD & PDF Plans (*.dwg *.dxf *.pdf);;DWG (*.dwg);;DXF (*.dxf);;PDF (*.pdf)",
        )
        if not path:
            return
        self._load_plan_into_view(view, path, run_detect=True)

    def _merge_detected_rooms_with_manual(self, view: FloorCanvasView, auto_rooms) -> None:
        manual_rooms = [r for r in view.floor.rooms if r.source == "manual"]
        filtered_auto = [
            ar for ar in auto_rooms
            if not any(mr.contains_point(ar.x, ar.y) for mr in manual_rooms)
        ]
        view.floor.rooms = manual_rooms + filtered_auto

    def _load_plan_into_view(self, view: FloorCanvasView, path: str, run_detect: bool = True) -> None:
        self.meta.oda_converter_path = self.txt_oda_path.text().strip()
        try:
            plan = load_floor_plan(path, oda_path=self.meta.oda_converter_path, pdf_page_index=view.floor.pdf_page_index)
        except Exception as exc:
            QMessageBox.critical(self, "Floor Plan Load Error", str(exc))
            return

        view.floor.source_path = path
        view.floor.source_type = plan.source_type
        if run_detect:
            auto_rms = detect_rooms(plan, exclusions=view.floor.exclusions, use_ocr_fallback=True)
            self._merge_detected_rooms_with_manual(view, auto_rms)
            view.floor.doors = detect_doors(
                plan,
                min_radius_override=self.spn_door_rmin.value(),
                max_radius_override=self.spn_door_rmax.value(),
                hidden_layers=view.floor.hidden_layers,
                exclusions=view.floor.exclusions,
            )
            walls, outer_poly = detect_walls_and_outer_envelope(
                plan,
                doors=view.floor.doors,
                min_thickness_override=self.spn_wall_tmin.value(),
                max_thickness_override=self.spn_wall_tmax.value(),
                hidden_layers=view.floor.hidden_layers,
                exclusions=view.floor.exclusions,
            )
            view.floor.walls = walls
            view.floor.outer_wall_polygon = outer_poly
            if self.chk_snap_rooms_walls.isChecked() and walls:
                snap_rooms_to_walls(view.floor.rooms, walls, doors=view.floor.doors, outer_poly=outer_poly)

        view.set_plan(plan)
        if run_detect and view.floor.units_per_meter <= 0:
            self._apply_auto_scale(view)
        else:
            self._sync_size_boxes(view.floor.symbol_scale_world)
            self._sync_scale_ui_for_view(view)
        self.refresh_layer_list()
        self.refresh_detect_stats()
        s_cnt = sum(1 for d in view.floor.doors if d.door_type == "single")
        d_cnt = sum(1 for d in view.floor.doors if d.door_type == "double")
        ow_cnt = sum(1 for w in view.floor.walls if w.is_outer)
        msg = (
            f"Loaded {os.path.basename(path)} | Scale: {view.floor.units_per_meter:.1f} u/m ({view.floor.scale_source}) | "
            f"Rooms: {len(view.floor.rooms)}, Doors: {len(view.floor.doors)}, "
            f"Walls: {len(view.floor.walls)} ({ow_cnt} outer), Dims tagged: {plan.dimension_segment_count}."
        )
        if plan.warnings:
            msg += " | " + "; ".join(plan.warnings)
        self.lbl_status.setText(msg)

    def on_run_detectors(self) -> None:
        view = self.active_view()
        if not view or not view.plan:
            QMessageBox.information(self, "No Floor Plan", "Load a .dwg, .dxf, or .pdf floor plan first.")
            return
        auto_rms = detect_rooms(view.plan, exclusions=view.floor.exclusions, use_ocr_fallback=True)
        self._merge_detected_rooms_with_manual(view, auto_rms)
        view.floor.doors = detect_doors(
            view.plan,
            min_radius_override=self.spn_door_rmin.value(),
            max_radius_override=self.spn_door_rmax.value(),
            hidden_layers=view.floor.hidden_layers,
            exclusions=view.floor.exclusions,
        )
        walls, outer_poly = detect_walls_and_outer_envelope(
            view.plan,
            doors=view.floor.doors,
            min_thickness_override=self.spn_wall_tmin.value(),
            max_thickness_override=self.spn_wall_tmax.value(),
            hidden_layers=view.floor.hidden_layers,
            exclusions=view.floor.exclusions,
        )
        view.floor.walls = walls
        view.floor.outer_wall_polygon = outer_poly
        snapped = 0
        if self.chk_snap_rooms_walls.isChecked() and walls:
            snapped = snap_rooms_to_walls(view.floor.rooms, walls, doors=view.floor.doors, outer_poly=outer_poly)
        view.refresh_overlays(
            self.chk_show_rooms.isChecked(),
            self.chk_show_doors.isChecked(),
            self.chk_show_exclusions.isChecked(),
            self.chk_show_walls.isChecked(),
            self.chk_show_outer.isChecked(),
        )
        self.refresh_detect_stats()
        s_cnt = sum(1 for d in view.floor.doors if d.door_type == "single")
        d_cnt = sum(1 for d in view.floor.doors if d.door_type == "double")
        ow_cnt = sum(1 for w in walls if w.is_outer)
        man_cnt = sum(1 for r in view.floor.rooms if r.source == "manual")
        self.lbl_status.setText(
            f"Detected {len(view.floor.rooms)} rooms ({man_cnt} manual, {snapped} wall-snapped), "
            f"{len(view.floor.doors)} doors ({s_cnt}S/{d_cnt}D), "
            f"{len(walls)} walls ({ow_cnt} outer, {len(walls) - ow_cnt} inner)."
        )

    def on_clear_walls(self) -> None:
        view = self.active_view()
        if not view:
            return
        view.floor.walls.clear()
        view.floor.outer_wall_polygon.clear()
        view.refresh_overlays(
            self.chk_show_rooms.isChecked(),
            self.chk_show_doors.isChecked(),
            self.chk_show_exclusions.isChecked(),
            self.chk_show_walls.isChecked(),
            self.chk_show_outer.isChecked(),
        )
        self.refresh_detect_stats()
        self.lbl_status.setText(f"Cleared detected walls & outer envelope on {view.floor.name}.")

    def on_clear_doors(self) -> None:
        view = self.active_view()
        if not view:
            return
        view.floor.doors.clear()
        view.refresh_overlays(self.chk_show_rooms.isChecked(), self.chk_show_doors.isChecked(), self.chk_show_exclusions.isChecked())
        self.refresh_detect_stats()
        self.lbl_status.setText(f"Cleared detected doors on {view.floor.name}.")

    def on_clear_rooms(self) -> None:
        view = self.active_view()
        if not view:
            return
        view.floor.rooms.clear()
        view.refresh_overlays(self.chk_show_rooms.isChecked(), self.chk_show_doors.isChecked(), self.chk_show_exclusions.isChecked())
        self.refresh_detect_stats()
        self.lbl_status.setText(f"Cleared all rooms on {view.floor.name}.")

    def on_tb_rooms_toggled(self, checked: bool) -> None:
        if self.chk_show_rooms.isChecked() != checked:
            self.chk_show_rooms.setChecked(checked)

    def on_tb_doors_toggled(self, checked: bool) -> None:
        if self.chk_show_doors.isChecked() != checked:
            self.chk_show_doors.setChecked(checked)

    def on_tb_walls_toggled(self, checked: bool) -> None:
        if self.chk_show_walls.isChecked() != checked:
            self.chk_show_walls.setChecked(checked)

    def on_tb_outer_toggled(self, checked: bool) -> None:
        if self.chk_show_outer.isChecked() != checked:
            self.chk_show_outer.setChecked(checked)

    def on_tb_hide_dims_toggled(self, checked: bool) -> None:
        if self.chk_hide_dims.isChecked() != checked:
            self.chk_hide_dims.setChecked(checked)

    def on_hide_dims_toggled(self, checked: bool) -> None:
        self.btn_tb_hide_dims.blockSignals(True)
        self.btn_tb_hide_dims.setChecked(checked)
        self.btn_tb_hide_dims.blockSignals(False)
        for v in self.floor_views.values():
            v.set_hide_dimensions(checked)
        self.lbl_status.setText("Dimensions hidden on canvas & PDF export." if checked else "Dimensions visible.")

    def _sync_scale_ui_for_view(self, view: FloorCanvasView) -> None:
        self._suppress_size_sync = True
        self.txt_upm.setText(f"{view.floor.units_per_meter:.2f}" if view.floor.units_per_meter > 0 else "0.0")
        self.txt_icon_m.setText(f"{view.floor.icon_size_meters:.2f}")
        self.cmb_scale_preset.blockSignals(True)
        if view.floor.scale_source.startswith("auto") or view.floor.scale_source.startswith("dxf"):
            self.cmb_scale_preset.setCurrentIndex(0)
        else:
            self.cmb_scale_preset.setCurrentIndex(7)
        self.cmb_scale_preset.blockSignals(False)
        self._suppress_size_sync = False

    def _apply_auto_scale(self, view: FloorCanvasView) -> Tuple[float, str]:
        if not view.plan:
            return (0.0, "none")
        upm, src = detect_drawing_scale(view.plan, doors=view.floor.doors, walls=view.floor.walls)
        view.floor.units_per_meter = upm
        view.floor.scale_source = src
        world_sz = max(2.0, upm * view.floor.icon_size_meters)
        view.update_symbol_preferences(world_sz, self.meta.assets_dir, self.meta.prefer_asset_icons)
        self._sync_size_boxes(world_sz)
        self._sync_scale_ui_for_view(view)
        return (upm, src)

    def on_scale_preset_changed(self, idx: int) -> None:
        view = self.active_view()
        if not view:
            return
        preset_upm = {1: 1.0, 2: 100.0, 3: 1000.0, 4: 43.5, 5: 28.35, 6: 14.17}
        if idx == 0:
            upm, src = self._apply_auto_scale(view)
            self.lbl_status.setText(f"Auto-detected drawing scale: {upm:.2f} u/m ({src}) -> icon size {view.floor.symbol_scale_world:.1f} units.")
            return
        if idx in preset_upm:
            upm = preset_upm[idx]
            view.floor.units_per_meter = upm
            view.floor.scale_source = f"preset:{self.cmb_scale_preset.currentText()}"
            world_sz = max(0.5, upm * view.floor.icon_size_meters)
            view.update_symbol_preferences(world_sz, self.meta.assets_dir, self.meta.prefer_asset_icons)
            self._sync_size_boxes(world_sz)
            self._suppress_size_sync = True
            self.txt_upm.setText(f"{upm:.2f}")
            self._suppress_size_sync = False
            self.lbl_status.setText(f"Applied scale {upm:.2f} u/m -> icon size {world_sz:.1f} units ({view.floor.icon_size_meters:.2f} m).")

    def on_manual_scale_committed(self) -> None:
        if self._suppress_size_sync:
            return
        view = self.active_view()
        if not view:
            return
        try:
            upm = float(self.txt_upm.text().strip())
            icon_m = float(self.txt_icon_m.text().strip())
        except ValueError:
            self._sync_scale_ui_for_view(view)
            return
        if upm <= 0.0:
            return
        icon_m = max(0.05, min(5.0, icon_m))
        view.floor.units_per_meter = upm
        view.floor.icon_size_meters = icon_m
        view.floor.scale_source = "manual"
        world_sz = max(0.5, upm * icon_m)
        view.update_symbol_preferences(world_sz, self.meta.assets_dir, self.meta.prefer_asset_icons)
        self._sync_size_boxes(world_sz)
        self.cmb_scale_preset.blockSignals(True)
        self.cmb_scale_preset.setCurrentIndex(7)
        self.cmb_scale_preset.blockSignals(False)
        self.lbl_status.setText(f"Scale set to {upm:.2f} u/m x {icon_m:.2f} m -> icon size {world_sz:.1f} units.")

    def _ensure_ha_panel_then(self, view: FloorCanvasView, action_label: str, callback) -> None:
        """Ask the user where to place the Main HA Panel BEFORE running Auto-Place or Auto-Route!"""
        if any(d.symbol_key == "ha_panel" for d in view.floor.devices):
            callback()
            return

        msg = QMessageBox(self)
        msg.setWindowTitle("Place Main HA Panel First")
        msg.setText(
            f"No Main HA Panel (Automation Distribution Board) is placed on '{view.floor.name}' yet.\n\n"
            f"Where would you like to place the HA Panel before running {action_label}?"
        )
        btn_click = msg.addButton("Click on Plan to Place Panel", QMessageBox.ButtonRole.AcceptRole)
        btn_auto = msg.addButton("Auto-Place Panel (Inside Building)", QMessageBox.ButtonRole.ActionRole)
        btn_cancel = msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_click)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == btn_cancel:
            self._pending_ha_callback = None
            return
        if clicked == btn_click:
            self._pending_ha_callback = callback
            view.set_mode_place_ha_panel()
            return
        if clicked == btn_auto:
            occ = [(d.x, d.y) for d in view.floor.devices]
            view.floor.devices.append(_create_auto_ha_panel(view.floor, occ))
            view.rebuild_scene()
            callback()

    def on_ha_panel_placed(self, _ha_dev) -> None:
        cb = self._pending_ha_callback
        self._pending_ha_callback = None
        if cb is not None:
            cb()


    def on_add_floor_dialog(self) -> None:
        presets = ["Ground Floor", "First Floor", "Second Floor", "Roof Floor", "Basement"]
        default = presets[len(self.floor_order)] if len(self.floor_order) < len(presets) else f"Floor {len(self.floor_order) + 1}"
        name, ok = QInputDialog.getText(self, "Add Floor", "Floor name:", text=default)
        if ok and name.strip():
            self.add_floor_tab(name.strip())
            self.refresh_bom_table()

    def on_rename_floor(self) -> None:
        view = self.active_view()
        if not view:
            return
        name, ok = QInputDialog.getText(self, "Rename Floor", "New floor name:", text=view.floor.name)
        if ok and name.strip():
            view.floor.name = name.strip()
            view.floor.drawing_title = f"{view.floor.name} - Automation System"
            self.floor_tabs.setTabText(self.floor_tabs.currentIndex(), view.floor.name)
            self.txt_drg_title.setText(view.floor.drawing_title)
            self._sync_survey_floor_dropdown_to_active_tab()
            self.refresh_survey_table()

    def on_delete_floor(self) -> None:
        if self.floor_tabs.count() <= 1:
            QMessageBox.information(self, "Cannot Delete", "At least one floor tab must remain.")
            return
        view = self.active_view()
        if not view:
            return
        reply = QMessageBox.question(self, "Delete Floor", f"Delete floor '{view.floor.name}' and its placements?")
        if reply != QMessageBox.StandardButton.Yes:
            return
        idx = self.floor_tabs.currentIndex()
        fid = view.floor.floor_id
        self.floor_tabs.removeTab(idx)
        self.floor_views.pop(fid, None)
        if fid in self.floor_order:
            self.floor_order.remove(fid)
        self.refresh_bom_table()

    def on_select_mode(self) -> None:
        v = self.active_view()
        if v:
            v.set_mode_select()

    def on_fit_view(self) -> None:
        v = self.active_view()
        if v:
            v.fit_plan(ignore_exclusions=True)

    # ------------------------------------------------------------------ BOM & Placement
    def _placed_counts(self) -> tuple[Dict[str, int], Dict[str, int]]:
        active = self.active_view()
        on_floor: Dict[str, int] = {}
        all_floors: Dict[str, int] = {}
        for _fid, v in self.floor_views.items():
            for d in v.floor.devices:
                key = d.quote_item_id or f"sym:{d.symbol_key}"
                all_floors[key] = all_floors.get(key, 0) + 1
                if active is v:
                    on_floor[key] = on_floor.get(key, 0) + 1
        return on_floor, all_floors

    def refresh_bom_table(self) -> None:
        self.tbl_bom.blockSignals(True)
        self.tbl_bom.setRowCount(0)
        on_floor, all_floors = self._placed_counts()

        for row_idx, item in enumerate(self.quote_items):
            self.tbl_bom.insertRow(row_idx)

            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk.setCheckState(Qt.CheckState.Checked if item.included else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, item.item_id)
            self.tbl_bom.setItem(row_idx, 0, chk)

            lbl_text = item.short_label + (" [OPT]" if item.optional_flag else "")
            lbl_it = QTableWidgetItem(lbl_text)
            lbl_it.setFlags(lbl_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_bom.setItem(row_idx, 1, lbl_it)

            mod_it = QTableWidgetItem(item.model_number)
            mod_it.setFlags(mod_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_bom.setItem(row_idx, 2, mod_it)

            qty_it = QTableWidgetItem(str(item.quantity))
            qty_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_bom.setItem(row_idx, 3, qty_it)

            fl_cnt = on_floor.get(item.item_id, 0)
            tot_cnt = all_floors.get(item.item_id, 0)
            rem = item.quantity - tot_cnt

            fl_it = QTableWidgetItem(str(fl_cnt))
            fl_it.setFlags(fl_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            fl_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_bom.setItem(row_idx, 4, fl_it)

            rem_it = QTableWidgetItem(str(rem))
            rem_it.setFlags(rem_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            rem_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if rem == 0 and item.included:
                rem_it.setForeground(QColor("#22C55E"))
            elif rem < 0:
                rem_it.setForeground(QColor("#EF4444"))
            elif tot_cnt > 0:
                rem_it.setForeground(QColor("#FACC15"))
            self.tbl_bom.setItem(row_idx, 5, rem_it)

        self.tbl_bom.blockSignals(False)

    def on_bom_row_clicked(self, row: int, col: int) -> None:
        if row < 0 or row >= len(self.quote_items) or col in (0, 3):
            return
        item = self.quote_items[row]
        if not item.included:
            item.included = True
            self.refresh_bom_table()
        view = self.active_view()
        if not view:
            return
        view.set_mode_place_device({
            "symbol_key": item.symbol_key,
            "label": item.short_label,
            "model_number": item.model_number,
            "quote_item_id": item.item_id,
        })

    def on_bom_item_changed(self, table_item: QTableWidgetItem) -> None:
        row = table_item.row()
        col = table_item.column()
        if row < 0 or row >= len(self.quote_items):
            return
        qitem = self.quote_items[row]
        if col == 0:
            qitem.included = table_item.checkState() == Qt.CheckState.Checked
        elif col == 3:
            try:
                qitem.quantity = max(0, int(table_item.text()))
            except ValueError:
                pass
            self.refresh_bom_table()

    def on_add_manual_bom_item(self) -> None:
        keys = list(SYMBOL_CATALOG.keys())
        labels = [f"{SYMBOL_CATALOG[k].display_name} ({SYMBOL_CATALOG[k].default_model})" for k in keys]
        choice, ok = QInputDialog.getItem(self, "Add Component to BOM", "Select component:", labels, 0, False)
        if not ok:
            return
        idx = labels.index(choice)
        skey = keys[idx]
        spec = SYMBOL_CATALOG[skey]
        qty, ok2 = QInputDialog.getInt(self, "Quantity", f"Total quoted quantity for {spec.display_name}:", 1, 1, 999)
        if not ok2:
            return
        self.quote_items.append(
            QuoteItem(
                item_id=new_id("qi"),
                sn="MAN",
                section="Manual",
                description=spec.display_name,
                model_number=spec.default_model,
                quantity=qty,
                symbol_key=skey,
                category=spec.category,
                included=True,
                short_label=spec.display_name,
            )
        )
        self.refresh_bom_table()

    def activate_utility_symbol(self, symbol_key: str) -> None:
        view = self.active_view()
        if not view:
            return
        spec = SYMBOL_CATALOG[symbol_key]
        view.set_mode_place_device({
            "symbol_key": symbol_key,
            "label": spec.display_name,
            "model_number": spec.default_model,
            "quote_item_id": "",
        })

    def on_draw_cable(self, cable_type: str) -> None:
        v = self.active_view()
        if v:
            v.set_mode_draw_cable(cable_type)

    def on_place_callout(self) -> None:
        v = self.active_view()
        if v:
            v.set_mode_place_callout(self.cmb_callout.currentText().strip())

    # ------------------------------------------------------------------ Layers, Overlays & Sync
    def on_active_floor_changed(self, _index: int) -> None:
        view = self.active_view()
        if not view:
            return
        self._sync_size_boxes(view.floor.symbol_scale_world)
        self._sync_scale_ui_for_view(view)
        self.txt_drg_title.blockSignals(True)
        self.txt_drg_title.setText(view.floor.drawing_title)
        self.txt_drg_title.blockSignals(False)
        self.refresh_layer_list()
        self.refresh_detect_stats()
        self.refresh_bom_table()
        self.refresh_notes_box()
        self.on_canvas_selection_changed()
        self._sync_survey_floor_dropdown_to_active_tab()
        self.refresh_survey_table()

    def on_canvas_state_changed(self) -> None:
        self.refresh_bom_table()
        self.refresh_notes_box()
        self.refresh_detect_stats()

    def refresh_layer_list(self) -> None:
        self.lst_layers.blockSignals(True)
        self.lst_layers.clear()
        view = self.active_view()
        if view and view.plan:
            hidden = set(view.floor.hidden_layers)
            for lyr in view.plan.layers:
                it = QListWidgetItem(lyr)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked if lyr in hidden else Qt.CheckState.Checked)
                self.lst_layers.addItem(it)
        self.lst_layers.blockSignals(False)
        self.on_filter_layers(self.txt_layer_filter.text())

    def on_filter_layers(self, text: str) -> None:
        q = text.strip().lower()
        for i in range(self.lst_layers.count()):
            it = self.lst_layers.item(i)
            it.setHidden(bool(q) and (q not in it.text().lower()))

    def on_layer_item_changed(self, item: QListWidgetItem) -> None:
        view = self.active_view()
        if view:
            view.set_layer_visible(item.text(), item.checkState() == Qt.CheckState.Checked)

    def set_all_layers_visible(self, visible: bool) -> None:
        self.lst_layers.blockSignals(True)
        view = self.active_view()
        affected = 0
        for i in range(self.lst_layers.count()):
            it = self.lst_layers.item(i)
            if it.isHidden():
                continue
            it.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
            if view:
                view.set_layer_visible(it.text(), visible)
            affected += 1
        self.lst_layers.blockSignals(False)
        self.lbl_status.setText(f"{'Shown' if visible else 'Hidden'} {affected} CAD layer(s).")

    def on_invert_layers(self) -> None:
        self.lst_layers.blockSignals(True)
        view = self.active_view()
        for i in range(self.lst_layers.count()):
            it = self.lst_layers.item(i)
            if it.isHidden():
                continue
            new_vis = it.checkState() != Qt.CheckState.Checked
            it.setCheckState(Qt.CheckState.Checked if new_vis else Qt.CheckState.Unchecked)
            if view:
                view.set_layer_visible(it.text(), new_vis)
        self.lst_layers.blockSignals(False)

    def on_hide_clutter_layers(self) -> None:
        clutter_tokens = ("hatch", "dim", "furn", "grid", "axis", "defpoint", "text_dim", "tile", "pattern")
        view = self.active_view()
        self.lst_layers.blockSignals(True)
        for i in range(self.lst_layers.count()):
            it = self.lst_layers.item(i)
            low = it.text().lower()
            if any(tok in low for tok in clutter_tokens):
                it.setCheckState(Qt.CheckState.Unchecked)
                if view:
                    view.set_layer_visible(it.text(), False)
        self.lst_layers.blockSignals(False)

    def on_overlay_toggled(self) -> None:
        sr = self.chk_show_rooms.isChecked()
        sd = self.chk_show_doors.isChecked()
        se = self.chk_show_exclusions.isChecked()
        sw = self.chk_show_walls.isChecked()
        so = self.chk_show_outer.isChecked()
        for btn, val in (
            (self.btn_tb_rooms, sr),
            (self.btn_tb_doors, sd),
            (self.btn_tb_walls, sw),
            (self.btn_tb_outer, so),
        ):
            btn.blockSignals(True)
            btn.setChecked(val)
            btn.blockSignals(False)
        for v in self.floor_views.values():
            v.refresh_overlays(sr, sd, se, sw, so)

    def on_snap_toggled(self) -> None:
        sn = self.chk_snap_doors.isChecked()
        for v in self.floor_views.values():
            v.snap_to_doors = sn

    def refresh_detect_stats(self) -> None:
        view = self.active_view()
        if view:
            s_cnt = sum(1 for d in view.floor.doors if d.door_type == "single")
            d_cnt = sum(1 for d in view.floor.doors if d.door_type == "double")
            m_cnt = sum(1 for r in view.floor.rooms if r.source == "manual")
            ow_cnt = sum(1 for w in view.floor.walls if w.is_outer)
            iw_cnt = len(view.floor.walls) - ow_cnt
            self.lbl_detect_stats.setText(
                f"Rooms: {len(view.floor.rooms)} ({m_cnt}M) | Doors: {len(view.floor.doors)} ({s_cnt}S,{d_cnt}D) | "
                f"Walls: {len(view.floor.walls)} ({ow_cnt} Out, {iw_cnt} In) | Excl: {len(view.floor.exclusions)}"
            )

    # ------------------------------------------------------------------ Right Panel & Notes
    def on_symbol_prefs_changed(self) -> None:
        self.meta.prefer_asset_icons = self.cmb_sym_mode.currentIndex() == 0
        self.meta.assets_dir = self.txt_assets_dir.text().strip()
        view = self.active_view()
        if view:
            view.update_symbol_preferences(view.floor.symbol_scale_world, self.meta.assets_dir, self.meta.prefer_asset_icons)

    def on_pick_assets_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Component Symbol Assets Folder", self.txt_assets_dir.text())
        if d:
            self.txt_assets_dir.setText(d)
            self.on_symbol_prefs_changed()

    def on_pick_oda_exe(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select ODAFileConverter Executable", "", "Executable (*.exe);;All Files (*)")
        if p:
            self.txt_oda_path.setText(p)
            self.meta.oda_converter_path = p

    def on_pick_logo(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Select Company Logo", "", "Images (*.png *.jpg *.jpeg)")
        if p:
            self.txt_logo.setText(p)
            self.meta.logo_path = p

    def on_metadata_edited(self) -> None:
        self.meta.project_name = self.txt_project.text().strip()
        self.meta.project_manager = self.txt_pm.text().strip()
        self.meta.drawn_by = self.txt_drawn_by.text().strip()
        self.meta.date_str = self.txt_date.text().strip()
        self.meta.quotation_number = self.txt_quote_no.text().strip()
        v = self.active_view()
        if v:
            v.floor.drawing_title = self.txt_drg_title.text().strip()

    def refresh_notes_box(self) -> None:
        view = self.active_view()
        if not view:
            return
        notes = compute_auto_notes(view.floor)
        self._suppress_notes_sync = True
        self.txt_notes.setPlainText("\n".join(notes))
        self._suppress_notes_sync = False

    def on_notes_edited(self) -> None:
        if self._suppress_notes_sync:
            return
        view = self.active_view()
        if view:
            lines = [ln.strip() for ln in self.txt_notes.toPlainText().splitlines() if ln.strip()]
            view.floor.general_notes_override = lines

    def on_reset_auto_notes(self) -> None:
        view = self.active_view()
        if view:
            view.floor.general_notes_override = None
            self.refresh_notes_box()

    # ------------------------------------------------------------------ Save / Load & PDF Export
    def on_save_project(self) -> None:
        default_name = f"Arc_{self.meta.quotation_number or 'Project'}.arcmap"
        path, _ = QFileDialog.getSaveFileName(self, "Save Arc CAD Project", default_name, "Arc Map (*.arcmap);;Legacy Map (*.ngmap)")
        if not path:
            return
        payload = {
            "version": "2.5.0",
            "metadata": self.meta.__dict__,
            "quote_items": [q.to_dict() for q in self.quote_items],
            "survey_data": self.survey_data.to_dict() if self.survey_data else None,
            "floors": [self.floor_views[fid].floor.to_dict() for fid in self.floor_order if fid in self.floor_views],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        self.lbl_status.setText(f"Saved project to {path}")

    def on_open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open Arc CAD Project", "", "Arc / Legacy Map (*.arcmap *.ngmap)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            QMessageBox.critical(self, "Open Project Error", str(exc))
            return

        md = data.get("metadata", {})
        for k, val in md.items():
            if hasattr(self.meta, k):
                setattr(self.meta, k, val)
        self.txt_project.setText(self.meta.project_name)
        self.txt_pm.setText(self.meta.project_manager)
        self.txt_drawn_by.setText(self.meta.drawn_by)
        self.txt_date.setText(self.meta.date_str)
        self.txt_quote_no.setText(self.meta.quotation_number)
        self.txt_logo.setText(self.meta.logo_path)
        self.txt_assets_dir.setText(self.meta.assets_dir)
        self.txt_oda_path.setText(self.meta.oda_converter_path)

        self.quote_items = [QuoteItem.from_dict(q) for q in data.get("quote_items", [])]
        self.survey_data = SurveySheetData.from_dict(data["survey_data"]) if data.get("survey_data") else None

        self.floor_tabs.clear()
        self.floor_views.clear()
        self.floor_order.clear()

        for fdata in data.get("floors", []):
            fs = FloorSheet.from_dict(fdata)
            view = self.add_floor_tab(fs.name, floor_sheet=fs)
            if fs.source_path and os.path.isfile(fs.source_path):
                self._load_plan_into_view(view, fs.source_path, run_detect=False)
            else:
                view.rebuild_scene()
                view.fit_plan()

        self.refresh_bom_table()
        self.refresh_survey_ui()
        self.refresh_notes_box()
        self.lbl_status.setText(f"Loaded project: {os.path.basename(path)}")

    def on_export_active_pdf(self) -> None:
        view = self.active_view()
        if not view:
            return
        safe_proj = (self.meta.project_name or "Arc").replace(" ", "_")
        safe_fl = view.floor.name.replace(" ", "_")
        default_fn = f"Arc_{datetime.now().strftime('%Y%m%d')}-{safe_proj}-{safe_fl}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Export Floor PDF", default_fn, "PDF Files (*.pdf)")
        if not path:
            return
        try:
            export_floors_to_pdf(path, [(view.floor, view.plan)], self.meta, page_size_name=self.cmb_page_size.currentText(), hide_dimensions=self.chk_hide_dims.isChecked())
            QMessageBox.information(self, "Export Complete", f"Vector PDF exported successfully:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", str(exc))

    def on_export_all_pdf(self) -> None:
        pairs = [(self.floor_views[fid].floor, self.floor_views[fid].plan) for fid in self.floor_order if fid in self.floor_views]
        if not pairs:
            return
        safe_proj = (self.meta.project_name or "Arc").replace(" ", "_")
        default_fn = f"Arc_{datetime.now().strftime('%Y%m%d')}-{safe_proj}-AllFloors.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Export All Floors PDF", default_fn, "PDF Files (*.pdf)")
        if not path:
            return
        try:
            export_floors_to_pdf(path, pairs, self.meta, page_size_name=self.cmb_page_size.currentText(), hide_dimensions=self.chk_hide_dims.isChecked())
            QMessageBox.information(self, "Export Complete", f"Exported {len(pairs)} floor sheets to:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", str(exc))

    def on_open_3d_preview(self) -> None:
        """Export an interactive 3D white-wall preview HTML and open it in the default browser."""
        import tempfile
        import webbrowser
        from pathlib import Path
        from preview_3d import export_3d_preview_html

        view = self.active_view()
        if not view:
            return
        if not view.floor.walls and view.plan:
            walls, outer_poly = detect_walls_and_outer_envelope(
                view.plan,
                doors=view.floor.doors,
                min_thickness_override=self.spn_wall_tmin.value(),
                max_thickness_override=self.spn_wall_tmax.value(),
                hidden_layers=view.floor.hidden_layers,
                exclusions=view.floor.exclusions,
            )
            view.floor.walls = walls
            view.floor.outer_wall_polygon = outer_poly
            view.rebuild_scene()

        safe_proj = (self.meta.project_name or "Arc").replace(" ", "_")
        safe_fl = view.floor.name.replace(" ", "_")
        out_path = os.path.join(tempfile.gettempdir(), f"Arc_{safe_proj}_{safe_fl}_3D.html")
        try:
            export_3d_preview_html(
                view.floor,
                out_path,
                project_name=self.meta.project_name or "Arc",
                wall_height_m=3.0,
                theme_mode=self.theme_mode,
            )
            webbrowser.open(Path(out_path).as_uri())
            self.lbl_status.setText(
                f"Opened 3D White-Wall Preview: {out_path} ({len(view.floor.walls)} walls, {len(view.floor.rooms)} zones)."
            )
        except Exception as exc:
            QMessageBox.critical(self, "3D Preview Error", str(exc))

    def on_open_3d_gallery(self) -> None:
        """Export the standalone 3D Component Gallery HTML showroom and open it in the browser."""
        import tempfile
        import webbrowser
        from pathlib import Path
        from preview_3d import export_3d_gallery_html

        out_path = os.path.join(tempfile.gettempdir(), "Arc_3D_Component_Gallery.html")
        try:
            export_3d_gallery_html(
                out_path,
                project_name=self.meta.project_name or "Arc",
                theme_mode=self.theme_mode,
            )
            webbrowser.open(Path(out_path).as_uri())
            self.lbl_status.setText(f"Opened 3D Component Gallery: {out_path}")
        except Exception as exc:
            QMessageBox.critical(self, "3D Gallery Error", str(exc))

    def on_export_all_glb(self) -> None:
        """Export all 41 3D smart-home component shapes as standalone glTF 2.0 (.glb) assets."""
        from components_3d import export_all_components_glb

        out_dir = QFileDialog.getExistingDirectory(self, "Select Output Folder for .glb 3D Assets")
        if not out_dir:
            return
        try:
            paths = export_all_components_glb(out_dir)
            QMessageBox.information(
                self,
                "3D Assets Exported",
                f"Exported {len(paths)} glTF 2.0 (.glb) component models to:\n{out_dir}",
            )
            self.lbl_status.setText(f"Exported {len(paths)} .glb models to {out_dir}.")
        except Exception as exc:
            QMessageBox.critical(self, "glTF Export Error", str(exc))

    def on_rotate_selected(self, step_deg: float = 45.0) -> None:
        view = self.active_view()
        if view and view.rotate_selected_items(step_deg):
            self.lbl_status.setText(f"Rotated selected item(s) by {step_deg:.0f} deg.")

    def on_delete_selected(self) -> None:
        view = self.active_view()
        if view:
            view.delete_selected()

    def on_open_key_mapping_dialog(self) -> None:
        dlg = KeyMappingDialog(self.keymap, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.keymap = dlg.result_keymap()
            saved_path = save_keymap(self.keymap)
            self._refresh_shortcut_labels()
            self.lbl_status.setText(f"Saved custom keyboard shortcuts to {saved_path}.")

    def on_about_dialog(self) -> None:
        QMessageBox.information(
            self,
            "About Arc CAD Automation Mapper",
            "Arc CAD Automation Mapper v2.5.0\n"
            "ArcRobotics Smart-Home & KNX CAD Automation Pipeline\n\n"
            "Supports Quotation PDFs, Survey Sheets, PDF/DXF/DWG floor plans,\n"
            "vector A3/A4 PDF export, 3D white-wall preview, 3D Component Gallery,\n"
            "glTF 2.0 (.glb) export, and customizable keyboard shortcuts.\n\n"
            "Customize shortcuts anytime via Edit -> Keyboard Shortcuts / Key Mapping...",
        )

    def _is_text_input_focused(self) -> bool:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QTextEdit, QAbstractSpinBox)):
            return True
        if isinstance(fw, QComboBox) and fw.isEditable():
            return True
        return False

    def _event_to_key_sequence(self, event: QKeyEvent) -> str:
        key = event.key()
        if key in (
            Qt.Key.Key_unknown,
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
        ):
            return ""
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        meta = bool(mods & Qt.KeyboardModifier.MetaModifier)

        special = {
            Qt.Key.Key_Delete: "Del",
            Qt.Key.Key_Backspace: "Backspace",
            Qt.Key.Key_Escape: "Esc",
            Qt.Key.Key_Return: "Enter",
            Qt.Key.Key_Enter: "Enter",
            Qt.Key.Key_Plus: "+",
            Qt.Key.Key_Minus: "-",
            Qt.Key.Key_Equal: "=",
            Qt.Key.Key_Underscore: "_",
            Qt.Key.Key_BracketLeft: "[",
            Qt.Key.Key_BracketRight: "]",
        }
        if key in special:
            key_str = special[key]
            # Avoid Shift++ / Shift+_ since '+' and '_' are already shifted symbols on US keyboards
            if key_str in ("+", "_", "=", "-", "[", "]") and not ctrl and not alt and not meta:
                return normalize_key_sequence(key_str)
        else:
            key_str = QKeySequence(key).toString(QKeySequence.SequenceFormat.PortableText)
        if not key_str:
            return ""

        parts: List[str] = []
        if ctrl:
            parts.append("Ctrl")
        if alt:
            parts.append("Alt")
        if shift:
            parts.append("Shift")
        if meta:
            parts.append("Meta")
        parts.append(key_str)
        return normalize_key_sequence("+".join(parts))

    def _execute_action(self, action_id: str) -> bool:
        if action_id == "draw_room_rect":
            self.on_draw_room_rect_mode()
        elif action_id == "draw_room_poly":
            self.on_draw_room_poly_mode()
        elif action_id == "draw_exclusion":
            self.on_draw_exclusion_mode()
        elif action_id == "select_mode":
            self.on_select_mode()
        elif action_id == "rotate_selected":
            self.on_rotate_selected(45.0)
        elif action_id == "rotate_selected_fine":
            self.on_rotate_selected(15.0)
        elif action_id == "scale_up":
            self.nudge_symbol_size(1.15)
        elif action_id == "scale_down":
            self.nudge_symbol_size(1.0 / 1.15)
        elif action_id == "delete_selected":
            self.on_delete_selected()
        elif action_id == "fit_view":
            self.on_fit_view()
        elif action_id == "toggle_hide_dims":
            self.btn_tb_hide_dims.toggle()
        elif action_id == "run_detect":
            self.on_run_detectors()
        elif action_id == "open_3d_view":
            self.on_open_3d_preview()
        elif action_id == "open_3d_gallery":
            self.on_open_3d_gallery()
        elif action_id == "auto_place":
            self.on_auto_place()
        elif action_id == "auto_route":
            self.on_auto_route_cables()
        elif action_id == "save_project":
            self.on_save_project()
        elif action_id == "open_project":
            self.on_open_project()
        elif action_id == "export_pdf":
            self.on_export_active_pdf()
        else:
            return False
        return True

    def _dispatch_key_event(self, event: QKeyEvent) -> bool:
        if self._is_text_input_focused():
            return False
        if event.key() == Qt.Key.Key_Escape:
            self.on_select_mode()
            return True
        seq = self._event_to_key_sequence(event)
        action_id = match_action(self.keymap, seq)
        if action_id:
            return self._execute_action(action_id)
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._dispatch_key_event(event):
            return
        super().keyPressEvent(event)


# Backwards-compatibility alias
NexGenCadMapperWindow = ArcCadMapperWindow
