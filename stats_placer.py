"""Statistical Auto-Component Placement Engine (Feature #1).

Reads probability tables from 'Smart home statistics.xlsx' (with embedded verbatim fallback)
and supports TWO workflows:
  1) Pre-Quotation Mode: Immediately after DWG/DXF/PDF room detection, places recommended devices
     in every detected room whose probability meets or exceeds a configurable threshold (e.g. >= 70%).
  2) Post-Quotation Mode: After a quotation PDF is loaded, distributes ONLY the remaining quoted BOM
     quantities across detected rooms (active floor or all floors) ranked by highest statistical
     probability first.
"""
from __future__ import annotations
import os
import re
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from models import DoorMarker, FloorSheet, PlacedDevice, QuoteItem, RoomZone, new_id
from symbols import SCREEN_KEYS, SYMBOL_CATALOG


@dataclass(frozen=True)
class StatRule:
    room_category: str   # master_bedroom, bedroom, bathroom, reception, kitchen
    symbol_key: str
    raw_label: str
    min_pct: float
    max_pct: float

    @property
    def mid_pct(self) -> float:
        return 0.5 * (self.min_pct + self.max_pct)

    def score(self, metric: str = "max") -> float:
        return self.max_pct if metric == "max" else self.mid_pct


# Exact mapping from Excel room header names -> RoomZone.category
EXCEL_ROOM_MAP: Dict[str, str] = {
    "bed room": "bedroom",
    "bedroom": "bedroom",
    "master bed room": "master_bedroom",
    "master bedroom": "master_bedroom",
    "bath room": "bathroom",
    "bathroom": "bathroom",
    "reciption": "reception",
    "reception": "reception",
    "living": "reception",
    "kitchen": "kitchen",
}

# Fallback room category mapping for spaces not explicitly in the 5 Excel tables
ROOM_CATEGORY_FALLBACK: Dict[str, str] = {
    "living": "reception",
    "dining": "reception",
    "office": "bedroom",
    "dressing": "bedroom",
}

# Exact mapping from Excel device labels -> SYMBOL_CATALOG keys
EXCEL_DEVICE_MAP: Dict[str, str] = {
    "screen 4inch": "screen_4in",
    "screen 4 inch": "screen_4in",
    "screen 8 inch": "screen_8in",
    "screen 8inch": "screen_8in",
    "screen 10 inch": "screen_10in",
    "screen 10inch": "screen_10in",
    "screen 12 inch": "screen_12in",
    "screen 12inch": "screen_12in",
    "keypad": "switch_display_4g",
    "push button": "pushbutton_4g",
    "dry contact": "dry_contact",
    "dry": "dry_contact",
    "ac": "ir_ac_tx",
    "curtain": "curtain_motor",
    "shutter": "shutter_motor",
    "rollup": "rollup_motor",
    "motion sensor": "pir_sensor",
    "smoke sensor": "smoke_sensor",
    "water sensor": "flood_detector",
    "gas sensor": "gas_sensor",
    "gas valve": "gas_valve",
    "door lock": "door_lock",
    "speakers": "speaker",
    "amplifier": "amplifier",
    "alexa": "alexa_voice",
    "home cenima": "home_cinema",
    "home cinema": "home_cinema",
    "heating": "heating_ctrl",
    "access": "access_point",
    "access point": "access_point",
}


def parse_pct_range(raw: str) -> Tuple[float, float]:
    """Parse strings like '80', '70-80', '<10', '90-100' into (min_pct, max_pct)."""
    s = str(raw).strip().replace("%", "").replace(" ", "")
    if not s:
        return (0.0, 0.0)
    m_lt = re.match(r"^<(\d+(?:\.\d+)?)$", s)
    if m_lt:
        return (0.0, float(m_lt.group(1)))
    m_gt = re.match(r"^>(\d+(?:\.\d+)?)$", s)
    if m_gt:
        val = float(m_gt.group(1))
        return (val, 100.0)
    m_rng = re.match(r"^(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)$", s)
    if m_rng:
        a, b = float(m_rng.group(1)), float(m_rng.group(2))
        return (min(a, b), max(a, b))
    m_num = re.search(r"\d+(?:\.\d+)?", s)
    if m_num:
        v = float(m_num.group())
        return (v, v)
    return (0.0, 0.0)


