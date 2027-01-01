"""Interactive PyQt6 QGraphicsView CAD Studio (v1.4).

New in v1.4:
- Room Highlighting Tools: Draw Room Boundary via Rectangle (MODE_DRAW_ROOM_RECT) OR Multi-Point Lines/Polygon
  (MODE_DRAW_ROOM_POLY) with live preview, start-vertex snap ring, and Name/Category prompt.
- Live Routing Follow on Drag (`follow_routing_on_drag`): Dragging any routed device (or HA Panel) smoothly
  updates linked KNX Bus Loop, Parallel Auxiliary Loop, Direct Screen Home-Runs, snapped manual cables, and
  attached callout leader lines in place without scene flicker.
"""
from __future__ import annotations
import os
import math
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QPointF, QRectF, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
    QMouseEvent,
    QKeyEvent,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QInputDialog,
    QLabel,
    QVBoxLayout,
)

try:
    from PyQt6.QtSvg import QSvgRenderer
    HAS_QTSVG = True
except ImportError:
    HAS_QTSVG = False

from models import (
    CableRun,
    CalloutNote,
    DoorMarker,
    ExclusionZone,
    FloorSheet,
    PlacedDevice,
    RoomZone,
    WallSegment,
    new_id,
)
from cad_loader import LoadedPlan
from detectors import find_nearest_room
from survey_parser import classify_survey_room_category
from survey_placer import build_zone_choices
from auto_router import recompute_all_auto_cables, update_cables_for_moved_device
from symbols import CABLE_CATALOG, SYMBOL_CATALOG, find_asset_file, hex_to_rgb255


STANDARD_ROOM_PRESETS: List[str] = [
    "Master Bedroom",
    "Bedroom 1",
    "Bedroom 2",
    "Bedroom 3",
    "Reception",
    "Living Room",
    "Dining Room",
    "Kitchen",
    "Bathroom 1",
    "Guest Bathroom",
    "Master Bathroom",
    "Corridor",
    "Lobby",
    "Entrance",
    "Dressing",
    "Office",
    "Terrace",
    "Laundry",
    "Stairs",
]

ROOM_CATEGORIES: List[str] = [
    "master_bedroom",
    "bedroom",
    "reception",
    "living",
    "dining",
    "kitchen",
    "bathroom",
    "corridor",
    "entrance",
    "dressing",
    "office",
    "balcony",
    "utility",
    "circulation",
    "other",
]


class RoomNameDialog(QDialog):
    """Dialog for naming a highlighted room zone.

    When a Survey Sheet is loaded (`extra_suggestions` is non-empty), the dropdown is
    strictly locked to the finite list of zones from the active Survey Sheet floor,
    marking already-assigned zones clearly. Otherwise falls back to editable presets.
    """

    def __init__(
        self,
        default_name: str = "",
        default_category: str = "",
        extra_suggestions: Optional[List[str]] = None,
        assigned_names: Optional[List[str]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Name Highlighted Room Zone")
        self.setMinimumWidth(380)

        self._survey_mode = bool(extra_suggestions and any(s.strip() for s in extra_suggestions))
        choices, default_idx = build_zone_choices(
            list(extra_suggestions or []),
            list(assigned_names or []),
            current_name=default_name,
        )

        lay = QVBoxLayout(self)
        self._all_assigned = False
        if self._survey_mode:
            total_cnt = len([s for s in (extra_suggestions or []) if s and s.strip()])
            rem_cnt = len(choices)
            assigned_cnt = max(0, total_cnt - rem_cnt)
            self._all_assigned = (rem_cnt == 0)
            note = QLabel(
                f"Survey Sheet Zones — {rem_cnt} remaining ({assigned_cnt}/{total_cnt} assigned)"
                if not self._all_assigned
                else "All Survey Sheet zones have been assigned. Delete a zone on the plan to free its name."
            )
            note.setWordWrap(True)
            note.setStyleSheet("font-weight: 600; color: #EB622E; padding-bottom: 4px;")
            lay.addWidget(note)

        form = QFormLayout()

        self.cmb_name = QComboBox()
        self.cmb_name.setEditable(not self._survey_mode)
        for idx, (display_label, raw_name, _is_assigned) in enumerate(choices):
            self.cmb_name.addItem(display_label)
            self.cmb_name.setItemData(idx, raw_name)

        if self._survey_mode:
            if self._all_assigned:
                self.cmb_name.setEnabled(False)
            elif 0 <= default_idx < self.cmb_name.count():
                self.cmb_name.setCurrentIndex(default_idx)
        else:
            if default_name:
                self.cmb_name.setCurrentText(default_name)
            elif self.cmb_name.count() > 0:
                self.cmb_name.setCurrentIndex(0)
            le = self.cmb_name.lineEdit()
            if le is not None:
                le.selectAll()
        form.addRow("Room Name:", self.cmb_name)

        self.cmb_cat = QComboBox()
        self.cmb_cat.addItems(ROOM_CATEGORIES)
        raw_cur = self._current_raw_name()
        init_cat = default_category or classify_survey_room_category(raw_cur)
        if init_cat in ROOM_CATEGORIES:
            self.cmb_cat.setCurrentText(init_cat)
        form.addRow("Room Category:", self.cmb_cat)

        lay.addLayout(form)

        # Auto-update category when selecting or typing room name
        self.cmb_name.currentIndexChanged.connect(lambda _i: self._auto_category(self._current_raw_name()))
        self.cmb_name.currentTextChanged.connect(lambda _t: self._auto_category(self._current_raw_name()))

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None and self._all_assigned:
            ok_btn.setEnabled(False)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _current_raw_name(self) -> str:
        if self._survey_mode:
            data = self.cmb_name.currentData()
            if data:
                return str(data).strip()
        txt = self.cmb_name.currentText().strip()
        return txt.replace("  [assigned]", "").strip()

    def _auto_category(self, txt: str) -> None:
        cat = classify_survey_room_category(txt)
        if cat in ROOM_CATEGORIES:
            self.cmb_cat.setCurrentText(cat)

    def result_values(self) -> Tuple[str, str]:
        return self._current_raw_name(), self.cmb_cat.currentText()


def _polygon_centroid(pts: List[Tuple[float, float]]) -> Tuple[float, float]:
    """Compute area-weighted centroid of a simple polygon (with vertex-average fallback)."""
    if not pts:
        return (0.0, 0.0)
    if len(pts) < 3:
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    area2 = 0.0
    cx = 0.0
    cy = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        area2 += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area2) < 1e-6:
        return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)
    return (cx / (3.0 * area2), cy / (3.0 * area2))


