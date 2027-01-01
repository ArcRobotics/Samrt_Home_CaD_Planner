"""Data models for Arc CAD Automation Mapper (v2.0.0) — pure-data serde-ready dataclasses."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple, Any
import math
import uuid


@dataclass
class QuoteItem:
    """Single line item parsed from a KNX quotation PDF."""
    item_id: str
    sn: str
    section: str
    description: str
    model_number: str
    quantity: int
    symbol_key: str
    category: str
    included: bool = True
    optional_flag: bool = False
    short_label: str = ""
    unit_key: str = ""
    unit_label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QuoteItem":
        d = dict(data)
        d.setdefault("unit_key", "")
        d.setdefault("unit_label", "")
        return cls(**d)


@dataclass
class VectorSegment:
    """Generic 2D vector primitive extracted from DXF or PDF (world Y-up coordinates)."""
    kind: str  # "line", "polyline", "arc", "circle", "text"
    layer: str = "0"
    points: List[Tuple[float, float]] = field(default_factory=list)
    center: Optional[Tuple[float, float]] = None
    radius: float = 0.0
    start_angle: float = 0.0
    end_angle: float = 0.0
    text: str = ""
    text_height: float = 10.0
    rotation: float = 0.0
    color: Tuple[int, int, int] = (140, 148, 160)
    lineweight: float = 0.0
    is_dimension: bool = False


@dataclass
class ExclusionZone:
    """User-drawn rectangular region excluded from detection, placement, and PDF export."""
    zone_id: str
    x0: float
    y0: float
    x1: float
    y1: float
    label: str = "Excluded Area"
    mask_in_pdf: bool = True

    def normalized(self) -> Tuple[float, float, float, float]:
        return (min(self.x0, self.x1), min(self.y0, self.y1), max(self.x0, self.x1), max(self.y0, self.y1))

    def contains_point(self, x: float, y: float, pad: float = 0.0) -> bool:
        ax0, ay0, ax1, ay1 = self.normalized()
        return (ax0 - pad) <= x <= (ax1 + pad) and (ay0 - pad) <= y <= (ay1 + pad)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExclusionZone":
        d = dict(data)
        d.setdefault("label", "Excluded Area")
        d.setdefault("mask_in_pdf", True)
        return cls(**d)


@dataclass
class RoomZone:
    """Auto-detected or user-highlighted (rect or polygon) room boundary and name."""
    room_id: str
    name: str
    category: str
    x: float
    y: float
    bbox: Optional[Tuple[float, float, float, float]] = None
    polygon: Optional[List[Tuple[float, float]]] = None
    confidence: float = 1.0
    source: str = "auto"  # "auto" or "manual"

    def contains_point(self, px: float, py: float, pad: float = 0.0) -> bool:
        if self.polygon and len(self.polygon) >= 3:
            # Quick bbox reject with pad
            if self.bbox:
                x0, y0, x1, y1 = self.bbox
                if not ((x0 - pad) <= px <= (x1 + pad) and (y0 - pad) <= py <= (y1 + pad)):
                    return False
            # Ray-casting point-in-polygon
            inside = False
            pts = self.polygon
            n = len(pts)
            j = n - 1
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
                    inside = not inside
                j = i
            if inside:
                return True
            if pad > 0.0:
                return self.distance_to_boundary(px, py) <= pad
            return False
        if self.bbox:
            x0, y0, x1, y1 = self.bbox
            return (x0 - pad) <= px <= (x1 + pad) and (y0 - pad) <= py <= (y1 + pad)
        return False

    def distance_to_boundary(self, px: float, py: float) -> float:
        """Minimum Euclidean distance from (px, py) to polygon or bbox edges."""
        pts: List[Tuple[float, float]] = []
        if self.polygon and len(self.polygon) >= 3:
            pts = self.polygon
        elif self.bbox:
            x0, y0, x1, y1 = self.bbox
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if not pts:
            return math.hypot(px - self.x, py - self.y)
        best = float("inf")
        n = len(pts)
        for i in range(n):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            if l2 < 1e-9:
                d = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
                d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d < best:
                best = d
        return best

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if self.bbox is not None:
            d["bbox"] = list(self.bbox)
        if self.polygon is not None:
            d["polygon"] = [list(p) for p in self.polygon]
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RoomZone":
        d = dict(data)
        if d.get("bbox") is not None:
            d["bbox"] = tuple(d["bbox"])
        if d.get("polygon") is not None:
            d["polygon"] = [tuple(p) for p in d["polygon"]]
        else:
            d["polygon"] = None
        return cls(**d)



@dataclass
class WallSegment:
    """Detected architectural wall segment (interior partition or complex outer wall)."""
    wall_id: str
    x0: float
    y0: float
    x1: float
    y1: float
    thickness: float = 0.0
    is_outer: bool = False
    layer: str = ""
    confidence: float = 0.85

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def midpoint(self) -> Tuple[float, float]:
        return (0.5 * (self.x0 + self.x1), 0.5 * (self.y0 + self.y1))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WallSegment":
        d = dict(data)
        d.setdefault("thickness", 0.0)
        d.setdefault("is_outer", False)
        d.setdefault("layer", "")
        d.setdefault("confidence", 0.85)
        return cls(**d)


@dataclass
class DoorMarker:
    """Auto-detected single or double door swing & hinge point for switch placement reference."""
    door_id: str
    x: float
    y: float
    radius: float
    start_angle: float = 0.0
    end_angle: float = 90.0
    layer: str = ""
    confidence: float = 0.85
    source: str = "auto"
    door_type: str = "single"
    leaf_end: Optional[Tuple[float, float]] = None
    second_hinge: Optional[Tuple[float, float]] = None
    second_start_angle: Optional[float] = None
    second_end_angle: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if d.get("leaf_end") is not None:
            d["leaf_end"] = list(d["leaf_end"])
        if d.get("second_hinge") is not None:
            d["second_hinge"] = list(d["second_hinge"])
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DoorMarker":
        d = dict(data)
        if d.get("leaf_end") is not None:
            d["leaf_end"] = tuple(d["leaf_end"])
        if d.get("second_hinge") is not None:
            d["second_hinge"] = tuple(d["second_hinge"])
        d.setdefault("door_type", "single")
        d.setdefault("leaf_end", None)
        d.setdefault("second_hinge", None)
        d.setdefault("second_start_angle", None)
        d.setdefault("second_end_angle", None)
        return cls(**d)


@dataclass
class SurveyRoomEntry:
    """Deterministic per-room device counts parsed from a NexGen Survey Sheet."""
    entry_id: str
    floor_key: str
    floor_label: str
    room_name: str
    room_category: str
    lighting_lines: int = 0
    devices: Dict[str, int] = field(default_factory=dict)

    def total_devices(self) -> int:
        return sum(self.devices.values())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SurveyRoomEntry":
        d = dict(data)
        d["devices"] = {str(k): int(v) for k, v in (d.get("devices") or {}).items()}
        return cls(**d)


@dataclass
class SurveyFloor:
    floor_key: str
    floor_label: str
    rooms: List[SurveyRoomEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "floor_key": self.floor_key,
            "floor_label": self.floor_label,
            "rooms": [r.to_dict() for r in self.rooms],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SurveyFloor":
        return cls(
            floor_key=data["floor_key"],
            floor_label=data["floor_label"],
            rooms=[SurveyRoomEntry.from_dict(r) for r in data.get("rooms", [])],
        )


@dataclass
class SurveySheetData:
    source_path: str = ""
    format_name: str = ""
    quotation_number: str = ""
    project_name: str = ""
    date_str: str = ""
    floors: List[SurveyFloor] = field(default_factory=list)

    def total_rooms(self) -> int:
        return sum(len(fl.rooms) for fl in self.floors)

    def total_devices(self) -> int:
        return sum(rm.total_devices() for fl in self.floors for rm in fl.rooms)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "format_name": self.format_name,
            "quotation_number": self.quotation_number,
            "project_name": self.project_name,
            "date_str": self.date_str,
            "floors": [f.to_dict() for f in self.floors],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SurveySheetData":
        return cls(
            source_path=data.get("source_path", ""),
            format_name=data.get("format_name", ""),
            quotation_number=data.get("quotation_number", ""),
            project_name=data.get("project_name", ""),
            date_str=data.get("date_str", ""),
            floors=[SurveyFloor.from_dict(f) for f in data.get("floors", [])],
        )


@dataclass
class PlacedDevice:
    """A component manually or automatically placed onto a specific floor plan."""
    instance_id: str
    symbol_key: str
    label: str
    model_number: str
    x: float
    y: float
    rotation: float = 0.0
    scale: float = 1.0
    quote_item_id: Optional[str] = None
    room_name: str = ""
    tag_note: str = ""
    auto_generated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlacedDevice":
        d = dict(data)
        d.setdefault("auto_generated", False)
        return cls(**d)


@dataclass
class CableRun:
    """A color-coded polyline cable run drawn on a floor, with optional live device topology links."""
    cable_id: str
    cable_type: str  # "knx", "knx_aux", "knx_direct", "cat6", "speaker", "power"
    points: List[Tuple[float, float]] = field(default_factory=list)
    label: str = ""
    auto_generated: bool = False
    device_ids: List[str] = field(default_factory=list)
    parallel_offset: float = 0.0
    stagger_index: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cable_id": self.cable_id,
            "cable_type": self.cable_type,
            "points": [list(p) for p in self.points],
            "label": self.label,
            "auto_generated": self.auto_generated,
            "device_ids": list(self.device_ids),
            "parallel_offset": float(self.parallel_offset),
            "stagger_index": int(self.stagger_index),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CableRun":
        return cls(
            cable_id=data["cable_id"],
            cable_type=data["cable_type"],
            points=[tuple(p) for p in data.get("points", [])],
            label=data.get("label", ""),
            auto_generated=bool(data.get("auto_generated", False)),
            device_ids=list(data.get("device_ids", [])),
            parallel_offset=float(data.get("parallel_offset", 0.0)),
            stagger_index=int(data.get("stagger_index", 0)),
        )


@dataclass
class CalloutNote:
    """On-drawing text callout (Arabic or English)."""
    note_id: str
    text: str
    x: float
    y: float
    target_x: Optional[float] = None
    target_y: Optional[float] = None
    font_size: float = 8.0
    rotation: float = 0.0
    color_hex: str = "#E11D48"
    auto_generated: bool = False
    source_device_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CalloutNote":
        d = dict(data)
        d.setdefault("rotation", 0.0)
        d.setdefault("auto_generated", False)
        d.setdefault("source_device_id", None)
        return cls(**d)


@dataclass
class FloorSheet:
    """Represents a single floor tab (Ground, First, Roof, etc.)."""
    floor_id: str
    name: str
    drawing_title: str
    source_path: str = ""
    source_type: str = ""
    pdf_page_index: int = 0
    bounds: Tuple[float, float, float, float] = (0.0, 0.0, 1000.0, 800.0)
    hidden_layers: List[str] = field(default_factory=list)
    exclusions: List[ExclusionZone] = field(default_factory=list)
    devices: List[PlacedDevice] = field(default_factory=list)
    cables: List[CableRun] = field(default_factory=list)
    callouts: List[CalloutNote] = field(default_factory=list)
    rooms: List[RoomZone] = field(default_factory=list)
    doors: List[DoorMarker] = field(default_factory=list)
    walls: List[WallSegment] = field(default_factory=list)
    outer_wall_polygon: List[Tuple[float, float]] = field(default_factory=list)
    symbol_scale_world: float = 18.0
    units_per_meter: float = 0.0
    scale_source: str = "auto"
    icon_size_meters: float = 0.36
    general_notes_override: Optional[List[str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "floor_id": self.floor_id,
            "name": self.name,
            "drawing_title": self.drawing_title,
            "source_path": self.source_path,
            "source_type": self.source_type,
            "pdf_page_index": self.pdf_page_index,
            "bounds": list(self.bounds),
            "hidden_layers": list(self.hidden_layers),
            "exclusions": [e.to_dict() for e in self.exclusions],
            "devices": [d.to_dict() for d in self.devices],
            "cables": [c.to_dict() for c in self.cables],
            "callouts": [n.to_dict() for n in self.callouts],
            "rooms": [r.to_dict() for r in self.rooms],
            "doors": [d.to_dict() for d in self.doors],
            "walls": [w.to_dict() for w in self.walls],
            "outer_wall_polygon": [list(p) for p in self.outer_wall_polygon],
            "symbol_scale_world": self.symbol_scale_world,
            "units_per_meter": self.units_per_meter,
            "scale_source": self.scale_source,
            "icon_size_meters": self.icon_size_meters,
            "general_notes_override": self.general_notes_override,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FloorSheet":
        return cls(
            floor_id=data["floor_id"],
            name=data["name"],
            drawing_title=data.get("drawing_title", f"{data['name']} - Automation System"),
            source_path=data.get("source_path", ""),
            source_type=data.get("source_type", ""),
            pdf_page_index=int(data.get("pdf_page_index", 0)),
            bounds=tuple(data.get("bounds", [0.0, 0.0, 1000.0, 800.0])),
            hidden_layers=list(data.get("hidden_layers", [])),
            exclusions=[ExclusionZone.from_dict(e) for e in data.get("exclusions", [])],
            devices=[PlacedDevice.from_dict(d) for d in data.get("devices", [])],
            cables=[CableRun.from_dict(c) for c in data.get("cables", [])],
            callouts=[CalloutNote.from_dict(n) for n in data.get("callouts", [])],
            rooms=[RoomZone.from_dict(r) for r in data.get("rooms", [])],
            doors=[DoorMarker.from_dict(d) for d in data.get("doors", [])],
            walls=[WallSegment.from_dict(w) for w in data.get("walls", [])],
            outer_wall_polygon=[tuple(p) for p in data.get("outer_wall_polygon", [])],
            symbol_scale_world=float(data.get("symbol_scale_world", 18.0)),
            units_per_meter=float(data.get("units_per_meter", 0.0)),
            scale_source=str(data.get("scale_source", "auto")),
            icon_size_meters=float(data.get("icon_size_meters", 0.36)),
            general_notes_override=data.get("general_notes_override"),
        )


@dataclass
class ProjectMetadata:
    """Title block metadata shared across the project."""
    project_name: str = ""
    quotation_number: str = ""
    project_manager: str = "ENG. Omar Elrafey"
    drawn_by: str = "ENG. Omar Elrafey"
    date_str: str = ""
    company_name: str = "Arc"
    logo_path: str = ""
    oda_converter_path: str = ""
    assets_dir: str = ""
    stats_excel_path: str = ""
    survey_sheet_path: str = ""
    prefer_asset_icons: bool = True


def new_id(prefix: str = "id") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"