# Verbatim embedded dataset from 'Smart home statistics.xlsx' (used if Excel path is absent or openpyxl unavailable)
_DEFAULT_RAW_STATS: List[Tuple[str, str, str]] = [
    ("Bed Room", "screen 4inch", "80"),
    ("Bed Room", "screen 8 inch", "50-60"),
    ("Bed Room", "screen 10 inch", "<10"),
    ("Bed Room", "screen 12 inch", "<10"),
    ("Bed Room", "Keypad", "50-80"),
    ("Bed Room", "Push button", "60-80"),
    ("Bed Room", "Dry Contact", "30-40"),
    ("Bed Room", "AC", "80-90"),
    ("Bed Room", "Curtain", "70-80"),
    ("Bed Room", "Shutter", "80-90"),
    ("Bed Room", "Motion sensor", "0-50"),
    ("Bed Room", "Smoke sensor", "10-20"),
    ("Bed Room", "Door Lock", "30-50"),
    ("Bed Room", "Speakers", "60-70"),
    ("Bed Room", "Amplifier", "60-70"),
    ("Bed Room", "Heating", "50-70"),
    ("Master Bed Room", "screen 4inch", "80"),
    ("Master Bed Room", "screen 8 inch", "50-60"),
    ("Master Bed Room", "screen 10 inch", "<10"),
    ("Master Bed Room", "screen 12 inch", "<10"),
    ("Master Bed Room", "Keypad", "30-50"),
    ("Master Bed Room", "Push button", "30-40"),
    ("Master Bed Room", "Dry Contact", "30-40"),
    ("Master Bed Room", "AC", "80-90"),
    ("Master Bed Room", "Curtain", "70-80"),
    ("Master Bed Room", "Shutter", "80-90"),
    ("Master Bed Room", "Motion sensor", "0-50"),
    ("Master Bed Room", "Smoke sensor", "10-20"),
    ("Master Bed Room", "Door Lock", "30-50"),
    ("Master Bed Room", "Speakers", "60-70"),
    ("Master Bed Room", "Amplifier", "60-70"),
    ("Master Bed Room", "Alexa", "20-30"),
    ("Master Bed Room", "Heating", "50-70"),
    ("Bath Room", "Shutter", "30-60"),
    ("Bath Room", "Speakers", "10-30"),
    ("Bath Room", "Motion sensor", "70-80"),
    ("Bath Room", "push button", "70-90"),
    ("Bath Room", "keypad", "30-50"),
    ("Bath Room", "Water Sensor", "70-80"),
    ("Reciption", "Ac", "90-100"),
    ("Reciption", "Shutter", "80-100"),
    ("Reciption", "Alexa", "30-40"),
    ("Reciption", "Home cenima", "10-30"),
    ("Reciption", "Speakers", "50-70"),
    ("Reciption", "Motion sensor", "70-90"),
    ("Reciption", "Dry", "20-30"),
    ("Reciption", "Keypad", "40-60"),
    ("Reciption", "screen 4inch", "30-40"),
    ("Reciption", "screen 8 inch", "70-80"),
    ("Reciption", "screen 10 inch", "60-90"),
    ("Reciption", "screen 12 inch", "20-35"),
    ("Reciption", "Access", "50-70"),
    ("Kitchen", "Ac", "50"),
    ("Kitchen", "Shutter", "70-80"),
    ("Kitchen", "Gas Sensor", "70-100"),
    ("Kitchen", "Gas Valve", "60-90"),
    ("Kitchen", "Water Sensor", "10-20"),
    ("Kitchen", "Speakers", "30"),
    ("Kitchen", "Motion sensor", "10-30"),
    ("Kitchen", "Smoke sensor", "10"),
    ("Kitchen", "Rollup", "5-10"),
    ("Kitchen", "Dry", "70"),
    ("Kitchen", "Keypad", "50"),
    ("Kitchen", "screen 4inch", "30-60"),
    ("Kitchen", "screen 8 inch", "20"),
    ("Kitchen", "screen 10 inch", "<10"),
    ("Kitchen", "screen 12 inch", "<10"),
]