class DeviceGraphicsItem(QGraphicsItem):
    """Draggable, selectable, individually scalable device symbol with asset + vector fallback."""

    def __init__(
        self,
        device: PlacedDevice,
        world_size: float,
        assets_dir: str = "",
        prefer_assets: bool = True,
        on_moved: Optional[Callable[[PlacedDevice, float, float], None]] = None,
    ):
        super().__init__()
        self.device = device
        self.world_size = max(1.0, world_size)
        self.assets_dir = assets_dir
        self.prefer_assets = prefer_assets
        self._on_moved = on_moved

        self._pixmap: Optional[QPixmap] = None
        self._svg_renderer = None
        self._load_asset()

        self.setPos(device.x, -device.y)
        self.setRotation(-device.rotation)
        self.setZValue(30)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.refresh_tooltip()

    def refresh_tooltip(self) -> None:
        self.setToolTip(
            f"{self.device.label} ({self.device.model_number})\n"
            f"Room: {self.device.room_name or 'Unassigned'} | Scale: {self.device.scale:.2f}x"
        )

    def _load_asset(self) -> None:
        self._pixmap = None
        self._svg_renderer = None
        if not self.prefer_assets:
            return
        path = find_asset_file(self.device.symbol_key, self.assets_dir)
        if not path:
            return
        if path.lower().endswith(".svg") and HAS_QTSVG:
            r = QSvgRenderer(path)
            if r.isValid():
                self._svg_renderer = r
        else:
            pm = QPixmap(path)
            if not pm.isNull():
                self._pixmap = pm

    def update_visual_prefs(self, world_size: float, assets_dir: str, prefer_assets: bool) -> None:
        self.prepareGeometryChange()
        self.world_size = max(1.0, world_size)
        self.assets_dir = assets_dir
        self.prefer_assets = prefer_assets
        self._load_asset()
        self.refresh_tooltip()
        self.update()

    def set_device_scale(self, new_scale: float) -> None:
        self.prepareGeometryChange()
        self.device.scale = max(0.10, min(10.0, float(new_scale)))
        self.refresh_tooltip()
        self.update()

    def boundingRect(self) -> QRectF:
        s = self.world_size * self.device.scale * 1.45
        return QRectF(-s * 0.5, -s * 0.5, s, s)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = self.world_size * self.device.scale
        half = size * 0.5

        if self.isSelected():
            sel_pen = QPen(QColor("#FACC15"), max(0.6, size * 0.07), Qt.PenStyle.DashLine)
            painter.setPen(sel_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(-half * 1.25, -half * 1.25, size * 1.25, size * 1.25))

        target = QRectF(-half, -half, size, size)
        if self._svg_renderer is not None:
            self._svg_renderer.render(painter, target)
            return
        if self._pixmap is not None:
            painter.drawPixmap(target.toRect(), self._pixmap)
            return

        spec = SYMBOL_CATALOG.get(self.device.symbol_key, SYMBOL_CATALOG["generic_device"])
        stroke = QColor(*hex_to_rgb255(spec.stroke_hex))
        fill = QColor(*hex_to_rgb255(spec.fill_hex))
        lw = max(0.5, size * 0.06)
        painter.setPen(QPen(stroke, lw))
        painter.setBrush(QBrush(fill))

        font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        font.setPointSizeF(max(2.5, size * 0.28))
        painter.setFont(font)

        shape = spec.shape
        if shape == "screen_rect":
            painter.drawRoundedRect(QRectF(-half * 1.15, -half * 0.78, size * 1.15, size * 0.78), size * 0.12, size * 0.12)
            painter.fillRect(QRectF(-half * 0.92, -half * 0.56, size * 0.92, size * 0.56), QColor("#FFFFFF"))
            painter.setPen(stroke)
            painter.drawText(QRectF(-half, -half * 0.6, size, size * 0.6), Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape in ("keypad_4g", "keypad_2g", "display_sw"):
            painter.drawRoundedRect(QRectF(-half, -half, size, size), size * 0.1, size * 0.1)
            if shape == "keypad_4g":
                painter.drawLine(QPointF(0, -half), QPointF(0, half))
                painter.drawLine(QPointF(-half, 0), QPointF(half, 0))
            elif shape == "keypad_2g":
                painter.drawLine(QPointF(0, -half), QPointF(0, half))
            else:
                painter.fillRect(QRectF(-half * 0.75, -half * 0.72, size * 0.75, half * 0.72), QColor("#0F172A"))
                painter.drawLine(QPointF(0, 0), QPointF(0, half))
        elif shape == "ha_panel":
            rect = QRectF(-half * 1.25, -half * 0.85, size * 1.25, size * 0.85)
            painter.drawRect(rect)
            tri = QPolygonF([QPointF(-half * 1.25, half * 0.85), QPointF(half * 1.25, -half * 0.85), QPointF(half * 1.25, half * 0.85)])
            painter.setBrush(QBrush(QColor("#FFFFFF")))
            painter.drawPolygon(tri)
            painter.setPen(QColor("#111827"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "HA")
        elif shape in ("curtain_m", "shutter", "rollup"):
            if shape == "curtain_m":
                painter.drawEllipse(QPointF(0, 0), half * 0.85, half * 0.85)
                painter.drawLine(QPointF(-half * 1.35, 0), QPointF(-half * 0.85, 0))
                painter.drawLine(QPointF(half * 0.85, 0), QPointF(half * 1.35, 0))
                painter.setPen(QColor("#FFFFFF"))
            else:
                painter.drawRect(QRectF(-half * 1.05, -half * 0.72, size * 1.05, size * 0.72))
                painter.drawLine(QPointF(-half * 1.05, -half * 0.2), QPointF(half * 1.05, -half * 0.2))
                painter.drawLine(QPointF(-half * 1.05, half * 0.2), QPointF(half * 1.05, half * 0.2))
                painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape in ("ir_ac", "heating"):
            diamond = QPolygonF([QPointF(0, -half), QPointF(half, 0), QPointF(0, half), QPointF(-half, 0)])
            painter.drawPolygon(diamond)
            painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape == "wifi_ap":
            painter.drawEllipse(QPointF(0, 0), half * 0.92, half * 0.92)
            painter.setPen(QPen(QColor("#FFFFFF"), max(0.7, lw)))
            painter.drawArc(QRectF(-half * 0.6, -half * 0.6, size * 0.6, size * 0.6), 35 * 16, 110 * 16)
            painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, "AP")
        elif shape in ("valve", "water_valve"):
            bowtie = QPolygonF([
                QPointF(-half, -half * 0.65),
                QPointF(-half, half * 0.65),
                QPointF(half, -half * 0.65),
                QPointF(half, half * 0.65),
            ])
            painter.drawPolygon(bowtie)
            painter.setPen(stroke)
            painter.drawText(QRectF(-half, half * 0.55, size, half * 0.6), Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape == "cctv_dome":
            painter.drawEllipse(QPointF(0, 0), half * 0.92, half * 0.92)
            painter.setBrush(QBrush(QColor("#0F172A")))
            painter.drawEllipse(QPointF(0, 0), half * 0.42, half * 0.42)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(-half * 0.14, -half * 0.14), half * 0.11, half * 0.11)
        elif shape == "cctv_bullet":
            painter.drawRoundedRect(QRectF(-half * 1.05, -half * 0.48, size * 0.85, size * 0.48), size * 0.08, size * 0.08)
            lens = QPolygonF([
                QPointF(half * 0.55, -half * 0.35),
                QPointF(half * 1.05, -half * 0.62),
                QPointF(half * 1.05, half * 0.62),
                QPointF(half * 0.55, half * 0.35),
            ])
            painter.setBrush(QBrush(QColor("#0F172A")))
            painter.drawPolygon(lens)
        elif shape in ("nvr", "poe_switch", "network_rack"):
            if shape == "network_rack":
                rect = QRectF(-half * 1.25, -half * 0.9, size * 1.25, size * 0.9)
                painter.drawRect(rect)
                painter.setPen(QColor("#FFFFFF"))
                painter.drawLine(QPointF(-half * 1.05, -half * 0.3), QPointF(half * 1.05, -half * 0.3))
                painter.drawLine(QPointF(-half * 1.05, half * 0.3), QPointF(half * 1.05, half * 0.3))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "RACK")
            else:
                rect = QRectF(-half * 1.15, -half * 0.62, size * 1.15, size * 0.62)
                painter.drawRoundedRect(rect, size * 0.08, size * 0.08)
                painter.setPen(stroke)
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape == "intercom":
            painter.drawRoundedRect(QRectF(-half * 0.72, -half * 1.05, size * 0.72, size * 1.05), size * 0.12, size * 0.12)
            painter.setBrush(QBrush(QColor("#FFFFFF")))
            painter.drawEllipse(QPointF(0, -half * 0.35), half * 0.28, half * 0.28)
            painter.setPen(stroke)
            painter.drawText(QRectF(-half, 0, size, half), Qt.AlignmentFlag.AlignCenter, "IC")
        elif shape in ("pir", "presence", "flood", "gas", "smoke", "voice", "siren"):
            painter.drawEllipse(QPointF(0, 0), half * 0.92, half * 0.92)
            if shape in ("presence", "smoke"):
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(0, 0), half * 0.58, half * 0.58)
            painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape == "speaker":
            poly = QPolygonF([
                QPointF(-half * 0.8, -half * 0.45),
                QPointF(-half * 0.2, -half * 0.45),
                QPointF(half * 0.65, -half * 0.95),
                QPointF(half * 0.65, half * 0.95),
                QPointF(-half * 0.2, half * 0.45),
                QPointF(-half * 0.8, half * 0.45),
            ])
            painter.drawPolygon(poly)
        elif shape in ("amp", "amp_standalone", "cinema", "dry_contact", "door_sensor", "stairs"):
            painter.drawRect(QRectF(-half * 1.05, -half * 0.75, size * 1.05, size * 0.75))
            if shape == "amp_standalone":
                painter.fillRect(QRectF(-half * 0.72, -half * 0.5, size * 0.72, half * 0.42), QColor("#FFFFFF"))
            painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, spec.code)
        elif shape == "socket":
            painter.drawEllipse(QPointF(0, 0), half * 0.85, half * 0.85)
            painter.setBrush(QBrush(stroke))
            painter.drawEllipse(QPointF(-half * 0.3, 0), half * 0.13, half * 0.13)
            painter.drawEllipse(QPointF(half * 0.3, 0), half * 0.13, half * 0.13)
        elif shape == "door_lock":
            painter.drawRoundedRect(QRectF(-half * 0.75, -half * 0.75, size * 0.75, size * 0.75), size * 0.1, size * 0.1)
            painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, "DL")
        else:
            painter.drawRect(target)
            painter.setPen(stroke)
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, spec.code)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            p = value
            old_x, old_y = self.device.x, self.device.y
            self.device.x = float(p.x())
            self.device.y = float(-p.y())
            if self._on_moved:
                self._on_moved(self.device, old_x, old_y)
        return super().itemChange(change, value)


class HingePinItem(QGraphicsItem):
    """Fixed screen-pixel hinge indicator."""

    def __init__(self, door_id: str, label: str = "D"):
        super().__init__()
        self.door_id = door_id
        self.label = label
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setZValue(16)
        self.setData(1, door_id)
        self.setToolTip(f"Detected Door ({'Double' if label == 'DD' else 'Single'}) - Select & press Del to remove")

    def boundingRect(self) -> QRectF:
        return QRectF(-7, -7, 14, 14)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor("#22C55E") if self.isSelected() else QColor("#FACC15")
        painter.setPen(QPen(col, 1.5))
        painter.setBrush(QBrush(QColor(15, 23, 42, 210)))
        painter.drawEllipse(QPointF(0, 0), 5.0, 5.0)
        painter.setBrush(QBrush(col))
        painter.drawEllipse(QPointF(0, 0), 2.0, 2.0)



class CalloutGraphicsItem(QGraphicsSimpleTextItem):
    """Draggable, rotatable (R), and resizable (+ / - / [ / ]) Arabic/English callout item."""

    def __init__(self, note: CalloutNote, leader: Optional[QGraphicsLineItem] = None, on_changed=None):
        super().__init__(note.text)
        self.note = note
        self.leader = leader
        self._on_changed = on_changed
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setZValue(26)
        self.setData(0, note.note_id)
        self.setBrush(QBrush(QColor(note.color_hex)))
        self.apply_note_style()
        self.setPos(note.x, -note.y)
        self.setRotation(-note.rotation)
        self.setToolTip("Callout: Drag to move | R: Rotate 45° (Shift+R: 15°) | + / -: Resize | Del: Delete")

    def apply_note_style(self) -> None:
        f = QFont("Segoe UI", 8, QFont.Weight.Bold)
        f.setPointSizeF(max(2.0, min(500.0, float(self.note.font_size))))
        self.setFont(f)
        self.setRotation(-self.note.rotation)

    def rotate_by(self, delta_deg: float) -> None:
        self.note.rotation = (self.note.rotation + delta_deg) % 360.0
        self.setRotation(-self.note.rotation)
        if self._on_changed:
            self._on_changed()

    def scale_font(self, factor: float) -> None:
        self.note.font_size = max(2.0, min(500.0, float(self.note.font_size) * factor))
        self.apply_note_style()
        if self._on_changed:
            self._on_changed()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            p = value
            self.note.x = float(p.x())
            self.note.y = float(-p.y())
            if self.leader is not None and self.note.target_x is not None and self.note.target_y is not None:
                self.leader.setLine(p.x(), p.y(), self.note.target_x, -self.note.target_y)
        return super().itemChange(change, value)