def load_statistics_rules(excel_path: str = "") -> List[StatRule]:
    """Load StatRule entries from an .xlsx file (2-block layout), falling back to bundled defaults."""
    raw_rows: List[Tuple[str, str, str]] = []

    if excel_path and os.path.isfile(excel_path):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(excel_path, data_only=True)
            ws = wb.active
            max_r = ws.max_row
            max_c = ws.max_column

            # Detect all 'Room | Device | Statistics' column triplets automatically
            triplets = []
            for c in range(1, max_c - 1):
                v0 = str(ws.cell(1, c).value or "").strip().lower()
                v1 = str(ws.cell(1, c + 1).value or "").strip().lower()
                if v0 == "room" and v1 == "device":
                    triplets.append((c, c + 1, c + 2))
            if not triplets:
                triplets = [(1, 2, 3), (5, 6, 7)] if max_c >= 7 else [(1, 2, 3)]

            for cr, cd, cs in triplets:
                cur_room = ""
                for r in range(1, max_r + 1):
                    rv = str(ws.cell(r, cr).value or "").strip()
                    dv = str(ws.cell(r, cd).value or "").strip()
                    sv = str(ws.cell(r, cs).value or "").strip()
                    if rv.lower() == "room" and dv.lower() == "device":
                        cur_room = ""
                        continue
                    if rv:
                        cur_room = rv
                    if cur_room and dv and sv:
                        raw_rows.append((cur_room, dv, sv))
        except Exception:
            raw_rows = []

    if not raw_rows:
        raw_rows = list(_DEFAULT_RAW_STATS)

    rules: List[StatRule] = []
    for rm_raw, dv_raw, st_raw in raw_rows:
        rcat = EXCEL_ROOM_MAP.get(re.sub(r"\s+", " ", rm_raw).strip().lower())
        skey = EXCEL_DEVICE_MAP.get(re.sub(r"\s+", " ", dv_raw).strip().lower())
        if not rcat or not skey:
            continue
        lo, hi = parse_pct_range(st_raw)
        rules.append(StatRule(room_category=rcat, symbol_key=skey, raw_label=dv_raw, min_pct=lo, max_pct=hi))
    return rules


def _resolve_stat_category(room: RoomZone) -> str:
    cat = room.category.lower()
    if cat == "bedroom" and "master" in room.name.lower():
        return "master_bedroom"
    return ROOM_CATEGORY_FALLBACK.get(cat, cat)


def _door_jamb_points(dr: DoorMarker) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """Return (hinge_pt, latch_jamb_pt) representing the closed doorway opening line."""
    hx, hy = dr.x, dr.y
    p_s = (hx + dr.radius * math.cos(math.radians(dr.start_angle)), hy + dr.radius * math.sin(math.radians(dr.start_angle)))
    p_e = (hx + dr.radius * math.cos(math.radians(dr.end_angle)), hy + dr.radius * math.sin(math.radians(dr.end_angle)))
    if dr.door_type == "double" and dr.second_hinge is not None:
        return ((hx, hy), dr.second_hinge)
    if dr.leaf_end is not None:
        d_s = math.hypot(dr.leaf_end[0] - p_s[0], dr.leaf_end[1] - p_s[1])
        d_e = math.hypot(dr.leaf_end[0] - p_e[0], dr.leaf_end[1] - p_e[1])
        # The arc endpoint FARTHER from the open leaf tip is the closed doorway latch jamb
        latch = p_e if d_s <= d_e else p_s
        return ((hx, hy), latch)
    return ((hx, hy), p_s)


def _find_best_door_for_room(room: RoomZone, doors: List[DoorMarker], max_dist: float) -> Optional[DoorMarker]:
    """Find the door belonging to `room`: prefers doors on/inside a highlighted room boundary."""
    if not doors:
        return None
    if room.source == "manual" and (room.polygon or room.bbox):
        best_boundary_door = None
        best_bd = max_dist * 0.55
        for dr in doors:
            h_pt, j_pt = _door_jamb_points(dr)
            mid_x = 0.5 * (h_pt[0] + j_pt[0])
            mid_y = 0.5 * (h_pt[1] + j_pt[1])
            bd = min(
                room.distance_to_boundary(dr.x, dr.y),
                room.distance_to_boundary(mid_x, mid_y),
            )
            if room.contains_point(dr.x, dr.y, pad=dr.radius * 0.4) or bd < best_bd:
                if bd < best_bd:
                    best_bd = bd
                    best_boundary_door = dr
        if best_boundary_door is not None:
            return best_boundary_door

    best = None
    best_d = max_dist
    for dr in doors:
        d = math.hypot(dr.x - room.x, dr.y - room.y)
        if d < best_d:
            best_d = d
            best = dr
    return best