class FloorCanvasView(QGraphicsView):
    """Zoomable, pannable PyQt6 CAD canvas for a single FloorSheet."""

    state_changed = pyqtSignal()
    selection_changed = pyqtSignal()
    cursor_moved = pyqtSignal(float, float)
    status_message = pyqtSignal(str)
    ha_panel_placed = pyqtSignal(object)
    scale_all_requested = pyqtSignal(float)

    MODE_SELECT = "select"
    MODE_PLACE_DEVICE = "place_device"
    MODE_DRAW_CABLE = "draw_cable"
    MODE_PLACE_CALLOUT = "place_callout"
    MODE_DRAW_EXCLUSION = "draw_exclusion"
    MODE_DRAW_ROOM_RECT = "draw_room_rect"
    MODE_DRAW_ROOM_POLY = "draw_room_poly"
    MODE_PLACE_HA_PANEL = "place_ha_panel"

    def __init__(self, floor: FloorSheet, parent=None):
        super().__init__(parent)
        self.floor = floor
        self.plan: Optional[LoadedPlan] = None
        self.scene_obj = QGraphicsScene(self)
        self.setScene(self.scene_obj)
        self.scene_obj.selectionChanged.connect(self.selection_changed.emit)

        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)

        self.mode = self.MODE_SELECT
        self.active_device_payload: Optional[Dict[str, str]] = None
        self.active_cable_type: str = "knx"
        self.active_callout_text: str = "كابل كات 6 من الراك"
        self.snap_to_doors: bool = True
        self.follow_routing_on_drag: bool = True
        self.auto_reorder_on_drag: bool = True
        self.show_rooms_overlay: bool = True
        self.show_doors_overlay: bool = True
        self.show_walls_overlay: bool = True
        self.show_outer_wall_overlay: bool = True
        self.show_exclusions_overlay: bool = True
        self.hide_dimensions: bool = False
        self.dark_canvas: bool = True
        self.assets_dir: str = ""
        self.prefer_assets: bool = True
        self.room_name_suggestions_provider: Optional[Callable[[], List[str]]] = None

        self._panning = False
        self._pan_start = QPointF()
        self._temp_cable_pts: List[Tuple[float, float]] = []
        self._temp_cable_item: Optional[QGraphicsPathItem] = None

        self._excl_dragging: bool = False
        self._excl_start_world: Optional[Tuple[float, float]] = None
        self._temp_excl_item: Optional[QGraphicsRectItem] = None

        self._room_rect_dragging: bool = False
        self._room_rect_start: Optional[Tuple[float, float]] = None
        self._temp_room_rect_item: Optional[QGraphicsRectItem] = None

        self._room_poly_pts: List[Tuple[float, float]] = []
        self._temp_room_poly_item: Optional[QGraphicsPathItem] = None
        self._temp_room_poly_preview: Optional[QGraphicsLineItem] = None
        self._temp_room_poly_start_dot: Optional[QGraphicsEllipseItem] = None

        self._layer_items: Dict[str, List[QGraphicsItem]] = {}
        self._dim_items: List[QGraphicsItem] = []
        self._room_items: List[QGraphicsItem] = []
        self._door_items: List[QGraphicsItem] = []
        self._wall_items: List[QGraphicsItem] = []
        self._outer_wall_items: List[QGraphicsItem] = []
        self._exclusion_items: List[QGraphicsItem] = []
        self._device_items: Dict[str, DeviceGraphicsItem] = {}
        self._cable_items: Dict[str, QGraphicsPathItem] = {}
        self._callout_items: Dict[str, List[QGraphicsItem]] = {}
        self._callout_leaders: Dict[str, QGraphicsLineItem] = {}
        self._underlay_item: Optional[QGraphicsPixmapItem] = None

        self.apply_canvas_theme(dark=True)

    def apply_canvas_theme(self, dark: bool) -> None:
        self.dark_canvas = dark
        bg = QColor("#0B1120") if dark else QColor("#F8FAFC")
        self.setBackgroundBrush(QBrush(bg))
        stroke_col = QColor("#94A3B8") if dark else QColor("#334155")
        pen = QPen(stroke_col, 0)
        pen.setCosmetic(True)
        for items in self._layer_items.values():
            for it in items:
                if isinstance(it, (QGraphicsLineItem, QGraphicsPathItem)):
                    it.setPen(pen)
                elif isinstance(it, QGraphicsSimpleTextItem):
                    it.setBrush(QBrush(QColor("#CBD5E1") if dark else QColor("#1E293B")))

    def set_plan(self, plan: Optional[LoadedPlan]) -> None:
        self.plan = plan
        if plan is not None:
            self.floor.bounds = plan.bounds
            xmin, ymin, xmax, ymax = plan.bounds
            span = max(xmax - xmin, ymax - ymin, 100.0)
            if self.floor.symbol_scale_world <= 0 or abs(self.floor.symbol_scale_world - 18.0) < 0.01:
                self.floor.symbol_scale_world = max(2.0, span * 0.022)
        self.rebuild_scene()
        self.fit_plan()

    def _clear_temp_drawings(self) -> None:
        for attr in ("_temp_cable_item", "_temp_excl_item", "_temp_room_rect_item", "_temp_room_poly_item", "_temp_room_poly_preview", "_temp_room_poly_start_dot"):
            it = getattr(self, attr, None)
            if it is not None:
                try:
                    self.scene_obj.removeItem(it)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._temp_cable_pts.clear()
        self._room_poly_pts.clear()
        self._excl_dragging = False
        self._excl_start_world = None
        self._room_rect_dragging = False
        self._room_rect_start = None

    def rebuild_scene(self) -> None:
        self.scene_obj.clear()
        self._layer_items.clear()
        self._dim_items.clear()
        self._room_items.clear()
        self._door_items.clear()
        self._wall_items.clear()
        self._outer_wall_items.clear()
        self._exclusion_items.clear()
        self._device_items.clear()
        self._cable_items.clear()
        self._callout_items.clear()
        self._callout_leaders.clear()
        self._underlay_item = None
        self._temp_cable_item = None
        self._temp_excl_item = None
        self._temp_room_rect_item = None
        self._temp_room_poly_item = None
        self._temp_room_poly_preview = None
        self._temp_room_poly_start_dot = None
        self._temp_cable_pts.clear()
        self._room_poly_pts.clear()

        if self.plan and self.plan.raster_png_path and os.path.isfile(self.plan.raster_png_path):
            pm = QPixmap(self.plan.raster_png_path)
            if not pm.isNull():
                xmin, ymin, xmax, ymax = self.plan.bounds
                item = self.scene_obj.addPixmap(pm)
                sx = (xmax - xmin) / max(1, pm.width())
                sy = (ymax - ymin) / max(1, pm.height())
                item.setPos(xmin, -ymax)
                item.setScale(min(sx, sy))
                item.setZValue(0)
                self._underlay_item = item

        stroke_col = QColor("#94A3B8") if self.dark_canvas else QColor("#334155")
        pen = QPen(stroke_col, 0)
        pen.setCosmetic(True)
        text_brush = QBrush(QColor("#CBD5E1") if self.dark_canvas else QColor("#1E293B"))
        hidden = set(self.floor.hidden_layers)

        if self.plan:
            layer_paths: Dict[str, QPainterPath] = {}
            dim_layer_paths: Dict[str, QPainterPath] = {}
            for seg in self.plan.segments:
                if seg.kind == "text" and seg.points and seg.text:
                    tx, ty = seg.points[0]
                    t_item = QGraphicsSimpleTextItem(seg.text)
                    f = QFont("Segoe UI")
                    f.setPointSizeF(max(3.0, min(14.0, seg.text_height * 0.7)))
                    t_item.setFont(f)
                    t_item.setBrush(text_brush)
                    t_item.setPos(tx, -ty)
                    t_item.setRotation(-seg.rotation)
                    t_item.setZValue(5)
                    t_item.setData(6, bool(seg.is_dimension))
                    t_item.setVisible((seg.layer not in hidden) and not (self.hide_dimensions and seg.is_dimension))
                    self.scene_obj.addItem(t_item)
                    self._layer_items.setdefault(seg.layer, []).append(t_item)
                    if seg.is_dimension:
                        self._dim_items.append(t_item)
                    continue

                target_map = dim_layer_paths if seg.is_dimension else layer_paths
                path = target_map.setdefault(seg.layer, QPainterPath())
                if seg.kind == "line" and len(seg.points) == 2:
                    (x0, y0), (x1, y1) = seg.points
                    path.moveTo(x0, -y0)
                    path.lineTo(x1, -y1)
                elif seg.kind == "polyline" and len(seg.points) >= 2:
                    path.moveTo(seg.points[0][0], -seg.points[0][1])
                    for px, py in seg.points[1:]:
                        path.lineTo(px, -py)
                elif seg.kind == "circle" and seg.center is not None:
                    cx, cy = seg.center
                    r = seg.radius
                    path.addEllipse(QRectF(cx - r, -cy - r, 2 * r, 2 * r))
                elif seg.kind == "arc" and seg.center is not None:
                    cx, cy = seg.center
                    r = seg.radius
                    sweep = (seg.end_angle - seg.start_angle) % 360.0
                    rect = QRectF(cx - r, -cy - r, 2 * r, 2 * r)
                    path.arcMoveTo(rect, seg.start_angle)
                    path.arcTo(rect, seg.start_angle, sweep)

            for layer, path in layer_paths.items():
                p_item = self.scene_obj.addPath(path, pen)
                p_item.setZValue(3)
                p_item.setData(6, False)
                p_item.setVisible(layer not in hidden)
                self._layer_items.setdefault(layer, []).append(p_item)

            for layer, path in dim_layer_paths.items():
                p_item = self.scene_obj.addPath(path, pen)
                p_item.setZValue(3)
                p_item.setData(6, True)
                p_item.setVisible((layer not in hidden) and (not self.hide_dimensions))
                self._layer_items.setdefault(layer, []).append(p_item)
                self._dim_items.append(p_item)

        self._draw_walls_overlay()
        self._draw_rooms_overlay()
        self._draw_doors_overlay()
        self._draw_exclusions_overlay()
        for cab in self.floor.cables:
            self._add_cable_graphics(cab)
        for dev in self.floor.devices:
            self._add_device_graphics(dev)
        for note in self.floor.callouts:
            self._add_callout_graphics(note)

    def _draw_rooms_overlay(self) -> None:
        for it in self._room_items:
            self.scene_obj.removeItem(it)
        self._room_items.clear()

        auto_pen = QPen(QColor("#38BDF8"), 1.2, Qt.PenStyle.DashLine)
        auto_pen.setCosmetic(True)
        auto_brush = QBrush(QColor(56, 189, 248, 26))

        manual_pen = QPen(QColor("#10B981"), 1.8, Qt.PenStyle.SolidLine)
        manual_pen.setCosmetic(True)
        manual_brush = QBrush(QColor(16, 185, 129, 36))

        span = max(self.floor.bounds[2] - self.floor.bounds[0], self.floor.bounds[3] - self.floor.bounds[1], 100.0)
        fsize = max(5.0, min(14.0, span * 0.011))

        for rm in self.floor.rooms:
            is_man = rm.source == "manual"
            pen = manual_pen if is_man else auto_pen
            brush = manual_brush if is_man else auto_brush
            tip = f"Room: {rm.name} ({rm.category}) [{'Manual' if is_man else 'Auto'}]\nDouble-click to rename | Del to remove"

            if rm.polygon and len(rm.polygon) >= 3:
                poly = QPolygonF([QPointF(px, -py) for px, py in rm.polygon])
                shape_item: QGraphicsItem = QGraphicsPolygonItem(poly)
                shape_item.setPen(pen)
                shape_item.setBrush(brush)
                shape_item.setZValue(12)
                shape_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
                shape_item.setData(2, rm.room_id)
                shape_item.setToolTip(tip)
                shape_item.setVisible(self.show_rooms_overlay)
                self.scene_obj.addItem(shape_item)
                self._room_items.append(shape_item)
            elif rm.bbox:
                x0, y0, x1, y1 = rm.bbox
                rect = QGraphicsRectItem(QRectF(x0, -y1, x1 - x0, y1 - y0))
                rect.setPen(pen)
                rect.setBrush(brush)
                rect.setZValue(12)
                rect.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
                rect.setData(2, rm.room_id)
                rect.setToolTip(tip)
                rect.setVisible(self.show_rooms_overlay)
                self.scene_obj.addItem(rect)
                self._room_items.append(rect)

            lbl = QGraphicsSimpleTextItem(f"[{rm.name}]")
            f = QFont("Segoe UI", 8, QFont.Weight.Bold)
            f.setPointSizeF(fsize)
            lbl.setFont(f)
            lbl.setBrush(QBrush(QColor("#34D399") if is_man else QColor("#38BDF8")))
            br = lbl.boundingRect()
            lbl.setPos(rm.x - br.width() * 0.5, -rm.y - br.height() * 0.5)
            lbl.setZValue(13)
            lbl.setVisible(self.show_rooms_overlay)
            self.scene_obj.addItem(lbl)
            self._room_items.append(lbl)

    def _draw_doors_overlay(self) -> None:
        for it in self._door_items:
            self.scene_obj.removeItem(it)
        self._door_items.clear()

        single_pen = QPen(QColor(250, 204, 21, 185), 1.4, Qt.PenStyle.DashLine)
        single_pen.setCosmetic(True)
        double_pen = QPen(QColor(52, 211, 153, 210), 1.6, Qt.PenStyle.DashLine)
        double_pen.setCosmetic(True)

        for dr in self.floor.doors:
            r = dr.radius
            pen = double_pen if dr.door_type == "double" else single_pen
            path = QPainterPath()
            rect = QRectF(dr.x - r, -dr.y - r, 2 * r, 2 * r)
            sweep = (dr.end_angle - dr.start_angle) % 360.0
            if sweep < 5.0:
                sweep = 90.0
            path.arcMoveTo(rect, dr.start_angle)
            path.arcTo(rect, dr.start_angle, sweep)

            if dr.leaf_end is not None:
                path.moveTo(dr.x, -dr.y)
                path.lineTo(dr.leaf_end[0], -dr.leaf_end[1])

            if dr.door_type == "double" and dr.second_hinge is not None:
                sx, sy = dr.second_hinge
                rect2 = QRectF(sx - r, -sy - r, 2 * r, 2 * r)
                sa2 = dr.second_start_angle if dr.second_start_angle is not None else 90.0
                ea2 = dr.second_end_angle if dr.second_end_angle is not None else 180.0
                sw2 = (ea2 - sa2) % 360.0
                if sw2 < 5.0:
                    sw2 = 90.0
                path.arcMoveTo(rect2, sa2)
                path.arcTo(rect2, sa2, sw2)

            p_item = self.scene_obj.addPath(path, pen)
            p_item.setZValue(14)
            p_item.setVisible(self.show_doors_overlay)
            self._door_items.append(p_item)

            pin = HingePinItem(dr.door_id, label="DD" if dr.door_type == "double" else "D")
            pin.setPos(dr.x, -dr.y)
            pin.setVisible(self.show_doors_overlay)
            self.scene_obj.addItem(pin)
            self._door_items.append(pin)

            if dr.door_type == "double" and dr.second_hinge is not None:
                pin2 = HingePinItem(dr.door_id, label="DD")
                pin2.setPos(dr.second_hinge[0], -dr.second_hinge[1])
                pin2.setVisible(self.show_doors_overlay)
                self.scene_obj.addItem(pin2)
                self._door_items.append(pin2)

    def _draw_exclusions_overlay(self) -> None:
        for it in self._exclusion_items:
            self.scene_obj.removeItem(it)
        self._exclusion_items.clear()

        pen = QPen(QColor("#EF4444"), 1.8, Qt.PenStyle.DashDotLine)
        pen.setCosmetic(True)
        brush = QBrush(QColor(239, 68, 68, 48), Qt.BrushStyle.BDiagPattern)
        span = max(self.floor.bounds[2] - self.floor.bounds[0], self.floor.bounds[3] - self.floor.bounds[1], 100.0)
        fsize = max(5.5, min(14.0, span * 0.011))

        for ez in self.floor.exclusions:
            x0, y0, x1, y1 = ez.normalized()
            rect = QGraphicsRectItem(QRectF(x0, -y1, max(1.0, x1 - x0), max(1.0, y1 - y0)))
            rect.setPen(pen)
            rect.setBrush(brush)
            rect.setZValue(18)
            rect.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
            rect.setData(3, ez.zone_id)
            rect.setToolTip(f"{ez.label} (Excluded from detection & PDF export) - Select & press Del to remove")
            rect.setVisible(self.show_exclusions_overlay)
            self.scene_obj.addItem(rect)
            self._exclusion_items.append(rect)

            lbl = QGraphicsSimpleTextItem("EXCLUDED")
            f = QFont("Segoe UI", 8, QFont.Weight.Bold)
            f.setPointSizeF(fsize)
            lbl.setFont(f)
            lbl.setBrush(QBrush(QColor("#F87171")))
            lbl.setPos(x0 + 2.0, -y1 + 2.0)
            lbl.setZValue(19)
            lbl.setVisible(self.show_exclusions_overlay)
            self.scene_obj.addItem(lbl)
            self._exclusion_items.append(lbl)

    def _draw_walls_overlay(self) -> None:
        """Render detected interior walls, complex outer walls, and exterior building envelope polygon."""
        for it in self._wall_items:
            self.scene_obj.removeItem(it)
        self._wall_items.clear()
        for it in self._outer_wall_items:
            self.scene_obj.removeItem(it)
        self._outer_wall_items.clear()

        inner_pen = QPen(QColor(167, 139, 250, 195), 2.2, Qt.PenStyle.SolidLine)
        inner_pen.setCosmetic(True)
        outer_seg_pen = QPen(QColor(249, 115, 22, 235), 3.2, Qt.PenStyle.SolidLine)
        outer_seg_pen.setCosmetic(True)

        for w in self.floor.walls:
            pen = outer_seg_pen if w.is_outer else inner_pen
            ln = self.scene_obj.addLine(w.x0, -w.y0, w.x1, -w.y1, pen)
            ln.setZValue(11 if w.is_outer else 10)
            ln.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
            ln.setData(4, w.wall_id)
            kind_lbl = "Complex Outer Wall" if w.is_outer else "Interior Wall"
            ln.setToolTip(f"{kind_lbl} (t={w.thickness:.1f}, L={w.length:.1f}, layer={w.layer}) - Select & Del to remove")
            if w.is_outer:
                ln.setVisible(self.show_walls_overlay or self.show_outer_wall_overlay)
                self._outer_wall_items.append(ln)
            else:
                ln.setVisible(self.show_walls_overlay)
                self._wall_items.append(ln)

        if len(self.floor.outer_wall_polygon) >= 3:
            env_pen = QPen(QColor(244, 63, 94, 240), 2.6, Qt.PenStyle.DashDotLine)
            env_pen.setCosmetic(True)
            poly = QPolygonF([QPointF(px, -py) for px, py in self.floor.outer_wall_polygon])
            p_item = QGraphicsPolygonItem(poly)
            p_item.setPen(env_pen)
            p_item.setBrush(QBrush(QColor(244, 63, 94, 14)))
            p_item.setZValue(11.5)
            p_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
            p_item.setData(5, "outer_poly")
            p_item.setToolTip("Detected Complex Outer Wall Envelope (Villa/Apartment Perimeter) - Select & Del to remove")
            p_item.setVisible(self.show_outer_wall_overlay)
            self.scene_obj.addItem(p_item)
            self._outer_wall_items.append(p_item)

    def refresh_overlays(
        self,
        show_rooms: bool,
        show_doors: bool,
        show_exclusions: Optional[bool] = None,
        show_walls: Optional[bool] = None,
        show_outer_wall: Optional[bool] = None,
    ) -> None:
        self.show_rooms_overlay = show_rooms
        self.show_doors_overlay = show_doors
        if show_exclusions is not None:
            self.show_exclusions_overlay = show_exclusions
        if show_walls is not None:
            self.show_walls_overlay = show_walls
        if show_outer_wall is not None:
            self.show_outer_wall_overlay = show_outer_wall
        self._draw_walls_overlay()
        self._draw_rooms_overlay()
        self._draw_doors_overlay()
        self._draw_exclusions_overlay()

    def set_layer_visible(self, layer_name: str, visible: bool) -> None:
        if visible and layer_name in self.floor.hidden_layers:
            self.floor.hidden_layers.remove(layer_name)
        elif not visible and layer_name not in self.floor.hidden_layers:
            self.floor.hidden_layers.append(layer_name)
        for it in self._layer_items.get(layer_name, []):
            is_dim = bool(it.data(6))
            it.setVisible(visible and not (self.hide_dimensions and is_dim))

    def set_hide_dimensions(self, hide: bool) -> None:
        self.hide_dimensions = hide
        hidden = set(self.floor.hidden_layers)
        for lyr, items in self._layer_items.items():
            lyr_vis = lyr not in hidden
            for it in items:
                if bool(it.data(6)):
                    it.setVisible(lyr_vis and (not hide))

    def update_symbol_preferences(self, world_size: float, assets_dir: str, prefer_assets: bool) -> None:
        self.floor.symbol_scale_world = max(0.5, float(world_size))
        self.assets_dir = assets_dir
        self.prefer_assets = prefer_assets
        for item in self._device_items.values():
            item.update_visual_prefs(self.floor.symbol_scale_world, assets_dir, prefer_assets)

    def selected_device_items(self) -> List[DeviceGraphicsItem]:
        return [it for it in self.scene_obj.selectedItems() if isinstance(it, DeviceGraphicsItem)]

    def selected_room_ids(self) -> List[str]:
        out = []
        for it in self.scene_obj.selectedItems():
            if isinstance(it, (QGraphicsRectItem, QGraphicsPolygonItem)) and it.data(2):
                out.append(str(it.data(2)))
        return out

    def rename_room_by_id(self, room_id: str) -> bool:
        rm = next((r for r in self.floor.rooms if r.room_id == room_id), None)
        if not rm:
            return False
        sugg = self.room_name_suggestions_provider() if self.room_name_suggestions_provider else []
        assigned = [r.name for r in self.floor.rooms if r.source == "manual" and r.room_id != room_id]
        dlg = RoomNameDialog(
            default_name=rm.name,
            default_category=rm.category,
            extra_suggestions=sugg,
            assigned_names=assigned,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        name, cat = dlg.result_values()
        if not name:
            return False
        rm.name = name.upper() if name.isascii() else name
        rm.category = cat
        rm.source = "manual"
        self._draw_rooms_overlay()
        self.state_changed.emit()
        self.status_message.emit(f"Renamed room zone to '{rm.name}' ({rm.category}).")
        return True

    def selected_callout_items(self) -> List[CalloutGraphicsItem]:
        return [it for it in self.scene_obj.selectedItems() if isinstance(it, CalloutGraphicsItem)]

    def scale_selected_items(self, factor: float) -> bool:
        """Resize selected devices AND/OR selected callouts via + / - / [ / ]."""
        devs = self.selected_device_items()
        calls = self.selected_callout_items()
        if not devs and not calls:
            return False
        for it in devs:
            it.set_device_scale(it.device.scale * factor)
        for ci in calls:
            ci.scale_font(factor)
        self.state_changed.emit()
        self.selection_changed.emit()
        parts = []
        if devs:
            parts.append(f"{len(devs)} device(s) -> {devs[0].device.scale:.2f}x")
        if calls:
            parts.append(f"{len(calls)} callout(s) -> {calls[0].note.font_size:.1f}pt")
        self.status_message.emit("Resized " + " & ".join(parts))
        return True

    def scale_selected_devices(self, factor: float) -> bool:
        return self.scale_selected_items(factor)

    def set_selected_devices_scale(self, scale_val: float) -> bool:
        devs = self.selected_device_items()
        if not devs:
            return False
        for it in devs:
            it.set_device_scale(scale_val)
        self.state_changed.emit()
        return True

    def _build_cable_qpath(self, cab: CableRun) -> QPainterPath:
        path = QPainterPath()
        if len(cab.points) >= 2:
            path.moveTo(cab.points[0][0], -cab.points[0][1])
            for px, py in cab.points[1:]:
                path.lineTo(px, -py)
        return path

    def _on_device_moved(self, dev: PlacedDevice, old_x: float, old_y: float) -> None:
        dev.room_name = find_nearest_room(dev.x, dev.y, self.floor.rooms)
        d_item = self._device_items.get(dev.instance_id)
        if d_item:
            d_item.refresh_tooltip()

        # Live elastic routing follow when checkbox is enabled!
        if self.follow_routing_on_drag:
            modified_cables = update_cables_for_moved_device(self.floor, dev, old_x, old_y, reoptimize_order=self.auto_reorder_on_drag)
            for cab in modified_cables:
                g_item = self._cable_items.get(cab.cable_id)
                if g_item is not None:
                    g_item.setPath(self._build_cable_qpath(cab))

            # Also keep attached callout leader lines pinned to the moving device
            for note in self.floor.callouts:
                if note.source_device_id == dev.instance_id and note.target_x is not None and note.target_y is not None:
                    note.target_x = dev.x
                    note.target_y = dev.y
                    l_item = self._callout_leaders.get(note.note_id)
                    if l_item is not None:
                        l_item.setLine(note.x, -note.y, dev.x, -dev.y)

        self.state_changed.emit()

    def _add_device_graphics(self, dev: PlacedDevice) -> DeviceGraphicsItem:
        item = DeviceGraphicsItem(
            dev,
            world_size=self.floor.symbol_scale_world,
            assets_dir=self.assets_dir,
            prefer_assets=self.prefer_assets,
            on_moved=self._on_device_moved,
        )
        self.scene_obj.addItem(item)
        self._device_items[dev.instance_id] = item
        return item

    def _add_cable_graphics(self, cab: CableRun) -> None:
        if len(cab.points) < 2:
            return
        spec = CABLE_CATALOG.get(cab.cable_type, CABLE_CATALOG["knx"])
        pen = QPen(QColor(spec.color_hex), 2.2)
        pen.setCosmetic(True)
        if spec.dash_pattern:
            pen.setDashPattern(list(spec.dash_pattern))
        p_item = self.scene_obj.addPath(self._build_cable_qpath(cab), pen)
        p_item.setZValue(20)
        p_item.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        p_item.setData(0, cab.cable_id)
        self._cable_items[cab.cable_id] = p_item

    def _add_callout_graphics(self, note: CalloutNote) -> None:
        items: List[QGraphicsItem] = []
        col = QColor(note.color_hex)
        leader_line: Optional[QGraphicsLineItem] = None
        if note.target_x is not None and note.target_y is not None:
            pen = QPen(col, 1.3)
            pen.setCosmetic(True)
            leader_line = self.scene_obj.addLine(note.x, -note.y, note.target_x, -note.target_y, pen)
            leader_line.setZValue(25)
            items.append(leader_line)
            self._callout_leaders[note.note_id] = leader_line

        txt = CalloutGraphicsItem(note, leader=leader_line, on_changed=self.state_changed.emit)
        self.scene_obj.addItem(txt)
        items.append(txt)
        self._callout_items[note.note_id] = items

    def fit_plan(self, ignore_exclusions: bool = True) -> None:
        if ignore_exclusions and self.floor.exclusions and self.plan:
            from pdf_exporter import compute_active_bounds
            xmin, ymin, xmax, ymax = compute_active_bounds(self.plan, self.floor, hide_dimensions=self.hide_dimensions)
        else:
            xmin, ymin, xmax, ymax = self.floor.bounds
        rect = QRectF(xmin, -ymax, max(10.0, xmax - xmin), max(10.0, ymax - ymin))
        self.setSceneRect(rect.adjusted(-rect.width() * 0.15, -rect.height() * 0.15, rect.width() * 0.15, rect.height() * 0.15))
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    # ------------------------------------------------------------------ Modes
    def set_mode_select(self) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_SELECT
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.status_message.emit("Mode: Select / Move (R: Rotate Device/Callout, + / -: Resize Device/Callout, Double-click Room to Rename, Del: Delete)")

    def set_mode_place_device(self, payload: Dict[str, str]) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_PLACE_DEVICE
        self.active_device_payload = payload
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit(f"Click on plan to place: {payload.get('label', 'Device')} (Right-click or Esc to stop)")

    def set_mode_draw_cable(self, cable_type: str) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_DRAW_CABLE
        self.active_cable_type = cable_type
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit(f"Click points to route {CABLE_CATALOG[cable_type].label_en} (Right-click or Enter to finish)")

    def set_mode_place_callout(self, text: str) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_PLACE_CALLOUT
        self.active_callout_text = text
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit(f"Click on plan to place callout: {text}")

    def set_mode_draw_exclusion(self) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_DRAW_EXCLUSION
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit("Drag a rectangle over unwanted CAD areas to exclude them (Esc or Right-click to finish)")

    def set_mode_draw_room_rect(self) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_DRAW_ROOM_RECT
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit("Drag a rectangle over a room boundary to highlight & name it (Esc to stop)")

    def set_mode_place_ha_panel(self) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_PLACE_HA_PANEL
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit("CLICK ON THE FLOOR PLAN TO PLACE THE MAIN HA PANEL (Auto-Place / Route will resume automatically | Esc to cancel)")

    def set_mode_draw_room_poly(self) -> None:
        self._finish_temp_cable()
        self._clear_temp_drawings()
        self.mode = self.MODE_DRAW_ROOM_POLY
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.status_message.emit("Click room wall corners to trace boundary (Right-click, Enter, or click Start point to close & name)")

    def _finalize_manual_room(self, poly_pts: List[Tuple[float, float]]) -> None:
        if len(poly_pts) < 3:
            return
        xs = [p[0] for p in poly_pts]
        ys = [p[1] for p in poly_pts]
        bbox = (min(xs), min(ys), max(xs), max(ys))
        cx, cy = _polygon_centroid(poly_pts)

        # Guess default name if an auto-detected room label already sits inside this polygon
        default_name = ""
        default_cat = ""
        probe_zone = RoomZone("tmp", "TMP", "other", cx, cy, bbox=bbox, polygon=poly_pts, source="manual")
        for existing in self.floor.rooms:
            if existing.source == "auto" and probe_zone.contains_point(existing.x, existing.y):
                default_name = existing.name
                default_cat = existing.category
                break

        sugg = self.room_name_suggestions_provider() if self.room_name_suggestions_provider else []
        assigned = [r.name for r in self.floor.rooms if r.source == "manual"]
        dlg = RoomNameDialog(
            default_name=default_name,
            default_category=default_cat,
            extra_suggestions=sugg,
            assigned_names=assigned,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, cat = dlg.result_values()
        if not name:
            return

        final_name = name.upper() if name.isascii() else name
        new_room = RoomZone(
            room_id=new_id("rm"),
            name=final_name,
            category=cat,
            x=cx,
            y=cy,
            bbox=bbox,
            polygon=list(poly_pts),
            confidence=1.0,
            source="manual",
        )
        # Replace any auto-detected room sitting inside this newly highlighted manual room boundary
        self.floor.rooms = [
            r for r in self.floor.rooms
            if not (r.source == "auto" and new_room.contains_point(r.x, r.y))
        ]
        self.floor.rooms.append(new_room)
        self.show_rooms_overlay = True
        self._draw_rooms_overlay()
        self.state_changed.emit()
        self.status_message.emit(f"Highlighted room '{new_room.name}' ({new_room.category}).")

    def _refresh_temp_room_poly(self) -> None:
        if self._temp_room_poly_item is not None:
            self.scene_obj.removeItem(self._temp_room_poly_item)
            self._temp_room_poly_item = None
        if self._temp_room_poly_start_dot is not None:
            self.scene_obj.removeItem(self._temp_room_poly_start_dot)
            self._temp_room_poly_start_dot = None
        if not self._room_poly_pts:
            return

        pen = QPen(QColor("#10B981"), 2.0, Qt.PenStyle.SolidLine)
        pen.setCosmetic(True)
        path = QPainterPath()
        path.moveTo(self._room_poly_pts[0][0], -self._room_poly_pts[0][1])
        for px, py in self._room_poly_pts[1:]:
            path.lineTo(px, -py)
        self._temp_room_poly_item = self.scene_obj.addPath(path, pen)
        self._temp_room_poly_item.setZValue(40)

        sx, sy = self._room_poly_pts[0]
        r = max(2.5, self.floor.symbol_scale_world * 0.35)
        self._temp_room_poly_start_dot = self.scene_obj.addEllipse(
            QRectF(sx - r, -sy - r, 2 * r, 2 * r),
            pen,
            QBrush(QColor(16, 185, 129, 140)),
        )
        self._temp_room_poly_start_dot.setZValue(41)

    def _finish_room_poly(self) -> None:
        pts = list(self._room_poly_pts)
        self._clear_temp_drawings()
        if len(pts) >= 3:
            self._finalize_manual_room(pts)

    def _snap_world_point(self, wx: float, wy: float) -> Tuple[float, float, bool]:
        if not self.snap_to_doors or not self.floor.doors:
            return wx, wy, False
        snap_tol = self.floor.symbol_scale_world * 1.4
        best_pt = None
        best_dist = snap_tol
        for dr in self.floor.doors:
            candidates = [(dr.x, dr.y)]
            if dr.second_hinge is not None:
                candidates.append(dr.second_hinge)
            for cx, cy in candidates:
                d = math.hypot(cx - wx, cy - wy)
                if d < best_dist:
                    best_dist = d
                    best_pt = (cx, cy)
        if best_pt is not None:
            return best_pt[0], best_pt[1], True
        return wx, wy, False

    def _finish_temp_cable(self) -> None:
        if self._temp_cable_item is not None:
            self.scene_obj.removeItem(self._temp_cable_item)
            self._temp_cable_item = None
        if len(self._temp_cable_pts) >= 2:
            cab = CableRun(cable_id=new_id("cb"), cable_type=self.active_cable_type, points=list(self._temp_cable_pts))
            self.floor.cables.append(cab)
            self._add_cable_graphics(cab)
            self.state_changed.emit()
        self._temp_cable_pts.clear()

    # ------------------------------------------------------------------ Events
    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.18 if event.angleDelta().y() > 0 else 1.0 / 1.18
        self.scale(factor, factor)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.mode == self.MODE_DRAW_ROOM_POLY and len(self._room_poly_pts) >= 3:
            self._finish_room_poly()
            return
        if self.mode == self.MODE_SELECT and event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.position().toPoint())
            if item is not None and isinstance(item, (QGraphicsRectItem, QGraphicsPolygonItem)) and item.data(2):
                self.rename_room_by_id(str(item.data(2)))
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._panning = True
            self._pan_start = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() == Qt.MouseButton.RightButton:
            if self.mode == self.MODE_DRAW_CABLE and self._temp_cable_pts:
                self._finish_temp_cable()
            elif self.mode == self.MODE_DRAW_ROOM_POLY and len(self._room_poly_pts) >= 3:
                self._finish_room_poly()
            else:
                self.set_mode_select()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            sp = self.mapToScene(event.position().toPoint())
            wx, wy = float(sp.x()), float(-sp.y())

            if self.mode == self.MODE_DRAW_ROOM_RECT:
                self._room_rect_dragging = True
                self._room_rect_start = (wx, wy)
                if self._temp_room_rect_item is not None:
                    self.scene_obj.removeItem(self._temp_room_rect_item)
                pen = QPen(QColor("#10B981"), 1.8, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                self._temp_room_rect_item = self.scene_obj.addRect(
                    QRectF(wx, -wy, 0.1, 0.1),
                    pen,
                    QBrush(QColor(16, 185, 129, 45)),
                )
                self._temp_room_rect_item.setZValue(40)
                return

            if self.mode == self.MODE_DRAW_ROOM_POLY:
                # Close polygon if user clicks near the first vertex (when >= 3 vertices exist)
                if len(self._room_poly_pts) >= 3:
                    sx, sy = self._room_poly_pts[0]
                    close_tol = max(4.0, self.floor.symbol_scale_world * 0.75)
                    if math.hypot(wx - sx, wy - sy) <= close_tol:
                        self._finish_room_poly()
                        return
                # Optional Shift-key orthogonal constraint for straight room walls
                if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) and self._room_poly_pts:
                    lx, ly = self._room_poly_pts[-1]
                    if abs(wx - lx) >= abs(wy - ly):
                        wy = ly
                    else:
                        wx = lx
                self._room_poly_pts.append((wx, wy))
                self._refresh_temp_room_poly()
                return

            if self.mode == self.MODE_PLACE_DEVICE and self.active_device_payload:
                sx, sy, snapped = self._snap_world_point(wx, wy)
                room_name = find_nearest_room(sx, sy, self.floor.rooms)
                dev = PlacedDevice(
                    instance_id=new_id("dev"),
                    symbol_key=self.active_device_payload["symbol_key"],
                    label=self.active_device_payload["label"],
                    model_number=self.active_device_payload.get("model_number", ""),
                    x=sx,
                    y=sy,
                    quote_item_id=self.active_device_payload.get("quote_item_id"),
                    room_name=room_name,
                )
                self.floor.devices.append(dev)
                self._add_device_graphics(dev)
                snap_note = " [Snapped to Door]" if snapped else ""
                rm_note = f" in {room_name}" if room_name else ""
                self.status_message.emit(f"Placed {dev.label}{rm_note}{snap_note}")
                self.state_changed.emit()
                return

            if self.mode == self.MODE_DRAW_CABLE:
                self._temp_cable_pts.append((wx, wy))
                if self._temp_cable_item is not None:
                    self.scene_obj.removeItem(self._temp_cable_item)
                spec = CABLE_CATALOG.get(self.active_cable_type, CABLE_CATALOG["knx"])
                pen = QPen(QColor(spec.color_hex), 2.2)
                pen.setCosmetic(True)
                path = QPainterPath()
                path.moveTo(self._temp_cable_pts[0][0], -self._temp_cable_pts[0][1])
                for px, py in self._temp_cable_pts[1:]:
                    path.lineTo(px, -py)
                self._temp_cable_item = self.scene_obj.addPath(path, pen)
                self._temp_cable_item.setZValue(21)
                return

            if self.mode == self.MODE_DRAW_EXCLUSION:
                self._excl_dragging = True
                self._excl_start_world = (wx, wy)
                if self._temp_excl_item is not None:
                    self.scene_obj.removeItem(self._temp_excl_item)
                pen = QPen(QColor("#EF4444"), 1.8, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                self._temp_excl_item = self.scene_obj.addRect(QRectF(wx, -wy, 0.1, 0.1), pen, QBrush(QColor(239, 68, 68, 45)))
                self._temp_excl_item.setZValue(40)
                return

            if self.mode == self.MODE_PLACE_HA_PANEL:
                room_name = find_nearest_room(wx, wy, self.floor.rooms) or "CORRIDOR"
                ha_dev = PlacedDevice(
                    instance_id=new_id("dev"),
                    symbol_key="ha_panel",
                    label="HA (Home Automation Panel)",
                    model_number="KNX-DB",
                    x=wx,
                    y=wy,
                    room_name=room_name,
                    auto_generated=False,
                )
                self.floor.devices.append(ha_dev)
                self._add_device_graphics(ha_dev)
                self.set_mode_select()
                self.state_changed.emit()
                self.status_message.emit(f"Main HA Panel placed in {room_name} at ({wx:.1f}, {wy:.1f}).")
                self.ha_panel_placed.emit(ha_dev)
                return

            if self.mode == self.MODE_PLACE_CALLOUT:
                text = self.active_callout_text
                if not text:
                    text, ok = QInputDialog.getText(self, "Callout Text", "Enter Arabic or English callout:")
                    if not ok or not text.strip():
                        return
                f_sz = max(2.5, self.floor.symbol_scale_world * 0.42)
                note = CalloutNote(note_id=new_id("nt"), text=text.strip(), x=wx, y=wy, font_size=f_sz)
                self.floor.callouts.append(note)
                self._add_callout_graphics(note)
                self.state_changed.emit()
                return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - delta.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - delta.y()))
            return
        sp = self.mapToScene(event.position().toPoint())
        wx, wy = float(sp.x()), float(-sp.y())

        if self._room_rect_dragging and self._room_rect_start and self._temp_room_rect_item is not None:
            sx, sy = self._room_rect_start
            x0, x1 = min(sx, wx), max(sx, wx)
            y0, y1 = min(sy, wy), max(sy, wy)
            self._temp_room_rect_item.setRect(QRectF(x0, -y1, max(0.5, x1 - x0), max(0.5, y1 - y0)))
            return

        if self.mode == self.MODE_DRAW_ROOM_POLY and self._room_poly_pts:
            lx, ly = self._room_poly_pts[-1]
            tx, ty = wx, wy
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                if abs(tx - lx) >= abs(ty - ly):
                    ty = ly
                else:
                    tx = lx
            if self._temp_room_poly_preview is None:
                pen = QPen(QColor("#34D399"), 1.5, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                self._temp_room_poly_preview = self.scene_obj.addLine(lx, -ly, tx, -ty, pen)
                self._temp_room_poly_preview.setZValue(39)
            else:
                self._temp_room_poly_preview.setLine(lx, -ly, tx, -ty)

        if self._excl_dragging and self._excl_start_world and self._temp_excl_item is not None:
            sx, sy = self._excl_start_world
            x0, x1 = min(sx, wx), max(sx, wx)
            y0, y1 = min(sy, wy), max(sy, wy)
            self._temp_excl_item.setRect(QRectF(x0, -y1, max(0.5, x1 - x0), max(0.5, y1 - y0)))
            return

        self.cursor_moved.emit(wx, wy)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton and self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.ArrowCursor if self.mode == self.MODE_SELECT else Qt.CursorShape.CrossCursor)
            return

        if event.button() == Qt.MouseButton.LeftButton and self._room_rect_dragging and self._room_rect_start:
            self._room_rect_dragging = False
            sp = self.mapToScene(event.position().toPoint())
            wx, wy = float(sp.x()), float(-sp.y())
            sx, sy = self._room_rect_start
            self._room_rect_start = None
            if self._temp_room_rect_item is not None:
                self.scene_obj.removeItem(self._temp_room_rect_item)
                self._temp_room_rect_item = None
            if abs(wx - sx) > 1.0 and abs(wy - sy) > 1.0:
                x0, x1 = min(sx, wx), max(sx, wx)
                y0, y1 = min(sy, wy), max(sy, wy)
                poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                self._finalize_manual_room(poly)
            return

        if event.button() == Qt.MouseButton.LeftButton and self._excl_dragging and self._excl_start_world:
            self._excl_dragging = False
            sp = self.mapToScene(event.position().toPoint())
            wx, wy = float(sp.x()), float(-sp.y())
            sx, sy = self._excl_start_world
            self._excl_start_world = None
            if self._temp_excl_item is not None:
                self.scene_obj.removeItem(self._temp_excl_item)
                self._temp_excl_item = None
            if abs(wx - sx) > 1.0 and abs(wy - sy) > 1.0:
                ez = ExclusionZone(zone_id=new_id("ex"), x0=min(sx, wx), y0=min(sy, wy), x1=max(sx, wx), y1=max(sy, wy))
                self.floor.exclusions.append(ez)
                rm_before = len(self.floor.rooms)
                dr_before = len(self.floor.doors)
                self.floor.rooms = [r for r in self.floor.rooms if not ez.contains_point(r.x, r.y)]
                self.floor.doors = [d for d in self.floor.doors if not ez.contains_point(d.x, d.y)]
                self.floor.walls = [w for w in self.floor.walls if not ez.contains_point(*w.midpoint)]
                # Remove any auto-generated callouts trapped inside this new ExclusionZone
                self.floor.callouts = [n for n in self.floor.callouts if not (n.auto_generated and ez.contains_point(n.x, n.y))]
                # Immediately re-route all auto cables around the new ExclusionZone!
                rerouted = recompute_all_auto_cables(self.floor, reoptimize_order=self.auto_reorder_on_drag)
                self.rebuild_scene()
                self.status_message.emit(
                    f"Added Exclusion Area (removed {rm_before - len(self.floor.rooms)} room(s), "
                    f"{dr_before - len(self.floor.doors)} door(s), re-routed {len(rerouted)} cable(s) around it). Excluded area will not export to PDF."
                )
                self.state_changed.emit()
            return

        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.set_mode_select()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.mode == self.MODE_DRAW_CABLE:
                self._finish_temp_cable()
                return
            if self.mode == self.MODE_DRAW_ROOM_POLY and len(self._room_poly_pts) >= 3:
                self._finish_room_poly()
                return
        if key == Qt.Key.Key_Backspace and self.mode == self.MODE_DRAW_ROOM_POLY and self._room_poly_pts:
            self._room_poly_pts.pop()
            self._refresh_temp_room_poly()
            return
        if key == Qt.Key.Key_F:
            self.fit_plan()
            return
        if key == Qt.Key.Key_V and not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            self.set_mode_select()
            return
        if key == Qt.Key.Key_E and not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            self.set_mode_draw_exclusion()
            return
        if key == Qt.Key.Key_L and not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            self.set_mode_draw_room_poly()
            return
        if key in (Qt.Key.Key_BracketRight, Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            if not self.scale_selected_items(1.15):
                self.scale_all_requested.emit(1.15)
            return
        if key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            if not self.scale_selected_items(1.0 / 1.15):
                self.scale_all_requested.emit(1.0 / 1.15)
            return
        if key == Qt.Key.Key_R and not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)):
            self.set_mode_draw_room_rect()
            return
        if key == Qt.Key.Key_T or (key == Qt.Key.Key_R and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
            step = 15.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 45.0
            rotated_any = False
            for item in self.scene_obj.selectedItems():
                if isinstance(item, DeviceGraphicsItem):
                    item.device.rotation = (item.device.rotation + step) % 360.0
                    item.setRotation(-item.device.rotation)
                    rotated_any = True
                elif isinstance(item, CalloutGraphicsItem):
                    item.rotate_by(step)
                    rotated_any = True
            if rotated_any:
                self.state_changed.emit()
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            return
        super().keyPressEvent(event)

    def delete_selected(self) -> None:
        removed = False
        device_removed = False
        door_ids_removed = set()
        room_ids_removed = set()
        excl_ids_removed = set()
        wall_ids_removed = set()
        remove_outer_poly = False
        for item in list(self.scene_obj.selectedItems()):
            if isinstance(item, DeviceGraphicsItem):
                did = item.device.instance_id
                self.floor.devices = [d for d in self.floor.devices if d.instance_id != did]
                for cab in self.floor.cables:
                    if cab.device_ids and did in cab.device_ids:
                        cab.device_ids = [x for x in cab.device_ids if x != did]
                self._device_items.pop(did, None)
                self.scene_obj.removeItem(item)
                device_removed = True
                removed = True
            elif isinstance(item, HingePinItem):
                door_ids_removed.add(item.door_id)
                removed = True
            elif isinstance(item, (QGraphicsRectItem, QGraphicsPolygonItem)) and item.data(2):
                room_ids_removed.add(str(item.data(2)))
                removed = True
            elif isinstance(item, QGraphicsRectItem) and item.data(3):
                excl_ids_removed.add(str(item.data(3)))
                removed = True
            elif isinstance(item, QGraphicsLineItem) and item.data(4):
                wall_ids_removed.add(str(item.data(4)))
                removed = True
            elif isinstance(item, QGraphicsPolygonItem) and item.data(5) == "outer_poly":
                remove_outer_poly = True
                removed = True
            elif isinstance(item, QGraphicsPathItem) and item.data(0):
                cid = str(item.data(0))
                self.floor.cables = [c for c in self.floor.cables if c.cable_id != cid]
                self._cable_items.pop(cid, None)
                self.scene_obj.removeItem(item)
                removed = True
            elif isinstance(item, QGraphicsSimpleTextItem) and item.data(0):
                nid = str(item.data(0))
                self.floor.callouts = [n for n in self.floor.callouts if n.note_id != nid]
                self._callout_leaders.pop(nid, None)
                for gi in self._callout_items.pop(nid, []):
                    self.scene_obj.removeItem(gi)
                removed = True
        if door_ids_removed:
            self.floor.doors = [d for d in self.floor.doors if d.door_id not in door_ids_removed]
            self._draw_doors_overlay()
        if room_ids_removed:
            self.floor.rooms = [r for r in self.floor.rooms if r.room_id not in room_ids_removed]
            self._draw_rooms_overlay()
        if excl_ids_removed:
            self.floor.exclusions = [e for e in self.floor.exclusions if e.zone_id not in excl_ids_removed]
            for cab in recompute_all_auto_cables(self.floor, reoptimize_order=self.auto_reorder_on_drag):
                g_item = self._cable_items.get(cab.cable_id)
                if g_item is not None:
                    g_item.setPath(self._build_cable_qpath(cab))
            self._draw_exclusions_overlay()
        if wall_ids_removed or remove_outer_poly:
            if wall_ids_removed:
                self.floor.walls = [w for w in self.floor.walls if w.wall_id not in wall_ids_removed]
            if remove_outer_poly:
                self.floor.outer_wall_polygon = []
            self._draw_walls_overlay()
        if device_removed and self.follow_routing_on_drag:
            for cab in recompute_all_auto_cables(self.floor, reoptimize_order=self.auto_reorder_on_drag):
                g_item = self._cable_items.get(cab.cable_id)
                if g_item is not None:
                    g_item.setPath(self._build_cable_qpath(cab))
        if removed:
            self.state_changed.emit()
            self.selection_changed.emit()