def _right_side_of_door_position(room: RoomZone, dr: DoorMarker, sym: float) -> Tuple[float, float]:
    """Place keypad / screen / push button on the RIGHT side of the doorway when entering `room`.

    In 2D Y-up coordinates:
    - Doorway line runs between Hinge H and Latch Jamb J; midpoint M = (H + J)/2.
    - Entry direction E is the unit normal to (J - H) pointing into the room (dot(E, R - M) > 0).
    - Facing along E, the person's RIGHT-HAND vector is Right = (E.y, -E.x).
    - Pick the right-hand jamb P_right (whichever of H or J projects positively onto Right),
      then step slightly right along the wall and slightly inside along E.
    """
    h_pt, j_pt = _door_jamb_points(dr)
    mx = 0.5 * (h_pt[0] + j_pt[0])
    my = 0.5 * (h_pt[1] + j_pt[1])
    dx = j_pt[0] - h_pt[0]
    dy = j_pt[1] - h_pt[1]
    L = math.hypot(dx, dy)

    if L < 1e-4:
        # Degenerate door fallback: step right relative to vector from door to room center
        ex, ey = room.x - dr.x, room.y - dr.y
        el = math.hypot(ex, ey) or 1.0
        ex, ey = ex / el, ey / el
        rx, ry = ey, -ex
        return (dr.x + rx * (sym * 0.9) + ex * (sym * 0.6), dr.y + ry * (sym * 0.9) + ey * (sym * 0.6))

    # Unit normal to doorway opening
    nx, ny = -dy / L, dx / L
    # Orient normal E into the room interior
    if (nx * (room.x - mx) + ny * (room.y - my)) < 0.0:
        nx, ny = -nx, -ny
    ex, ey = nx, ny

    # Right-hand vector when facing E in Y-up coordinates
    rx, ry = ey, -ex

    # Choose the jamb on the RIGHT side of the doorway
    proj_h = (h_pt[0] - mx) * rx + (h_pt[1] - my) * ry
    proj_j = (j_pt[0] - mx) * rx + (j_pt[1] - my) * ry
    p_right = h_pt if proj_h >= proj_j else j_pt

    # Place cleanly right beside the right-hand jamb on the interior wall side
    wall_step = max(sym * 0.60, dr.radius * 0.18)
    inward_step = max(sym * 0.50, dr.radius * 0.14)
    return (p_right[0] + rx * wall_step + ex * inward_step, p_right[1] + ry * wall_step + ey * inward_step)



def point_in_polygon(px: float, py: float, poly: List[Tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon check for arbitrary complex building envelopes."""
    if not poly or len(poly) < 3:
        return True
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _polygon_interior_centroid(poly: List[Tuple[float, float]], fallback: Tuple[float, float]) -> Tuple[float, float]:
    """Return a point guaranteed to lie inside `poly` (area centroid if inside, else scanline interior midpoint)."""
    if not poly or len(poly) < 3:
        return fallback
    n = len(poly)
    area2 = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        area2 += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area2) > 1e-6:
        cand = (cx / (3.0 * area2), cy / (3.0 * area2))
        if point_in_polygon(cand[0], cand[1], poly):
            return cand
    # Scanline fallback for concave U/L-shaped buildings
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    for gy in (0.5, 0.35, 0.65, 0.25, 0.75):
        y = ymin + (ymax - ymin) * gy
        for gx in (0.5, 0.35, 0.65, 0.25, 0.75):
            x = xmin + (xmax - xmin) * gx
            if point_in_polygon(x, y, poly):
                return (x, y)
    return fallback


def clamp_inside_outer_wall(
    px: float,
    py: float,
    floor: FloorSheet,
    anchor_x: Optional[float] = None,
    anchor_y: Optional[float] = None,
    inward_margin: float = 0.0,
) -> Tuple[float, float]:
    """Guarantee (px, py) lies strictly inside `floor.outer_wall_polygon` when present."""
    poly = floor.outer_wall_polygon
    if (not poly or len(poly) < 3) and not floor.exclusions:
        return (px, py)

    exclusions = floor.exclusions or []

    def _in_exclusion(x: float, y: float) -> bool:
        return any(ez.contains_point(x, y, pad=inward_margin) for ez in exclusions)

    def _inside_with_margin(x: float, y: float) -> bool:
        if _in_exclusion(x, y):
            return False
        if poly and len(poly) >= 3 and not point_in_polygon(x, y, poly):
            return False
        if inward_margin <= 0.0 or not (poly and len(poly) >= 3):
            return True
        # Check 4 cardinal margin probes so icons don't hang half-outside the facade wall
        return (
            point_in_polygon(x + inward_margin, y, poly)
            and point_in_polygon(x - inward_margin, y, poly)
            and point_in_polygon(x, y + inward_margin, poly)
            and point_in_polygon(x, y - inward_margin, poly)
        )

    if _inside_with_margin(px, py):
        return (px, py)

    # Pick a guaranteed-inside anchor: prefer room center if inside, else building interior centroid
    xmin, ymin, xmax, ymax = floor.bounds
    fallback_c = (0.5 * (xmin + xmax), 0.5 * (ymin + ymax))
    if anchor_x is not None and anchor_y is not None and point_in_polygon(anchor_x, anchor_y, poly):
        ax, ay = anchor_x, anchor_y
    else:
        ax, ay = _polygon_interior_centroid(poly, fallback_c)

    # Binary-search along segment (anchor -> target) for deepest valid interior point
    lo, hi = 0.0, 1.0
    best = (ax, ay)
    for _ in range(12):
        t = 0.5 * (lo + hi)
        cx = ax + (px - ax) * t
        cy = ay + (py - ay) * t
        if _inside_with_margin(cx, cy):
            best = (cx, cy)
            lo = t
        else:
            hi = t
    return best


def _pull_inside_room(px: float, py: float, room: RoomZone) -> Tuple[float, float]:
    """If a user highlighted an exact room boundary (polygon or rect), ensure candidate stays inside it."""
    if room.source != "manual" or not (room.polygon or room.bbox):
        return (px, py)
    if room.contains_point(px, py):
        return (px, py)
    # Binary-search pull toward room centroid (x, y) until inside
    lo, hi = 0.0, 1.0
    best = (room.x, room.y)
    for _ in range(10):
        t = 0.5 * (lo + hi)
        cx = room.x + (px - room.x) * t
        cy = room.y + (py - room.y) * t
        if room.contains_point(cx, cy):
            best = (cx, cy)
            lo = t
        else:
            hi = t
    return best


def _choose_device_position(
    room: RoomZone,
    symbol_key: str,
    floor: FloorSheet,
    occupied: List[Tuple[float, float]],
) -> Tuple[float, float]:
    """Compute a clean, non-overlapping world position inside/near a room based on engineering rules.

    - Keypads / Screens / Push Buttons: placed on the RIGHT side of the room's door (90% architectural standard).
    - Curtains / Shutters / AC: placed toward exterior perimeter wall.
    - Safety Sensors (Water/Gas): corner/perimeter placement.
    - Ceiling / AV devices: interior placement.
    Respects user-highlighted room polygons/rects when present.
    """
    sym = max(4.0, floor.symbol_scale_world)
    xmin, ymin, xmax, ymax = floor.bounds
    span = max(xmax - xmin, ymax - ymin, 100.0)
    plan_cx = 0.5 * (xmin + xmax)
    plan_cy = 0.5 * (ymin + ymax)

    if room.bbox:
        rw = max(sym * 2.0, (room.bbox[2] - room.bbox[0]) * 0.5)
        rh = max(sym * 2.0, (room.bbox[3] - room.bbox[1]) * 0.5)
    else:
        rw = rh = max(sym * 2.5, span * 0.04)

    bx, by = room.x, room.y

    if symbol_key in SCREEN_KEYS or symbol_key in ("switch_display_4g", "pushbutton_4g", "pushbutton_2g", "dry_contact", "door_lock"):
        dr = _find_best_door_for_room(room, floor.doors, max_dist=max(rw, rh) * 3.2)
        if dr is not None:
            bx, by = _right_side_of_door_position(room, dr, sym)
        else:
            # No detected door: place on right-hand side of entry-facing wall
            ang = math.atan2(plan_cy - room.y, plan_cx - room.x)
            # Inward vector from wall into room is (-cos, -sin); right-hand offset is (-sin, cos)
            bx = room.x + math.cos(ang) * rw * 0.65 - math.sin(ang) * sym * 0.9
            by = room.y + math.sin(ang) * rh * 0.65 + math.cos(ang) * sym * 0.9
    elif symbol_key == "shutter_motor":
        snapped_outer = None
        if floor.walls:
            from wall_detector import find_nearest_outer_wall_point
            snapped_outer = find_nearest_outer_wall_point(room.x, room.y, floor.walls, max_dist=max(rw, rh) * 3.0)
        has_outer = bool(floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3)
        if snapped_outer is not None:
            ox_w, oy_w = snapped_outer
            ux_out = ox_w - room.x
            uy_out = oy_w - room.y
            dl = math.hypot(ux_out, uy_out)
            if dl < 1e-4:
                ux_out, uy_out = ox_w - plan_cx, oy_w - plan_cy
                dl = math.hypot(ux_out, uy_out) or 1.0
            ux_out, uy_out = ux_out / dl, uy_out / dl
            if has_outer and point_in_polygon(ox_w + ux_out * sym * 0.5, oy_w + uy_out * sym * 0.5, floor.outer_wall_polygon):
                ux_out, uy_out = -ux_out, -uy_out
            bx = ox_w + ux_out * (sym * 0.65)
            by = oy_w + uy_out * (sym * 0.65)
        else:
            ang = math.atan2(room.y - plan_cy, room.x - plan_cx)
            ux_out, uy_out = math.cos(ang), math.sin(ang)
            bx = room.x + ux_out * (rw + sym * 0.65)
            by = room.y + uy_out * (rh + sym * 0.65)

        min_sep = sym * 1.30
        tx, ty = -uy_out, ux_out
        if all(math.hypot(bx - ox, by - oy) >= min_sep for ox, oy in occupied):
            occupied.append((bx, by))
            return (bx, by)
        for step_k in range(1, 14):
            for sgn in (1.0, -1.0):
                cx = bx + tx * (step_k * min_sep * 0.85 * sgn)
                cy = by + ty * (step_k * min_sep * 0.85 * sgn)
                if has_outer and point_in_polygon(cx, cy, floor.outer_wall_polygon):
                    continue
                if any(ez.contains_point(cx, cy, pad=sym * 0.2) for ez in (floor.exclusions or [])):
                    continue
                if all(math.hypot(cx - ox, cy - oy) >= min_sep for ox, oy in occupied):
                    occupied.append((cx, cy))
                    return (cx, cy)
        occupied.append((bx, by))
        return (bx, by)
    elif symbol_key in ("curtain_motor", "rollup_motor", "ir_ac_tx"):
        snapped_outer = None
        if floor.walls:
            from wall_detector import find_nearest_outer_wall_point
            snapped_outer = find_nearest_outer_wall_point(room.x, room.y, floor.walls, max_dist=max(rw, rh) * 2.2)
        if snapped_outer is not None:
            ox_w, oy_w = snapped_outer
            dx_in, dy_in = room.x - ox_w, room.y - oy_w
            dl = math.hypot(dx_in, dy_in) or 1.0
            bx = ox_w + (dx_in / dl) * (sym * 0.75)
            by = oy_w + (dy_in / dl) * (sym * 0.75)
        else:
            ang = math.atan2(room.y - plan_cy, room.x - plan_cx)
            bx = room.x + math.cos(ang) * rw * 0.80
            by = room.y + math.sin(ang) * rh * 0.80
    elif symbol_key in ("flood_detector", "gas_sensor", "gas_valve"):
        bx = room.x - rw * 0.52
        by = room.y + rh * 0.52
    elif symbol_key == "intercom":
        dr = _find_best_door_for_room(room, floor.doors, max_dist=max(rw, rh) * 3.2)
        if dr is not None:
            bx, by = _right_side_of_door_position(room, dr, sym)
        else:
            ang = math.atan2(room.y - plan_cy, room.x - plan_cx)
            bx = room.x + math.cos(ang) * rw * 0.90
            by = room.y + math.sin(ang) * rh * 0.90
    else:
        bx, by = room.x, room.y

    bx, by = _pull_inside_room(bx, by, room)
    margin = sym * 0.45
    bx, by = clamp_inside_outer_wall(bx, by, floor, anchor_x=room.x, anchor_y=room.y, inward_margin=margin)
    has_outer = bool(floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3)

    min_sep = sym * 1.30
    if all(math.hypot(bx - ox, by - oy) >= min_sep for ox, oy in occupied):
        occupied.append((bx, by))
        return (bx, by)

    for ring in range(1, 12):
        r = min_sep * ring * 0.72
        for k in range(8):
            ang = (k * math.pi / 4.0) + (ring * 0.35)
            cx = bx + math.cos(ang) * r
            cy = by + math.sin(ang) * r
            if room.source == "manual" and (room.polygon or room.bbox) and not room.contains_point(cx, cy):
                continue
            if has_outer and not point_in_polygon(cx, cy, floor.outer_wall_polygon):
                continue
            if any(ez.contains_point(cx, cy, pad=margin * 0.5) for ez in (floor.exclusions or [])):
                continue
            if all(math.hypot(cx - ox, cy - oy) >= min_sep for ox, oy in occupied):
                cx, cy = clamp_inside_outer_wall(cx, cy, floor, anchor_x=room.x, anchor_y=room.y, inward_margin=margin * 0.5)
                occupied.append((cx, cy))
                return (cx, cy)

    fx, fy = clamp_inside_outer_wall(bx, by, floor, anchor_x=room.x, anchor_y=room.y, inward_margin=margin * 0.5)
    occupied.append((fx, fy))
    return (fx, fy)


def auto_place_pre_quotation(
    floor: FloorSheet,
    rules: List[StatRule],
    threshold_pct: float = 70.0,
    metric: str = "max",
    clear_existing_auto: bool = True,
    include_ha_panel: bool = True,
) -> List[PlacedDevice]:
    """PRE-QUOTATION MODE: Place statistically recommended devices into every detected room on `floor`.
    Requires detected rooms (no quotation needed).
    """
    if clear_existing_auto:
        floor.devices = [d for d in floor.devices if not d.auto_generated]

    if not floor.rooms:
        return []

    by_room_cat: Dict[str, List[StatRule]] = {}
    for r in rules:
        by_room_cat.setdefault(r.room_category, []).append(r)

    occupied = [(d.x, d.y) for d in floor.devices]
    added: List[PlacedDevice] = []

    for room in floor.rooms:
        rcat = _resolve_stat_category(room)
        room_rules = by_room_cat.get(rcat, [])
        eligible = [r for r in room_rules if r.score(metric) >= threshold_pct]
        if not eligible:
            continue

        # Sort highest probability first; allow at most ONE screen size per room (highest probability wins)
        eligible.sort(key=lambda r: (r.score(metric), r.mid_pct), reverse=True)
        placed_keys_here = {d.symbol_key for d in floor.devices if d.room_name == room.name}
        screen_placed_in_room = any(k in SCREEN_KEYS for k in placed_keys_here)

        for rule in eligible:
            if rule.symbol_key in SCREEN_KEYS:
                if screen_placed_in_room:
                    continue
                screen_placed_in_room = True

            if rule.symbol_key in placed_keys_here:
                continue
            placed_keys_here.add(rule.symbol_key)

            spec = SYMBOL_CATALOG.get(rule.symbol_key, SYMBOL_CATALOG["generic_device"])
            px, py = _choose_device_position(room, rule.symbol_key, floor, occupied)
            dev = PlacedDevice(
                instance_id=new_id("dev"),
                symbol_key=rule.symbol_key,
                label=spec.display_name,
                model_number=spec.default_model,
                x=px,
                y=py,
                room_name=room.name,
                auto_generated=True,
            )
            floor.devices.append(dev)
            added.append(dev)

    # Optionally ensure an HA Panel exists on the floor for immediate auto-wiring
    if include_ha_panel and not any(d.symbol_key == "ha_panel" for d in floor.devices):
        ha_dev = _create_auto_ha_panel(floor, occupied)
        floor.devices.append(ha_dev)
        added.append(ha_dev)

    return added


def auto_place_from_quotation(
    floors: List[FloorSheet],
    quote_items: List[QuoteItem],
    rules: List[StatRule],
    all_floors_devices: List[PlacedDevice],
    metric: str = "max",
    clear_existing_auto: bool = True,
) -> Dict[str, int]:
    """POST-QUOTATION MODE: Distribute remaining quoted BOM quantities across detected rooms
    on `floors` ranked by descending statistical probability from `Smart home statistics.xlsx`.
    Returns dict {floor_name: placed_count}.
    """
    if clear_existing_auto:
        for fl in floors:
            fl.devices = [d for d in fl.devices if not d.auto_generated]

    # Recompute already-placed count per quote_item_id across ALL floors (excluding cleared auto items)
    placed_by_qid: Dict[str, int] = {}
    floor_ids_cleared = {fl.floor_id for fl in floors} if clear_existing_auto else set()
    for d in all_floors_devices:
        if clear_existing_auto and d.auto_generated:
            continue
        if d.quote_item_id:
            placed_by_qid[d.quote_item_id] = placed_by_qid.get(d.quote_item_id, 0) + 1
    # Also count any non-auto devices currently on target floors if not in all_floors_devices
    seen_ids = {d.instance_id for d in all_floors_devices if not (clear_existing_auto and d.auto_generated)}
    for fl in floors:
        for d in fl.devices:
            if d.instance_id not in seen_ids and d.quote_item_id:
                placed_by_qid[d.quote_item_id] = placed_by_qid.get(d.quote_item_id, 0) + 1

    # Index stat probabilities: (room_category, symbol_key) -> score
    prob_map: Dict[Tuple[str, str], float] = {}
    for r in rules:
        k = (r.room_category, r.symbol_key)
        prob_map[k] = max(prob_map.get(k, 0.0), r.score(metric))

    occupied_by_floor: Dict[str, List[Tuple[float, float]]] = {
        fl.floor_id: [(d.x, d.y) for d in fl.devices] for fl in floors
    }
    placed_counts: Dict[str, int] = {fl.name: 0 for fl in floors}

    # Build list of all (floor, room) slots
    room_slots: List[Tuple[FloorSheet, RoomZone, str]] = []
    for fl in floors:
        for rm in fl.rooms:
            room_slots.append((fl, rm, _resolve_stat_category(rm)))

    # Sort quote items so higher-specificity / higher-probability items match rooms first
    def _max_prob_for_item(qi: QuoteItem) -> float:
        return max((prob_map.get((rcat, qi.symbol_key), 0.0) for _fl, _rm, rcat in room_slots), default=0.0)

    ordered_items = sorted(quote_items, key=lambda qi: (_max_prob_for_item(qi), qi.quantity), reverse=True)

    # Track per-room-id placements to avoid name collisions
    room_placed_keys: Dict[str, List[str]] = {}
    for fl in floors:
        for rm in fl.rooms:
            room_placed_keys[rm.room_id] = [d.symbol_key for d in fl.devices if d.room_name == rm.name]

    for qitem in ordered_items:
        if not qitem.included or qitem.quantity <= 0:
            continue
        remaining = qitem.quantity - placed_by_qid.get(qitem.item_id, 0)
        if remaining <= 0:
            continue

        skey = qitem.symbol_key

        # Special handling for HA Panel: 1 per floor (corridor/center)
        if skey == "ha_panel":
            for fl in floors:
                if remaining <= 0:
                    break
                if any(d.symbol_key == "ha_panel" for d in fl.devices):
                    continue
                ha_dev = _create_auto_ha_panel(fl, occupied_by_floor[fl.floor_id], quote_item=qitem)
                fl.devices.append(ha_dev)
                placed_counts[fl.name] += 1
                remaining -= 1
            continue

        # Special handling for Intercom: place at entrance or reception/ground floor
        if skey == "intercom":
            ranked = sorted(
                room_slots,
                key=lambda sr: (
                    2 if sr[1].category == "entrance" else (1 if sr[2] == "reception" else 0),
                    -floors.index(sr[0]),
                ),
                reverse=True,
            )
            if ranked:
                fl, rm, _rcat = ranked[0]
                px, py = _choose_device_position(rm, skey, fl, occupied_by_floor[fl.floor_id])
                fl.devices.append(
                    PlacedDevice(
                        instance_id=new_id("dev"),
                        symbol_key=skey,
                        label=qitem.short_label,
                        model_number=qitem.model_number,
                        x=px,
                        y=py,
                        quote_item_id=qitem.item_id,
                        room_name=rm.name,
                        auto_generated=True,
                    )
                )
                placed_counts[fl.name] += 1
            continue

        if not room_slots:
            continue

        # Score every room slot for this device using Smart home statistics.xlsx
        scored_slots = []
        for fl, rm, rcat in room_slots:
            sc = prob_map.get((rcat, skey), 0.0)
            # Sensible secondary fallback for general field devices if exact room isn't in Excel
            if sc <= 0.0 and skey in ("curtain_motor", "shutter_motor", "ir_ac_tx") and rcat in ("reception", "bedroom", "master_bedroom"):
                sc = 45.0
            scored_slots.append((sc, fl, rm))

        scored_slots.sort(key=lambda t: t[0], reverse=True)

        # Round-robin across positive-probability rooms (1 per room first, then allow 2nd motor/speaker if quota remains)
        max_rounds = 3 if skey in ("curtain_motor", "shutter_motor", "speaker", "ir_ac_tx") else 1
        for rnd in range(max_rounds):
            if remaining <= 0:
                break
            for sc, fl, rm in scored_slots:
                if remaining <= 0:
                    break
                if sc <= 0.0:
                    continue
                keys_in_rm = room_placed_keys.setdefault(rm.room_id, [])
                if skey in SCREEN_KEYS and any(k in SCREEN_KEYS for k in keys_in_rm):
                    continue
                if rnd == 0 and skey in keys_in_rm:
                    continue
                keys_in_rm.append(skey)
                px, py = _choose_device_position(rm, skey, fl, occupied_by_floor[fl.floor_id])
                fl.devices.append(
                    PlacedDevice(
                        instance_id=new_id("dev"),
                        symbol_key=skey,
                        label=qitem.short_label,
                        model_number=qitem.model_number,
                        x=px,
                        y=py,
                        quote_item_id=qitem.item_id,
                        room_name=rm.name,
                        auto_generated=True,
                    )
                )
                placed_counts[fl.name] += 1
                remaining -= 1

    return placed_counts


def _create_auto_ha_panel(
    floor: FloorSheet,
    occupied: List[Tuple[float, float]],
    quote_item: Optional[QuoteItem] = None,
) -> PlacedDevice:
    """Place an HA Panel in a corridor/hallway/entrance if detected, otherwise near floor plan center."""
    xmin, ymin, xmax, ymax = floor.bounds
    cx, cy = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
    for rm in floor.rooms:
        if rm.category in ("corridor", "entrance", "utility"):
            cx, cy = rm.x, rm.y
            break
    cx, cy = clamp_inside_outer_wall(cx, cy, floor, inward_margin=max(4.0, floor.symbol_scale_world) * 0.6)
    occupied.append((cx, cy))
    return PlacedDevice(
        instance_id=new_id("dev"),
        symbol_key="ha_panel",
        label=quote_item.short_label if quote_item else "HA (Home Automation Panel)",
        model_number=quote_item.model_number if quote_item else "KNX-DB",
        x=cx,
        y=cy,
        quote_item_id=quote_item.item_id if quote_item else None,
        room_name="CORRIDOR",
        auto_generated=True,
    )
