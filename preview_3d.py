"""Pure-Data 3D White-Wall & Component Shape Preview Engine (v2.3.0 — Zero PyQt6).

Generates a self-contained interactive HTML viewer from a `FloorSheet` (or standalone Gallery):
  - Triangulated floor slab from `outer_wall_polygon`
  - Pastel-tinted room zone floor plates with labels
  - Extruded matte-white architectural walls with doorway cutouts, window cutouts & lintels
  - Exterior-mounted roller shutters (strictly outside outer wall) & interior curtains
    auto-paired onto shared architectural windows when aligned along the same wall
  - Framed wooden entry doors + dual-sided SL50 smart mortise locks inside punched doorways
  - Automatic 3D staircases inside highlighted stair zones (U-turn half-landing or straight run)
  - Full 3D panning (Orbit/Pan toggle, Right/Middle/Shift-drag, Arrow/WASD keys) in both
    Three.js WebGL and the zero-dependency Offline HTML5 Canvas 3D fallback
  - Real-world 3D hardware shapes for all 41 `SYMBOL_CATALOG` devices + 3D Component Gallery
"""
from __future__ import annotations

import json
import math
import os
from typing import Dict, List, Optional, Tuple

from components_3d import CATEGORY_GROUPS, get_component_3d_spec, serialize_component_catalog
from models import DoorMarker, FloorSheet, PlacedDevice, RoomZone, WallSegment
from symbols import CCTV_KEYS, HEIGHT_140_KEYS, SYMBOL_CATALOG
from theme import get_theme


ZONE_CATEGORY_COLORS: Dict[str, str] = {
    "master_bedroom": "#C7D2FE",
    "bedroom": "#DBEAFE",
    "reception": "#FDE68A",
    "living": "#FEF3C7",
    "dining": "#FED7AA",
    "kitchen": "#BBF7D0",
    "bathroom": "#BAE6FD",
    "corridor": "#E2E8F0",
    "entrance": "#FBCFE8",
    "dressing": "#DDD6FE",
    "office": "#CCFBF1",
    "balcony": "#DCFCE7",
    "utility": "#E5E7EB",
    "circulation": "#CBD5E1",
    "stairs": "#CBD5E1",
    "other": "#F1F5F9",
}

CEILING_DEVICE_KEYS = CCTV_KEYS | {
    "access_point",
    "pir_sensor",
    "presence_sensor",
    "smoke_sensor",
    "speaker",
    "speaker_standalone",
    "outdoor_speaker",
}
LOW_DEVICE_KEYS = {"flood_detector", "water_valve", "gas_valve", "gas_sensor", "socket_220v"}
PANEL_DEVICE_KEYS = {"ha_panel", "network_rack", "nvr", "poe_switch"}
EXTERIOR_MOUNT_KEYS = {"shutter_motor", "cctv_outdoor"}
WINDOW_DEVICE_KEYS = {"curtain_motor", "shutter_motor", "rollup_motor"}


def _point_in_poly_2d(x: float, y: float, poly: List[Tuple[float, float]]) -> bool:
    """Standard ray-casting point-in-polygon check."""
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _resolve_scale_and_origin(floor: FloorSheet) -> Tuple[float, float, float]:
    """Return `(units_per_meter, origin_cx, origin_cy)` centered on the building footprint."""
    pts: List[Tuple[float, float]] = []
    if floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3:
        pts.extend(floor.outer_wall_polygon)
    elif floor.walls:
        for w in floor.walls:
            pts.append((w.x0, w.y0))
            pts.append((w.x1, w.y1))
    else:
        xmin, ymin, xmax, ymax = floor.bounds
        pts = [(xmin, ymin), (xmax, ymax)]

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    span_x = max(1e-3, xmax - xmin)
    span_y = max(1e-3, ymax - ymin)
    cx = 0.5 * (xmin + xmax)
    cy = 0.5 * (ymin + ymax)

    u_per_m = float(floor.units_per_meter or 0.0)
    if u_per_m <= 1e-4:
        u_per_m = max(span_x, span_y) / 16.0
    return (u_per_m, cx, cy)


def _wall_thickness_m(wall: WallSegment, u_per_m: float) -> float:
    raw_th_m = (wall.thickness / u_per_m) if wall.thickness > 0 else (0.22 if wall.is_outer else 0.15)
    return max(0.10, min(0.35, raw_th_m))


def _split_wall_for_openings(
    wall: WallSegment,
    doors: List[DoorMarker],
    extra_openings: List[Tuple[float, float, float, float]],  # (t0_w, t1_w, sill_m, head_m)
    u_per_m: float,
    cx: float,
    cy: float,
    wall_height_m: float,
    door_height_m: float,
) -> List[dict]:
    """Split a wall segment around doorway openings (sill=0) and window openings (sill>0)."""
    dx = wall.x1 - wall.x0
    dy = wall.y1 - wall.y0
    length_w = math.hypot(dx, dy)
    if length_w < 1e-4:
        return []

    th_m = _wall_thickness_m(wall, u_per_m)
    ux, uy = dx / length_w, dy / length_w

    openings: List[Tuple[float, float, float, float]] = []
    # Detected CAD swing doors
    for dr in doors:
        if dr.radius <= 0:
            continue
        vx = dr.x - wall.x0
        vy = dr.y - wall.y0
        proj = vx * ux + vy * uy
        perp = abs(-uy * vx + ux * vy)
        if perp > dr.radius * 0.65:
            continue
        if dr.door_type == "double" and dr.second_hinge is not None:
            hx2, hy2 = dr.second_hinge
            proj2 = (hx2 - wall.x0) * ux + (hy2 - wall.y0) * uy
            a, b = min(proj, proj2), max(proj, proj2)
        else:
            a, b = proj, proj + dr.radius
            if dr.leaf_end is not None:
                lx, ly = dr.leaf_end
                proj_l = (lx - wall.x0) * ux + (ly - wall.y0) * uy
                if abs(proj_l - proj) >= dr.radius * 0.45:
                    a, b = min(proj, proj_l), max(proj, proj_l)
        a = max(0.0, a)
        b = min(length_w, b)
        if b - a >= dr.radius * 0.35:
            openings.append((a, b, 0.0, min(door_height_m, wall_height_m - 0.15)))

    # Window openings + door_lock doorway openings
    for t0, t1, sill_m, head_m in extra_openings:
        a = max(0.0, t0)
        b = min(length_w, t1)
        if b - a >= max(0.18 * u_per_m, 1e-3):
            openings.append((a, b, max(0.0, sill_m), min(head_m, wall_height_m - 0.10)))

    # Sort & merge overlapping openings (prefer wider vertical aperture when merged)
    openings.sort(key=lambda it: it[0])
    merged: List[Tuple[float, float, float, float]] = []
    for a, b, s_y, h_y in openings:
        if merged and a <= merged[-1][1] + 1e-3:
            pa, pb, ps, ph = merged[-1]
            merged[-1] = (pa, max(pb, b), min(ps, s_y), max(ph, h_y))
        else:
            merged.append((a, b, s_y, h_y))

    def _to_m(px: float, py: float) -> Tuple[float, float]:
        return (round((px - cx) / u_per_m, 4), round(-(py - cy) / u_per_m, 4))

    def _make_seg(t0: float, t1: float, y0: float, y1: float, is_lintel: bool = False, is_sill: bool = False) -> Optional[dict]:
        if t1 - t0 < max(0.03 * u_per_m, 1e-3) or y1 - y0 < 0.04:
            return None
        p0 = _to_m(wall.x0 + ux * t0, wall.y0 + uy * t0)
        p1 = _to_m(wall.x0 + ux * t1, wall.y0 + uy * t1)
        return {
            "x0": p0[0],
            "z0": p0[1],
            "x1": p1[0],
            "z1": p1[1],
            "thickness": round(th_m, 4),
            "y0": round(y0, 4),
            "y1": round(y1, 4),
            "is_outer": bool(wall.is_outer),
            "is_lintel": is_lintel,
            "is_sill": is_sill,
        }

    out: List[dict] = []
    cursor = 0.0
    for a, b, sill_y, head_y in merged:
        s_pre = _make_seg(cursor, a, 0.0, wall_height_m)
        if s_pre:
            out.append(s_pre)
        if sill_y > 0.05:
            s_sill = _make_seg(a, b, 0.0, sill_y, is_sill=True)
            if s_sill:
                out.append(s_sill)
        if wall_height_m > head_y + 0.05:
            s_lin = _make_seg(a, b, head_y, wall_height_m, is_lintel=True)
            if s_lin:
                out.append(s_lin)
        cursor = max(cursor, b)
    s_post = _make_seg(cursor, length_w, 0.0, wall_height_m)
    if s_post:
        out.append(s_post)
    return out


def _device_mount_height(symbol_key: str, wall_height_m: float) -> float:
    """Real-world mounting height (meters), preserving v2.1.0 contract."""
    if symbol_key in LOW_DEVICE_KEYS:
        return 0.35
    if symbol_key in HEIGHT_140_KEYS:
        return 1.40
    if symbol_key in PANEL_DEVICE_KEYS:
        return 1.50
    if symbol_key == "ir_ac_tx":
        return max(1.90, min(2.35, round(wall_height_m - 0.35, 3)))
    if symbol_key == "door_lock":
        return 1.09
    if symbol_key == "home_cinema":
        return 0.0
    if symbol_key == "cctv_outdoor":
        return max(1.90, round(wall_height_m - 0.35, 3))
    if symbol_key in CEILING_DEVICE_KEYS:
        return max(1.80, round(wall_height_m - 0.12, 3))
    spec = get_component_3d_spec(symbol_key)
    if spec.mount == "ceiling":
        return max(1.80, round(wall_height_m - 0.12, 3))
    if spec.mount == "floor":
        return 0.0
    return float(spec.default_height_m)


def _snap_device_to_wall(
    dev: PlacedDevice,
    walls: List[WallSegment],
    outer_poly: List[Tuple[float, float]],
    room_centroids: Dict[str, Tuple[float, float]],
    plan_center: Tuple[float, float],
    u_per_m: float,
    cx: float,
    cy: float,
    wall_height_m: float,
) -> dict:
    """Compute wall-snapped 3D placement and return snapping metadata for window/door alignment."""
    spec = get_component_3d_spec(dev.symbol_key)
    x_m = (dev.x - cx) / u_per_m
    z_m = -(dev.y - cy) / u_per_m
    y_m = _device_mount_height(dev.symbol_key, wall_height_m)
    yaw_rad = 0.0
    snapped = False
    wall_idx: Optional[int] = None
    wall_t: float = 0.0
    nx_2d: float = 0.0
    ny_2d: float = 1.0
    th_m: float = 0.18

    is_exterior = dev.symbol_key in EXTERIOR_MOUNT_KEYS
    is_door_centered = dev.symbol_key == "door_lock"

    if spec.mount in ("wall", "window_wall", "panel") and walls:
        prefer_outer = is_exterior or spec.mount == "window_wall"
        max_snap = (2.4 if is_exterior else 1.25) * u_per_m
        outer_indices = [i for i, w in enumerate(walls) if w.is_outer]
        candidate_indices = outer_indices if (is_exterior and outer_indices) else list(range(len(walls)))

        best_score = float("inf")
        best_idx = None
        best_proj = 0.0
        best_pt = (0.0, 0.0)
        best_u = (1.0, 0.0)
        best_len = 1.0

        for wi in candidate_indices:
            w = walls[wi]
            dx = w.x1 - w.x0
            dy = w.y1 - w.y0
            length_w = math.hypot(dx, dy)
            if length_w < 1e-4:
                continue
            ux, uy = dx / length_w, dy / length_w
            margin = min(0.22 * u_per_m, length_w * 0.16)
            proj = (dev.x - w.x0) * ux + (dev.y - w.y0) * uy
            t = max(margin, min(length_w - margin, proj))
            px = w.x0 + ux * t
            py = w.y0 + uy * t
            dist = math.hypot(dev.x - px, dev.y - py)
            if dist > max_snap:
                continue
            score = dist * (0.76 if (prefer_outer and w.is_outer) else 1.0)
            if score < best_score:
                best_score = score
                best_idx = wi
                best_proj = t
                best_pt = (px, py)
                best_u = (ux, uy)
                best_len = length_w

        if best_idx is not None:
            w = walls[best_idx]
            px, py = best_pt
            ux, uy = best_u
            th_m = _wall_thickness_m(w, u_per_m)
            # Candidate unit normal perpendicular to wall
            nx_2d, ny_2d = -uy, ux

            if is_exterior:
                # Force OUTWARD normal strictly away from building interior
                probe = max(0.35 * u_per_m, th_m * u_per_m * 0.8)
                p_pos_in = _point_in_poly_2d(px + nx_2d * probe, py + ny_2d * probe, outer_poly) if len(outer_poly) >= 3 else None
                p_neg_in = _point_in_poly_2d(px - nx_2d * probe, py - ny_2d * probe, outer_poly) if len(outer_poly) >= 3 else None
                if p_pos_in is True and p_neg_in is False:
                    nx_2d, ny_2d = -nx_2d, -ny_2d
                elif p_pos_in == p_neg_in:
                    # Fallback: away from room centroid or building center
                    ref_x, ref_y = room_centroids.get(dev.room_name, plan_center)
                    if (ref_x - px) * nx_2d + (ref_y - py) * ny_2d > 0.0:
                        nx_2d, ny_2d = -nx_2d, -ny_2d
            else:
                # Interior side: toward device position, or room centroid when on centerline
                vx, vy = dev.x - px, dev.y - py
                side = vx * nx_2d + vy * ny_2d
                if abs(side) < 1e-3 and dev.room_name in room_centroids:
                    rcx, rcy = room_centroids[dev.room_name]
                    side = (rcx - px) * nx_2d + (rcy - py) * ny_2d
                if side < 0.0:
                    nx_2d, ny_2d = -nx_2d, -ny_2d

            nx_3d, nz_3d = nx_2d, -ny_2d
            if is_door_centered:
                surf_offset_m = 0.0
            elif is_exterior:
                surf_offset_m = th_m * 0.5 + 0.008
            else:
                surf_offset_m = th_m * 0.5 + 0.005

            x_m = (px - cx) / u_per_m + nx_3d * surf_offset_m
            z_m = -(py - cy) / u_per_m + nz_3d * surf_offset_m
            yaw_rad = math.atan2(nx_3d, nz_3d)
            snapped = True
            wall_idx = best_idx
            wall_t = best_proj

    return {
        "x": round(x_m, 4),
        "y": round(y_m, 4),
        "z": round(z_m, 4),
        "yaw": round(yaw_rad, 4),
        "snapped": snapped,
        "wall_idx": wall_idx,
        "wall_t": wall_t,
        "nx_2d": nx_2d,
        "ny_2d": ny_2d,
        "th_m": th_m,
    }


def _build_stairs_for_zone(
    rm: RoomZone,
    u_per_m: float,
    cx: float,
    cy: float,
    wall_height_m: float,
) -> Optional[dict]:
    """Generate architectural 3D stair steps + handrails inside a highlighted STAIRS zone."""
    if rm.polygon and len(rm.polygon) >= 3:
        xs = [p[0] for p in rm.polygon]
        ys = [p[1] for p in rm.polygon]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    elif rm.bbox:
        x0, y0, x1, y1 = rm.bbox
    else:
        return None

    def _to_xz(px: float, py: float) -> Tuple[float, float]:
        return ((px - cx) / u_per_m, -(py - cy) / u_per_m)

    p0 = _to_xz(x0, y0)
    p1 = _to_xz(x1, y1)
    min_x, max_x = min(p0[0], p1[0]) + 0.14, max(p0[0], p1[0]) - 0.14
    min_z, max_z = min(p0[1], p1[1]) + 0.14, max(p0[1], p1[1]) - 0.14
    span_x = max_x - min_x
    span_z = max_z - min_z
    if span_x < 0.70 or span_z < 0.70:
        return None

    steps: List[dict] = []
    rails: List[dict] = []
    H = max(2.2, float(wall_height_m))

    long_is_x = span_x >= span_z
    L = span_x if long_is_x else span_z
    W = span_z if long_is_x else span_x

    def _add_box(cx_m: float, cy_m: float, cz_m: float, bx: float, by: float, bz: float, is_landing: bool = False) -> None:
        steps.append({
            "x": round(cx_m, 4),
            "y": round(cy_m, 4),
            "z": round(cz_m, 4),
            "w": round(bx, 4),
            "h": round(by, 4),
            "d": round(bz, 4),
            "is_landing": is_landing,
        })

    def _emit_local(u: float, y_top: float, v: float, du: float, dy: float, dv: float, is_landing: bool = False) -> None:
        # Map local (u along L from 0..L, v across W from 0..W) to 3D (x, z)
        if long_is_x:
            _add_box(min_x + u, y_top - dy * 0.5, min_z + v, du, dy, dv, is_landing=is_landing)
        else:
            _add_box(min_x + v, y_top - dy * 0.5, min_z + u, dv, dy, du, is_landing=is_landing)

    if W >= 1.65 and (W / max(L, 1e-3)) >= 0.58:
        # U-turn half-landing staircase
        landing_d = max(0.85, min(1.15, L * 0.30))
        run_len = max(0.80, L - landing_d)
        gap = 0.08
        fw = (W - gap) * 0.5
        n_flight = 7
        tread = run_len / n_flight
        riser = H / (n_flight * 2)
        for i in range(n_flight):
            y_t = riser * (i + 1)
            _emit_local((i + 0.5) * tread, y_t, fw * 0.5, tread, y_t, fw)
        # Half-landing
        _emit_local(run_len + landing_d * 0.5, H * 0.5, W * 0.5, landing_d, 0.16, W, is_landing=True)
        # Return flight (rising from H/2 -> H back toward u=0)
        for i in range(n_flight):
            y_t = H * 0.5 + riser * (i + 1)
            u_c = run_len - (i + 0.5) * tread
            _emit_local(u_c, y_t, fw + gap + fw * 0.5, tread, 0.16, fw)
        # Center balustrade rail bars
        for p_u, p_y in ((0.15, 0.90), (run_len - 0.10, H * 0.5 + 0.90)):
            if long_is_x:
                rails.append({"x": round(min_x + p_u, 4), "y": round(p_y, 4), "z": round(min_z + fw + gap * 0.5, 4), "h": 0.90})
            else:
                rails.append({"x": round(min_x + fw + gap * 0.5, 4), "y": round(p_y, 4), "z": round(min_z + p_u, 4), "h": 0.90})
    else:
        # Straight-run staircase (14 risers from 0 -> H)
        n_steps = 14
        tread = L / n_steps
        riser = H / n_steps
        for i in range(n_steps):
            y_t = riser * (i + 1)
            _emit_local((i + 0.5) * tread, y_t, W * 0.5, tread, y_t, W)
        for i in (1, n_steps // 2, n_steps - 1):
            y_t = riser * i
            if long_is_x:
                rails.append({"x": round(min_x + i * tread, 4), "y": round(y_t + 0.45, 4), "z": round(min_z + 0.05, 4), "h": 0.90})
            else:
                rails.append({"x": round(min_x + 0.05, 4), "y": round(y_t + 0.45, 4), "z": round(min_z + i * tread, 4), "h": 0.90})

    return {"room_name": rm.name, "steps": steps, "rails": rails}


def build_3d_scene_data(
    floor: FloorSheet,
    wall_height_m: float = 3.0,
    door_height_m: float = 2.1,
) -> dict:
    """Build pure-data JSON-serializable 3D scene dictionary (metric, centered at origin)."""
    u_per_m, cx, cy = _resolve_scale_and_origin(floor)
    plan_center = (cx, cy)

    def _to_xz(px: float, py: float) -> List[float]:
        return [round((px - cx) / u_per_m, 4), round(-(py - cy) / u_per_m, 4)]

    if floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3:
        slab_poly = [_to_xz(px, py) for px, py in floor.outer_wall_polygon]
    else:
        xmin, ymin, xmax, ymax = floor.bounds
        slab_poly = [_to_xz(xmin, ymin), _to_xz(xmax, ymin), _to_xz(xmax, ymax), _to_xz(xmin, ymax)]

    zones_out: List[dict] = []
    stairs_out: List[dict] = []
    room_centroids: Dict[str, Tuple[float, float]] = {}
    for rm in floor.rooms:
        room_centroids[rm.name] = (rm.x, rm.y)
        if rm.polygon and len(rm.polygon) >= 3:
            zpoly = [_to_xz(px, py) for px, py in rm.polygon]
        elif rm.bbox:
            x0, y0, x1, y1 = rm.bbox
            zpoly = [_to_xz(x0, y0), _to_xz(x1, y0), _to_xz(x1, y1), _to_xz(x0, y1)]
        else:
            continue
        cent = _to_xz(rm.x, rm.y)
        zones_out.append({
            "name": rm.name,
            "category": rm.category,
            "color": ZONE_CATEGORY_COLORS.get(rm.category, "#F1F5F9"),
            "polygon": zpoly,
            "cx": cent[0],
            "cz": cent[1],
        })
        low_nm = (rm.name or "").lower()
        if "stair" in low_nm or "سلم" in low_nm or rm.category == "stairs":
            st = _build_stairs_for_zone(rm, u_per_m, cx, cy, wall_height_m)
            if st:
                stairs_out.append(st)

    # First pass: snap every device to its wall (exteriors for shutters/outdoor CCTV, centered for door_lock)
    devices_out: List[dict] = []
    snaps: List[dict] = []
    for d in floor.devices:
        sym_spec = SYMBOL_CATALOG.get(d.symbol_key, SYMBOL_CATALOG["generic_device"])
        c3d = get_component_3d_spec(d.symbol_key)
        snap = _snap_device_to_wall(
            d,
            floor.walls,
            floor.outer_wall_polygon or [],
            room_centroids,
            plan_center,
            u_per_m,
            cx,
            cy,
            wall_height_m,
        )
        snaps.append(snap)
        devices_out.append({
            "id": d.instance_id,
            "code": sym_spec.code,
            "label": d.label or sym_spec.display_name,
            "title": c3d.title,
            "model": d.model_number or c3d.reference_model,
            "symbol_key": d.symbol_key,
            "category_group": c3d.category_group,
            "mount": c3d.mount,
            "dimensions_m": list(c3d.dimensions_m),
            "color": sym_spec.fill_hex,
            "stroke": sym_spec.stroke_hex,
            "x": snap["x"],
            "y": snap["y"],
            "z": snap["z"],
            "yaw": snap["yaw"],
            "snapped": snap["snapped"],
            "room": d.room_name,
        })

    # Second pass: Same-window alignment for curtain_motor + shutter_motor & wall cutouts
    extra_openings_by_wall: Dict[int, List[Tuple[float, float, float, float]]] = {}
    windows_out: List[dict] = []
    paired_indices: set[int] = set()
    align_tol_w = 1.15 * u_per_m
    win_w_m = 1.35
    sill_y_m = 0.90
    head_y_m = min(2.25, wall_height_m - 0.15)

    def _emit_window_for_wall(wi: int, t_center: float) -> None:
        w = floor.walls[wi]
        dx, dy = w.x1 - w.x0, w.y1 - w.y0
        L = math.hypot(dx, dy)
        if L < 1e-4:
            return
        ux, uy = dx / L, dy / L
        hw = min(win_w_m * u_per_m * 0.5, max(0.30 * u_per_m, L * 0.42))
        t_c = max(hw, min(L - hw, t_center))
        extra_openings_by_wall.setdefault(wi, []).append((t_c - hw, t_c + hw, sill_y_m, head_y_m))
        px = w.x0 + ux * t_c
        py = w.y0 + uy * t_c
        th_m = _wall_thickness_m(w, u_per_m)
        nx_3d, nz_3d = -uy, -ux
        windows_out.append({
            "x": round((px - cx) / u_per_m, 4),
            "z": round(-(py - cy) / u_per_m, 4),
            "yaw": round(math.atan2(nx_3d, nz_3d), 4),
            "width": round((hw * 2.0) / u_per_m, 4),
            "sill_y": round(sill_y_m, 4),
            "head_y": round(head_y_m, 4),
            "thickness": round(th_m, 4),
        })

    def _reposition_on_wall(dev_idx: int, wi: int, t_center: float) -> None:
        w = floor.walls[wi]
        dx, dy = w.x1 - w.x0, w.y1 - w.y0
        L = math.hypot(dx, dy)
        if L < 1e-4:
            return
        ux, uy = dx / L, dy / L
        t_c = max(0.18 * u_per_m, min(L - 0.18 * u_per_m, t_center))
        px = w.x0 + ux * t_c
        py = w.y0 + uy * t_c
        sn = snaps[dev_idx]
        nx_3d, nz_3d = sn["nx_2d"], -sn["ny_2d"]
        is_ext = devices_out[dev_idx]["symbol_key"] in EXTERIOR_MOUNT_KEYS
        offset = sn["th_m"] * 0.5 + (0.008 if is_ext else 0.005)
        devices_out[dev_idx]["x"] = round((px - cx) / u_per_m + nx_3d * offset, 4)
        devices_out[dev_idx]["z"] = round(-(py - cy) / u_per_m + nz_3d * offset, 4)

    # Pair curtain_motor & shutter_motor on the same wall within 1.15 m
    curtain_idxs = [i for i, d in enumerate(devices_out) if d["symbol_key"] == "curtain_motor" and snaps[i]["wall_idx"] is not None]
    shutter_idxs = [i for i, d in enumerate(devices_out) if d["symbol_key"] == "shutter_motor" and snaps[i]["wall_idx"] is not None]
    for ci in curtain_idxs:
        if ci in paired_indices:
            continue
        wi_c = snaps[ci]["wall_idx"]
        t_c = snaps[ci]["wall_t"]
        best_si = None
        best_dt = align_tol_w
        for si in shutter_idxs:
            if si in paired_indices:
                continue
            if snaps[si]["wall_idx"] != wi_c:
                continue
            dt = abs(snaps[si]["wall_t"] - t_c)
            if dt <= best_dt:
                best_dt = dt
                best_si = si
        if best_si is not None:
            t_shared = 0.5 * (t_c + snaps[best_si]["wall_t"])
            _reposition_on_wall(ci, wi_c, t_shared)
            _reposition_on_wall(best_si, wi_c, t_shared)
            _emit_window_for_wall(wi_c, t_shared)
            paired_indices.add(ci)
            paired_indices.add(best_si)

    # Standalone unpaired curtains, shutters & roll-up blinds each get their own window opening
    for idx, d in enumerate(devices_out):
        if idx in paired_indices:
            continue
        wi = snaps[idx]["wall_idx"]
        if wi is None:
            continue
        if d["symbol_key"] in WINDOW_DEVICE_KEYS:
            _emit_window_for_wall(wi, snaps[idx]["wall_t"])
        elif d["symbol_key"] == "door_lock":
            hw = 0.49 * u_per_m
            t_c = snaps[idx]["wall_t"]
            extra_openings_by_wall.setdefault(wi, []).append((t_c - hw, t_c + hw, 0.0, min(2.14, wall_height_m - 0.12)))

    # Extrude walls with all openings (detected CAD doors + windows + door_lock entries)
    walls_out: List[dict] = []
    for wi, w in enumerate(floor.walls):
        walls_out.extend(
            _split_wall_for_openings(
                w,
                floor.doors,
                extra_openings_by_wall.get(wi, []),
                u_per_m,
                cx,
                cy,
                wall_height_m,
                door_height_m,
            )
        )

    return {
        "floor_name": floor.name,
        "wall_height_m": round(float(wall_height_m), 3),
        "door_height_m": round(float(door_height_m), 3),
        "units_per_meter": round(u_per_m, 4),
        "slab_polygon": slab_poly,
        "zones": zones_out,
        "walls": walls_out,
        "windows": windows_out,
        "stairs": stairs_out,
        "devices": devices_out,
        "category_groups": list(CATEGORY_GROUPS),
        "components": serialize_component_catalog(),
    }


def _render_viewer_html(
    scene: dict,
    project_name: str,
    theme_mode: str,
    initial_mode: str = "floor",
    initial_symbol: str = "screen_12in",
) -> str:
    t = get_theme(theme_mode)
    is_dark = str(theme_mode).lower() != "light"
    canvas_bg = "#13161B" if is_dark else "#ECEAF3"
    floor_name = scene.get("floor_name", "Component Gallery")
    title = f"{project_name} — {floor_name} 3D Preview"
    if initial_mode == "gallery":
        title = f"{project_name} — 3D Component Gallery"

    replacements = {
        "__TITLE__": title,
        "__PROJECT__": project_name,
        "__FLOOR__": floor_name,
        "__CANVAS_BG__": canvas_bg,
        "__BG_SURFACE__": t["bg_surface"],
        "__BORDER_DEFAULT__": t["border_default"],
        "__ACCENT_YELLOW__": t["accent_yellow"],
        "__ACCENT_TEXT__": t["accent_text"],
        "__TEXT_PRIMARY__": t["text_primary"],
        "__TEXT_SECONDARY__": t["text_secondary"],
        "__SECONDARY_BTN__": t["secondary_btn"],
        "__TEXT_ON_YELLOW__": t["text_on_yellow"],
        "__IS_DARK__": "true" if is_dark else "false",
        "__WALL_H__": str(scene.get("wall_height_m", 3.0)),
        "__WALL_H_FMT__": f"{float(scene.get('wall_height_m', 3.0)):.1f}m",
        "__WALL_COUNT__": str(len(scene.get("walls", []))),
        "__ZONE_COUNT__": str(len(scene.get("zones", []))),
        "__DEV_COUNT__": str(len(scene.get("devices", []))),
        "__WIN_COUNT__": str(len(scene.get("windows", []))),
        "__COMP_COUNT__": str(len(scene.get("components", {}))),
        "__INITIAL_MODE__": json.dumps(initial_mode),
        "__INITIAL_SYMBOL__": json.dumps(initial_symbol),
        "__SCENE_JSON__": json.dumps(scene, ensure_ascii=False),
    }
    html = _VIEWER_HTML_TEMPLATE
    for key, val in replacements.items():
        html = html.replace(key, val)
    return html


def export_3d_preview_html(
    floor: FloorSheet,
    output_html_path: str,
    project_name: str = "Arc",
    wall_height_m: float = 3.0,
    theme_mode: str = "dark",
) -> str:
    """Write a self-contained interactive 3D white-wall + real component preview HTML file."""
    scene = build_3d_scene_data(floor, wall_height_m=wall_height_m)
    html = _render_viewer_html(scene, project_name=project_name, theme_mode=theme_mode, initial_mode="floor")
    os.makedirs(os.path.dirname(os.path.abspath(output_html_path)), exist_ok=True)
    with open(output_html_path, "w", encoding="utf-8") as f:
        f.write(html)
    return output_html_path


def export_3d_gallery_html(
    output_html_path: str,
    project_name: str = "Arc",
    theme_mode: str = "dark",
    initial_symbol: str = "screen_12in",
) -> str:
    """Write a standalone 3D Component Gallery HTML showroom inspecting all 41 catalog shapes."""
    scene = {
        "floor_name": "Component Gallery",
        "wall_height_m": 3.0,
        "door_height_m": 2.1,
        "units_per_meter": 100.0,
        "slab_polygon": [],
        "zones": [],
        "walls": [],
        "windows": [],
        "stairs": [],
        "devices": [],
        "category_groups": list(CATEGORY_GROUPS),
        "components": serialize_component_catalog(),
    }
    html = _render_viewer_html(
        scene,
        project_name=project_name,
        theme_mode=theme_mode,
        initial_mode="gallery",
        initial_symbol=initial_symbol,
    )
    os.makedirs(os.path.dirname(os.path.abspath(output_html_path)), exist_ok=True)
    with open(output_html_path, "w", encoding="utf-8") as f:
        f.write(html)
    return output_html_path


# ---------------------------------------------------------------------------
# Self-contained Viewer HTML/JS Template (Dual Three.js WebGL + Canvas 3D)
# ---------------------------------------------------------------------------

_VIEWER_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__TITLE__</title>
<script type="importmap">
{
  "imports": {
    "three": "https://unpkg.com/three@0.160.0/build/three.module.js",
    "three/addons/": "https://unpkg.com/three@0.160.0/examples/jsm/"
  }
}
</script>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; overflow: hidden;
    font-family: "Inter", "Segoe UI", Arial, sans-serif;
    background: __CANVAS_BG__; color: __TEXT_PRIMARY__;
    user-select: none;
  }
  #viewport { position: fixed; inset: 0; width: 100vw; height: 100vh; }
  #fallback { position: fixed; inset: 0; width: 100vw; height: 100vh; display: block; cursor: grab; }
  #fallback:active { cursor: grabbing; }
  body.pan-mode #fallback, body.pan-mode #viewport { cursor: move; }

  .mode-switch {
    position: fixed; top: 14px; left: 50%; transform: translateX(-50%); z-index: 30;
    display: flex; gap: 4px; padding: 4px;
    background: __BG_SURFACE__E8; border: 1px solid __BORDER_DEFAULT__;
    border-radius: 999px; backdrop-filter: blur(8px);
    box-shadow: 0 6px 20px rgba(0,0,0,0.32);
  }
  .mode-btn {
    border: none; border-radius: 999px; padding: 6px 14px;
    font-size: 11.5px; font-weight: 700; cursor: pointer;
    background: transparent; color: __TEXT_SECONDARY__;
  }
  .mode-btn.active { background: __ACCENT_YELLOW__; color: __TEXT_ON_YELLOW__; }

  .hud {
    position: fixed; top: 14px; left: 14px; z-index: 25;
    background: __BG_SURFACE__EB; border: 1px solid __BORDER_DEFAULT__;
    border-left: 4px solid __ACCENT_YELLOW__;
    border-radius: 9px; padding: 11px 14px; backdrop-filter: blur(8px);
    width: 274px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.28);
  }
  .hud h1 { margin: 0 0 2px; font-size: 13px; color: __ACCENT_TEXT__; letter-spacing: 0.25px; }
  .hud .sub { font-size: 11px; color: __TEXT_SECONDARY__; margin-bottom: 9px; }
  .ctrl { margin: 6px 0; font-size: 11px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .ctrl span { min-width: 78px; color: __TEXT_SECONDARY__; }
  .ctrl strong { min-width: 34px; text-align: right; color: __TEXT_PRIMARY__; }
  .ctrl input[type="range"] { flex: 1; accent-color: __ACCENT_YELLOW__; }
  .toggles { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 8px; margin: 8px 0; font-size: 11px; }
  .toggles label { display: flex; align-items: center; gap: 5px; cursor: pointer; }
  .btns { display: flex; gap: 5px; margin-top: 8px; }
  button.hud-btn {
    flex: 1; font-size: 10.5px; font-weight: 700; padding: 5px 6px;
    border-radius: 4px; cursor: pointer;
    background: __SECONDARY_BTN__; color: __TEXT_PRIMARY__;
    border: 1px solid __BORDER_DEFAULT__;
  }
  button.hud-btn:hover { border-color: __ACCENT_YELLOW__; }
  button.hud-btn.primary { background: __ACCENT_YELLOW__; color: __TEXT_ON_YELLOW__; border-color: __ACCENT_YELLOW__; }

  .gallery-panel {
    position: fixed; top: 14px; left: 14px; bottom: 48px; width: 292px; z-index: 26;
    display: none; flex-direction: column;
    background: __BG_SURFACE__EE; border: 1px solid __BORDER_DEFAULT__;
    border-left: 4px solid __ACCENT_YELLOW__;
    border-radius: 9px; padding: 11px 12px; backdrop-filter: blur(8px);
    box-shadow: 0 8px 24px rgba(0,0,0,0.32);
  }
  .gallery-panel h1 { margin: 0 0 2px; font-size: 13px; color: __ACCENT_TEXT__; }
  .gallery-panel .sub { font-size: 11px; color: __TEXT_SECONDARY__; margin-bottom: 8px; }
  .cat-pills { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 8px; }
  .cat-pill {
    font-size: 9.5px; font-weight: 700; padding: 3px 7px; border-radius: 999px;
    cursor: pointer; border: 1px solid __BORDER_DEFAULT__;
    background: __SECONDARY_BTN__; color: __TEXT_SECONDARY__;
  }
  .cat-pill.active { background: __ACCENT_YELLOW__; color: __TEXT_ON_YELLOW__; border-color: __ACCENT_YELLOW__; }
  .comp-list { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; padding-right: 2px; }
  .comp-item {
    padding: 7px 9px; border-radius: 6px; cursor: pointer;
    border: 1px solid transparent; background: rgba(255,255,255,0.03);
    transition: background 0.12s, border-color 0.12s;
  }
  .comp-item:hover { border-color: __BORDER_DEFAULT__; background: rgba(255,255,255,0.06); }
  .comp-item.active { border-color: __ACCENT_YELLOW__; background: rgba(235,98,46,0.16); }
  .comp-item .name { font-size: 11px; font-weight: 700; color: __TEXT_PRIMARY__; }
  .comp-item .meta { font-size: 9.5px; color: __TEXT_SECONDARY__; margin-top: 1px; }
  .gallery-footer { display: flex; gap: 5px; margin-top: 8px; align-items: center; font-size: 10.5px; }

  .inspector {
    position: fixed; right: 14px; bottom: 48px; width: 274px; z-index: 25;
    display: none;
    background: __BG_SURFACE__EE; border: 1px solid __BORDER_DEFAULT__;
    border-top: 3px solid __ACCENT_YELLOW__;
    border-radius: 9px; padding: 11px 13px; backdrop-filter: blur(8px);
    box-shadow: 0 8px 24px rgba(0,0,0,0.30);
  }
  .inspector h2 { margin: 0 0 2px; font-size: 12.5px; color: __ACCENT_TEXT__; }
  .inspector .model { font-size: 10.5px; color: __TEXT_SECONDARY__; margin-bottom: 8px; }
  .kv { display: flex; justify-content: space-between; font-size: 10.5px; padding: 2px 0; border-bottom: 1px solid rgba(148,163,184,0.14); }
  .kv span { color: __TEXT_SECONDARY__; }
  .kv strong { color: __TEXT_PRIMARY__; text-align: right; }

  .stats {
    position: fixed; bottom: 12px; left: 14px; z-index: 20;
    background: __BG_SURFACE__DF; border: 1px solid __BORDER_DEFAULT__;
    border-radius: 6px; padding: 5px 10px; font-size: 11px; color: __TEXT_SECONDARY__;
  }
  .engine-badge {
    position: fixed; bottom: 12px; right: 14px; z-index: 20;
    background: __BG_SURFACE__DF; border: 1px solid __BORDER_DEFAULT__;
    border-radius: 6px; padding: 5px 10px; font-size: 10.5px; font-weight: 700; color: __ACCENT_TEXT__;
  }
</style>
</head>
<body>
<canvas id="fallback"></canvas>
<div id="viewport" style="display:none;"></div>

<div class="mode-switch">
  <button id="btnModeFloor" class="mode-btn">Floor Plan 3D</button>
  <button id="btnModeGallery" class="mode-btn">3D Component Gallery</button>
</div>

<div class="hud" id="floorHud">
  <h1>Arc 3D White-Wall Preview</h1>
  <div class="sub">__PROJECT__ &bull; __FLOOR__</div>
  <div class="ctrl">
    <span>Wall Height</span>
    <input id="rngHeight" type="range" min="2.2" max="4.5" step="0.1" value="__WALL_H__">
    <strong id="lblHeight">__WALL_H_FMT__</strong>
  </div>
  <div class="ctrl">
    <span>Device Scale</span>
    <input id="rngScale" type="range" min="1.0" max="3.0" step="0.1" value="1.0">
    <strong id="lblScale">1.0x</strong>
  </div>
  <div class="toggles">
    <label><input id="chkInterior" type="checkbox" checked> Interior Walls</label>
    <label><input id="chkZones" type="checkbox" checked> Zones &amp; Labels</label>
    <label><input id="chkDevices" type="checkbox" checked> 3D Devices</label>
    <label><input id="chkEdges" type="checkbox" checked> Crisp Edges</label>
  </div>
  <div class="btns">
    <button id="btnOrbitMode" class="hud-btn primary">Orbit</button>
    <button id="btnPanMode" class="hud-btn">Pan</button>
  </div>
  <div class="btns">
    <button id="btnIso" class="hud-btn">Isometric</button>
    <button id="btnTop" class="hud-btn">Top View</button>
    <button id="btnReset" class="hud-btn">Reset</button>
  </div>
</div>

<div class="gallery-panel" id="galleryPanel">
  <h1>3D Component Gallery</h1>
  <div class="sub">__COMP_COUNT__ real-scale hardware models</div>
  <div class="cat-pills" id="catPills"></div>
  <div class="comp-list" id="compList"></div>
  <div class="gallery-footer">
    <label style="display:flex;align-items:center;gap:4px;cursor:pointer;flex:1;">
      <input id="chkAutoSpin" type="checkbox" checked> Spin
    </label>
    <button id="btnGalPan" class="hud-btn" style="flex:0 0 auto;padding:4px 8px;">Pan</button>
    <button id="btnGalReset" class="hud-btn" style="flex:0 0 auto;padding:4px 8px;">Reset</button>
  </div>
</div>

<div class="inspector" id="inspectorCard">
  <h2 id="insTitle">Component</h2>
  <div class="model" id="insModel">Model</div>
  <div class="kv"><span>Symbol</span><strong id="insCode">-</strong></div>
  <div class="kv"><span>Mount</span><strong id="insMount">-</strong></div>
  <div class="kv"><span>Dimensions</span><strong id="insDims">-</strong></div>
  <div class="kv" id="rowRoom"><span>Room</span><strong id="insRoom">-</strong></div>
  <div class="kv" id="rowHeight"><span>Height</span><strong id="insHeight">-</strong></div>
  <div class="btns" id="insFloorBtns">
    <button id="btnFocusDev" class="hud-btn primary">Focus Close-Up</button>
    <button id="btnOpenInGal" class="hud-btn">Open in Gallery</button>
  </div>
</div>

<div class="stats" id="statsBar">
  __WALL_COUNT__ wall prisms &bull; __WIN_COUNT__ windows &bull; __ZONE_COUNT__ zones &bull; __DEV_COUNT__ devices &bull; Right/Shift-drag or Pan mode to pan
</div>
<div class="engine-badge" id="engineBadge">Offline Canvas 3D</div>

<script>
const SCENE = __SCENE_JSON__;
const IS_DARK = __IS_DARK__;
const INITIAL_MODE = __INITIAL_MODE__;
const INITIAL_SYMBOL = __INITIAL_SYMBOL__;

const COMPONENTS = SCENE.components || {};
const COMPONENT_KEYS = Object.keys(COMPONENTS);

const state = {
  mode: INITIAL_MODE === 'gallery' ? 'gallery' : 'floor',
  dragMode: 'orbit', // 'orbit' | 'pan'
  wallHeight: SCENE.wall_height_m || 3.0,
  componentScale: 1.0,
  showInterior: true,
  showZones: true,
  showDevices: true,
  showEdges: true,
  autoSpin: true,
  selectedCategory: 'All',
  selectedSymbol: COMPONENTS[INITIAL_SYMBOL] ? INITIAL_SYMBOL : (COMPONENT_KEYS[0] || 'generic_device'),
  selectedDevice: null,
  yaw: 0.72,
  pitch: 0.56,
  zoom: 1.0,
  panX: 0,
  panY: 0,
  galYaw: 0.52,
  galPitch: 0.24,
  galZoom: 1.0,
  galPanX: 0,
  galPanY: 0,
};

function computeExtent() {
  let maxR = 6.0;
  for (const p of SCENE.slab_polygon || []) {
    maxR = Math.max(maxR, Math.hypot(p[0], p[1]));
  }
  for (const w of SCENE.walls || []) {
    maxR = Math.max(maxR, Math.hypot(w.x0, w.z0), Math.hypot(w.x1, w.z1));
  }
  return maxR;
}
const SCENE_RADIUS = computeExtent();

// ===================== PROCEDURAL CANVAS TEXTURES =====================
const TEX_CACHE = {};
function getProceduralCanvas(name) {
  if (!name) return null;
  if (TEX_CACHE[name]) return TEX_CACHE[name];
  const c = document.createElement('canvas');
  c.width = 256; c.height = 256;
  const g = c.getContext('2d');

  if (name === 'akubela_4in') {
    g.fillStyle = '#080A0E'; g.fillRect(0, 0, 256, 256);
    const grd = g.createRadialGradient(132, 128, 12, 128, 128, 100);
    grd.addColorStop(0, '#D95A2B'); grd.addColorStop(0.45, '#7C3220');
    grd.addColorStop(0.75, '#252B66'); grd.addColorStop(1, '#080A0E');
    g.fillStyle = grd; g.beginPath(); g.arc(128, 130, 92, 0, Math.PI * 2); g.fill();
    g.strokeStyle = 'rgba(255,155,95,0.45)'; g.lineWidth = 4;
    for (let i = 0; i < 6; i++) {
      g.beginPath(); g.ellipse(128, 126 + i * 6, 74 - i * 7, 36 - i * 2, -0.35 + i * 0.14, 0, Math.PI * 2); g.stroke();
    }
    g.fillStyle = 'rgba(255,255,255,0.92)'; g.font = '300 58px Inter, Arial'; g.textAlign = 'center';
    g.fillText('23', 128, 114); g.fillText('06', 128, 168);
    g.fillStyle = 'rgba(226,232,240,0.65)'; g.font = '500 16px Inter, Arial';
    g.fillText('May 3  Tuesday', 128, 204);
  } else if (name === 'akubela_pro') {
    g.fillStyle = '#12161E'; g.fillRect(0, 0, 256, 256);
    g.fillStyle = '#191E28'; g.fillRect(0, 0, 42, 256);
    g.fillStyle = '#2563EB'; g.beginPath(); g.arc(21, 30, 11, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#94A3B8';
    for (let y = 66; y < 220; y += 34) g.fillRect(14, y, 14, 14);
    const blueCard = g.createLinearGradient(52, 24, 148, 152);
    blueCard.addColorStop(0, '#3B82F6'); blueCard.addColorStop(1, '#1D4ED8');
    g.fillStyle = blueCard; g.fillRect(52, 24, 96, 130);
    g.fillStyle = '#FACC15'; g.beginPath(); g.arc(128, 58, 14, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#FFFFFF'; g.font = '600 30px Inter, Arial'; g.fillText('08:36', 58, 66);
    g.font = '500 18px Inter, Arial'; g.fillStyle = '#FDE68A'; g.fillText('17 C', 58, 118);
    g.font = '400 12px Inter, Arial'; g.fillStyle = '#E2E8F0'; g.fillText('Sunny', 58, 138);
    g.fillStyle = '#1E293B'; g.fillRect(156, 24, 90, 62);
    g.fillStyle = '#EB622E'; g.fillRect(166, 48, 28, 28);
    g.fillStyle = '#1E293B'; g.fillRect(156, 94, 42, 60);
    g.fillStyle = '#2563EB'; g.fillRect(204, 94, 42, 60);
    g.fillStyle = '#1F2937'; g.fillRect(52, 164, 96, 72);
    g.fillStyle = '#38BDF8'; g.font = '600 18px Inter, Arial'; g.fillText('32%', 64, 212);
    g.fillStyle = '#1F2937'; g.fillRect(156, 164, 90, 72);
    g.fillStyle = '#EC4899'; g.beginPath(); g.arc(201, 200, 14, 0, Math.PI * 2); g.fill();
  } else if (name === 'multis_lcd') {
    g.fillStyle = '#363940'; g.fillRect(0, 0, 256, 256);
    g.strokeStyle = 'rgba(255,255,255,0.035)'; g.lineWidth = 1;
    for (let x = 0; x < 256; x += 3) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, 256); g.stroke(); }
    g.fillStyle = '#0B0E14'; g.fillRect(18, 18, 220, 82);
    g.strokeStyle = '#64748B'; g.lineWidth = 2; g.strokeRect(18, 18, 220, 82);
    g.fillStyle = '#E2F5FF'; g.font = '600 42px monospace'; g.textAlign = 'center';
    g.fillText('24.0 C', 128, 73);
    g.fillStyle = 'rgba(241,245,249,0.86)';
    for (let r = 0; r < 4; r++) {
      const yy = 128 + r * 30;
      g.beginPath(); g.arc(62, yy, 6, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.arc(130, yy, 6, 0, Math.PI * 2); g.fill();
      g.fillRect(198, yy - 6, 4, 12);
    }
    g.font = '700 11px Inter, Arial'; g.fillText('Panasonic', 128, 246);
  } else if (name === 'multis_4g' || name === 'multis_2g') {
    g.fillStyle = '#3D414A'; g.fillRect(0, 0, 256, 256);
    g.strokeStyle = 'rgba(255,255,255,0.04)'; g.lineWidth = 1;
    for (let x = 0; x < 256; x += 3) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, 256); g.stroke(); }
    g.fillStyle = 'rgba(248,250,252,0.82)';
    const rows = name === 'multis_4g' ? [56, 108, 160, 210] : [92, 168];
    for (const yy of rows) {
      g.beginPath(); g.arc(68, yy, 7, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.arc(146, yy, 7, 0, Math.PI * 2); g.fill();
      g.fillRect(204, yy - 7, 4, 14);
    }
  } else if (name === 'smoke_grille') {
    g.fillStyle = '#F8FAFC'; g.fillRect(0, 0, 256, 256);
    g.fillStyle = '#334155';
    for (let y = 14; y < 256; y += 14) {
      for (let x = 14; x < 256; x += 14) {
        const d = Math.hypot(x - 128, y - 128);
        if (d < 52 || d > 116) continue;
        g.beginPath(); g.arc(x, y, 2.4, 0, Math.PI * 2); g.fill();
      }
    }
  } else if (name === 'speaker_grille') {
    g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, 256, 256);
    g.fillStyle = '#475569';
    for (let row = 0; row < 38; row++) {
      const y = 8 + row * 6.6;
      const off = (row % 2) * 3.3;
      for (let x = 8 + off; x < 252; x += 6.6) {
        if (Math.hypot(x - 128, y - 128) > 120) continue;
        g.beginPath(); g.arc(x, y, 1.35, 0, Math.PI * 2); g.fill();
      }
    }
    // Center brushed silver emblem
    g.fillStyle = '#CBD5E1'; g.beginPath(); g.arc(128, 128, 11, 0, Math.PI * 2); g.fill();
    g.strokeStyle = '#64748B'; g.lineWidth = 1.5; g.stroke();
  } else if (name === 'echo_mesh') {
    g.fillStyle = '#181B20'; g.fillRect(0, 0, 256, 256);
    g.fillStyle = '#2A3038';
    for (let y = 4; y < 256; y += 8) {
      const off = ((y / 8) % 2) * 4;
      for (let x = off; x < 256; x += 8) {
        g.beginPath(); g.arc(x, y, 1.7, 0, Math.PI * 2); g.fill();
      }
    }
  } else if (name === 'split_ac_front') {
    const grd = g.createLinearGradient(0, 0, 0, 256);
    grd.addColorStop(0, '#F1F5F9'); grd.addColorStop(0.25, '#FFFFFF');
    grd.addColorStop(0.85, '#F8FAFC'); grd.addColorStop(1, '#E2E8F0');
    g.fillStyle = grd; g.fillRect(0, 0, 256, 256);
    // Subtle lower louver line
    g.fillStyle = '#CBD5E1'; g.fillRect(0, 224, 256, 4);
    // Glowing white digital LED '26' readout
    g.fillStyle = 'rgba(15,23,42,0.06)'; g.fillRect(102, 108, 52, 42);
    g.fillStyle = '#38BDF8'; g.font = '700 28px monospace'; g.textAlign = 'center';
    g.fillText('26', 128, 139);
    // Clean minimal brand mark at left corner
    g.fillStyle = '#1E293B'; g.font = '700 13px Inter, Arial'; g.textAlign = 'left';
    g.fillText('iPAC', 18, 206);
  } else if (name === 'wood_door') {
    // Rich warm walnut grain with 4 horizontal left grooves & 2 vertical right accent slats
    const bg = g.createLinearGradient(0, 0, 256, 0);
    bg.addColorStop(0, '#9A724E'); bg.addColorStop(0.5, '#A97F58'); bg.addColorStop(1, '#8F6946');
    g.fillStyle = bg; g.fillRect(0, 0, 256, 256);
    // Subtle horizontal grain lines on left section
    for (let y = 0; y < 256; y += 3) {
      g.fillStyle = (y % 6 === 0) ? 'rgba(65,38,18,0.08)' : 'rgba(255,224,185,0.06)';
      g.fillRect(0, y, 166, 2);
    }
    // Vertical grain lines on right accent stiles
    for (let x = 166; x < 256; x += 3) {
      g.fillStyle = (x % 6 === 0) ? 'rgba(65,38,18,0.10)' : 'rgba(255,224,185,0.07)';
      g.fillRect(x, 0, 2, 212);
    }
    // Dark recessed panel grooves matching reference door photo
    g.fillStyle = '#533822';
    g.fillRect(166, 0, 3, 214);
    g.fillRect(212, 0, 3, 214);
    for (const gy of [54, 108, 162]) g.fillRect(0, gy, 166, 2.5);
    g.fillRect(0, 212, 256, 3);
    g.fillRect(0, 234, 256, 2);
  } else if (name === 'cinema_screen') {
    const sky = g.createLinearGradient(0, 0, 0, 175);
    sky.addColorStop(0, '#0F172A'); sky.addColorStop(0.45, '#334155');
    sky.addColorStop(0.8, '#EA580C'); sky.addColorStop(1, '#FDBA74');
    g.fillStyle = sky; g.fillRect(0, 0, 256, 256);
    // Alpine mountain peaks
    g.fillStyle = '#1E293B';
    g.beginPath(); g.moveTo(0, 200); g.lineTo(54, 118); g.lineTo(96, 152);
    g.lineTo(148, 86); g.lineTo(205, 148); g.lineTo(256, 122); g.lineTo(256, 256); g.lineTo(0, 256); g.closePath(); g.fill();
    // Sunlit ridge highlight
    g.fillStyle = 'rgba(251,146,60,0.45)';
    g.beginPath(); g.moveTo(148, 86); g.lineTo(176, 140); g.lineTo(140, 152); g.closePath(); g.fill();
    // Dark foreground lake reflection
    g.fillStyle = '#090C12'; g.fillRect(0, 206, 256, 50);
  } else if (name === 'bw_center') {
    g.fillStyle = '#F8FAFC'; g.fillRect(0, 0, 256, 256);
    g.strokeStyle = '#CBD5E1'; g.lineWidth = 4; g.strokeRect(4, 4, 248, 248);
    // Dual woofers + center tweeter
    for (const cx of [58, 198]) {
      g.fillStyle = '#1E293B'; g.beginPath(); g.arc(cx, 128, 44, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#475569'; g.beginPath(); g.arc(cx, 128, 30, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#0F172A'; g.beginPath(); g.arc(cx, 128, 11, 0, Math.PI * 2); g.fill();
    }
    g.fillStyle = '#CBD5E1'; g.beginPath(); g.arc(128, 128, 18, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#0F172A'; g.beginPath(); g.arc(128, 128, 10, 0, Math.PI * 2); g.fill();
  } else if (name === 'intercom_front') {
    g.fillStyle = '#0D1117'; g.fillRect(0, 0, 256, 128);
    const sil = g.createLinearGradient(0, 128, 0, 256);
    sil.addColorStop(0, '#CBD5E1'); sil.addColorStop(1, '#94A3B8');
    g.fillStyle = sil; g.fillRect(0, 128, 256, 128);
    g.fillStyle = '#1E293B'; g.fillRect(48, 224, 160, 8);
    g.fillStyle = '#38BDF8'; g.beginPath(); g.arc(128, 178, 24, 0, Math.PI * 2); g.stroke();
  } else if (name === 'rack_front') {
    g.fillStyle = '#0F172A'; g.fillRect(0, 0, 256, 256);
    for (let b = 0; b < 4; b++) {
      const y = 18 + b * 58;
      g.fillStyle = '#1E293B'; g.fillRect(14, y, 228, 42);
      g.strokeStyle = '#334155'; g.strokeRect(14, y, 228, 42);
      for (let p = 0; p < 10; p++) {
        g.fillStyle = p % 3 === 0 ? '#22C55E' : '#38BDF8';
        g.fillRect(26 + p * 18, y + 12, 10, 6);
        g.fillStyle = '#020617'; g.fillRect(26 + p * 18, y + 22, 12, 10);
      }
    }
  } else if (name === 'ha_panel_front') {
    g.fillStyle = '#E2E8F0'; g.fillRect(0, 0, 256, 256);
    g.strokeStyle = '#94A3B8'; g.lineWidth = 4; g.strokeRect(12, 12, 232, 232);
    g.fillStyle = '#EB622E'; g.fillRect(26, 26, 10, 204);
    g.fillStyle = '#0F172A'; g.font = '800 22px Inter, Arial'; g.fillText('ARC KNX', 52, 62);
    g.fillStyle = '#64748B'; g.font = '600 12px Inter, Arial'; g.fillText('HA PANEL / DB', 52, 82);
  } else if (name === 'amp_86_front') {
    g.fillStyle = '#0B0F17'; g.fillRect(0, 0, 256, 256);
    g.fillStyle = '#6D28D9'; g.fillRect(24, 28, 208, 120);
    g.fillStyle = '#FFFFFF'; g.font = '700 26px Inter, Arial'; g.textAlign = 'center'; g.fillText('BT AUDIO', 128, 98);
    g.fillStyle = '#C084FC'; g.beginPath(); g.arc(128, 198, 24, 0, Math.PI * 2); g.fill();
  } else if (name === 'lock_keypad') {
    g.fillStyle = '#05070A'; g.fillRect(0, 0, 256, 256);
    g.fillStyle = 'rgba(255,255,255,0.72)'; g.font = '600 22px Inter, Arial'; g.textAlign = 'center';
    const digits = [['1','2','3'],['4','5','6'],['7','8','9'],['*','0','#']];
    digits.forEach((row, r) => row.forEach((d, col) => g.fillText(d, 64 + col * 64, 58 + r * 46)));
    g.strokeStyle = '#38BDF8'; g.lineWidth = 3; g.beginPath(); g.arc(128, 224, 16, 0, Math.PI * 2); g.stroke();
  }
  TEX_CACHE[name] = c;
  return c;
}

// ===================== MATH HELPERS FOR CANVAS 3D =====================
function eulerXYZMatrix(rx, ry, rz) {
  const cx = Math.cos(rx), sx = Math.sin(rx);
  const cy = Math.cos(ry), sy = Math.sin(ry);
  const cz = Math.cos(rz), sz = Math.sin(rz);
  return [
    [cy * cz, -cy * sz, sy],
    [cx * sz + sx * sy * cz, cx * cz - sx * sy * sz, -sx * cy],
    [sx * sz - cx * sy * cz, sx * cz + cx * sy * sz, cx * cy],
  ];
}
function applyM(m, x, y, z) {
  return [
    m[0][0] * x + m[0][1] * y + m[0][2] * z,
    m[1][0] * x + m[1][1] * y + m[1][2] * z,
    m[2][0] * x + m[2][1] * y + m[2][2] * z,
  ];
}
function parseHexRGB(hex) {
  const h = (hex || '#CBD5E1').replace('#', '');
  const full = h.length === 3 ? h[0]+h[0]+h[1]+h[1]+h[2]+h[2] : h;
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  return [Number.isNaN(r) ? 200 : r, Number.isNaN(g) ? 210 : g, Number.isNaN(b) ? 220 : b];
}
function shadeRGB(hex, nx, ny, nz, alpha, emissiveHex) {
  const nl = Math.hypot(nx, ny, nz) || 1.0;
  const unx = nx / nl, uny = ny / nl, unz = nz / nl;
  const dot = Math.max(0, unx * 0.45 + uny * 0.78 + unz * 0.42);
  const factor = 0.56 + dot * 0.48;
  let [r, g, b] = parseHexRGB(hex);
  r = Math.min(255, Math.round(r * factor));
  g = Math.min(255, Math.round(g * factor));
  b = Math.min(255, Math.round(b * factor));
  if (emissiveHex) {
    const [er, eg, eb] = parseHexRGB(emissiveHex);
    r = Math.min(255, r + Math.round(er * 0.35));
    g = Math.min(255, g + Math.round(eg * 0.35));
    b = Math.min(255, b + Math.round(eb * 0.35));
  }
  return `rgba(${r},${g},${b},${alpha == null ? 1.0 : alpha})`;
}
function hexToRgba(hex, alpha) {
  const [r, g, b] = parseHexRGB(hex);
  return `rgba(${r},${g},${b},${alpha})`;
}

function partToLocalQuads(part, scale) {
  const [px, py, pz] = part.pos;
  const [sx, sy, sz] = part.size;
  const [rx, ry, rz] = part.rot || [0, 0, 0];
  const m = eulerXYZMatrix(rx, ry, rz);
  const xform = (x, y, z) => {
    const t = applyM(m, x, y, z);
    return [(t[0] + px) * scale, (t[1] + py) * scale, (t[2] + pz) * scale];
  };
  const out = [];
  const baseOp = part.opacity == null ? 1 : part.opacity;
  const baseEm = part.emissive || '';

  if (part.kind === 'cylinder' || part.kind === 'cone') {
    const rTop = sx, rBot = sz, hy = sy * 0.5, segs = 16;
    for (let i = 0; i < segs; i++) {
      const a0 = (i / segs) * Math.PI * 2, a1 = ((i + 1) / segs) * Math.PI * 2;
      const ca0 = Math.cos(a0), sa0 = Math.sin(a0), ca1 = Math.cos(a1), sa1 = Math.sin(a1);
      const am = 0.5 * (a0 + a1);
      out.push({
        pts: [xform(rBot*ca0, -hy, rBot*sa0), xform(rBot*ca1, -hy, rBot*sa1), xform(rTop*ca1, hy, rTop*sa1), xform(rTop*ca0, hy, rTop*sa0)],
        n: applyM(m, Math.cos(am), 0, Math.sin(am)), color: part.color, opacity: baseOp, emissive: baseEm, texture: '', noEdge: true,
      });
      if (rTop > 1e-4) {
        out.push({
          pts: [xform(0, hy, 0), xform(rTop*ca0, hy, rTop*sa0), xform(rTop*ca1, hy, rTop*sa1), xform(0, hy, 0)],
          n: applyM(m, 0, 1, 0), color: part.color, opacity: baseOp, emissive: baseEm, texture: '', noEdge: true,
        });
      }
      if (rBot > 1e-4) {
        out.push({
          pts: [xform(0, -hy, 0), xform(rBot*ca1, -hy, rBot*sa1), xform(rBot*ca0, -hy, rBot*sa0), xform(0, -hy, 0)],
          n: applyM(m, 0, -1, 0), color: part.color, opacity: baseOp, emissive: baseEm, texture: '', noEdge: true,
        });
      }
    }
    return out;
  }

  if (part.kind === 'sphere' || part.kind === 'hemisphere') {
    const segs = 14, rings = part.kind === 'hemisphere' ? 5 : 8;
    const maxPhi = part.kind === 'hemisphere' ? Math.PI * 0.5 : Math.PI;
    for (let r = 0; r < rings; r++) {
      const p0 = (r / rings) * maxPhi, p1 = ((r + 1) / rings) * maxPhi;
      const pm = 0.5 * (p0 + p1);
      for (let s = 0; s < segs; s++) {
        const t0 = (s / segs) * Math.PI * 2, t1 = ((s + 1) / segs) * Math.PI * 2;
        const tm = 0.5 * (t0 + t1);
        const pt = (ph, th) => xform(sx * Math.sin(ph) * Math.cos(th), sy * Math.cos(ph), sz * Math.sin(ph) * Math.sin(th));
        out.push({
          pts: [pt(p0, t0), pt(p1, t0), pt(p1, t1), pt(p0, t1)],
          n: applyM(m, Math.sin(pm) * Math.cos(tm), Math.cos(pm), Math.sin(pm) * Math.sin(tm)),
          color: part.color, opacity: baseOp, emissive: baseEm, texture: '', noEdge: true,
        });
      }
    }
    return out;
  }

  if (part.kind === 'ring') {
    const R = sx, rr = Math.max(sy * 1.1, 0.0022), segs = 20;
    for (let i = 0; i < segs; i++) {
      const a0 = (i / segs) * Math.PI * 2, a1 = ((i + 1) / segs) * Math.PI * 2;
      const ca0 = Math.cos(a0), sa0 = Math.sin(a0), ca1 = Math.cos(a1), sa1 = Math.sin(a1);
      out.push({
        pts: [
          xform((R - rr) * ca0, (R - rr) * sa0, rr),
          xform((R + rr) * ca0, (R + rr) * sa0, rr),
          xform((R + rr) * ca1, (R + rr) * sa1, rr),
          xform((R - rr) * ca1, (R - rr) * sa1, rr),
        ],
        n: applyM(m, 0, 0, 1), color: part.color, opacity: baseOp, emissive: baseEm, texture: '', noEdge: true,
      });
    }
    return out;
  }

  const hx = sx * 0.5, hy = sy * 0.5, hz = sz * 0.5;
  const verts = [
    [-hx, -hy, -hz], [hx, -hy, -hz], [hx, hy, -hz], [-hx, hy, -hz],
    [-hx, -hy, hz],  [hx, -hy, hz],  [hx, hy, hz],  [-hx, hy, hz],
  ].map(v => xform(v[0], v[1], v[2]));
  const faceDefs = [
    { idx: [4,5,6,7], n: [0,0,1] },
    { idx: [1,0,3,2], n: [0,0,-1] },
    { idx: [5,1,2,6], n: [1,0,0] },
    { idx: [0,4,7,3], n: [-1,0,0] },
    { idx: [7,6,2,3], n: [0,1,0] },
    { idx: [0,1,5,4], n: [0,-1,0] },
  ];
  const sub = (!part.texture && (sx > 0.35 || sy > 0.35)) ? 4 : 1;
  for (const fd of faceDefs) {
    const rn = applyM(m, fd.n[0], fd.n[1], fd.n[2]);
    const basePts = fd.idx.map(i => verts[i]);
    if (sub === 1) {
      out.push({
        pts: basePts, n: rn, color: part.color, opacity: baseOp, emissive: baseEm,
        texture: fd.n[2] > 0.9 ? (part.texture || '') : '',
      });
    } else {
      const [p0, p1, p2, p3] = basePts;
      const bilerp = (u, v) => [
        (1-u)*(1-v)*p0[0] + u*(1-v)*p1[0] + u*v*p2[0] + (1-u)*v*p3[0],
        (1-u)*(1-v)*p0[1] + u*(1-v)*p1[1] + u*v*p2[1] + (1-u)*v*p3[1],
        (1-u)*(1-v)*p0[2] + u*(1-v)*p1[2] + u*v*p2[2] + (1-u)*v*p3[2],
      ];
      for (let r = 0; r < sub; r++) {
        for (let c = 0; c < sub; c++) {
          const u0 = c / sub, u1 = (c + 1) / sub, v0 = r / sub, v1 = (r + 1) / sub;
          out.push({
            pts: [bilerp(u0, v0), bilerp(u1, v0), bilerp(u1, v1), bilerp(u0, v1)],
            n: rn, color: part.color, opacity: baseOp, emissive: baseEm, texture: '', noEdge: true,
          });
        }
      }
    }
  }
  return out;
}

// ===================== ZERO-DEPENDENCY CANVAS 3D RENDERER =====================
const cv = document.getElementById('fallback');
const ctx = cv.getContext('2d');
let useWebGL = false;
let webglCtrl = null;
let fallbackDeviceHits = [];

function resizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.floor(window.innerWidth * dpr);
  cv.height = Math.floor(window.innerHeight * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (!useWebGL) renderFallback();
}

function projectPt(x, y, z, w, h, fovScale, yaw, pitch, zoom, distBase, cyFrac, panX, panY) {
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  const rx = x * cy - z * sy;
  const rz = x * sy + z * cy;
  const ry = y * cp - rz * sp;
  const depth = -y * sp - rz * cp;
  const dist = distBase / Math.max(0.25, zoom);
  const persp = dist / Math.max(0.35, dist + depth);
  return {
    sx: w * 0.5 + (panX || 0) + rx * fovScale * persp,
    sy: h * cyFrac + (panY || 0) - ry * fovScale * persp,
    depth, persp,
  };
}

function wallBoxFaces(w, hScale) {
  const dx = w.x1 - w.x0, dz = w.z1 - w.z0;
  const L = Math.hypot(dx, dz);
  if (L < 1e-4) return [];
  const ux = dx / L, uz = dz / L;
  const ht = w.thickness * 0.5;
  const nx = -uz * ht, nz = ux * ht;
  const yBot = w.is_lintel ? Math.min(state.wallHeight - 0.12, w.y0) : w.y0;
  const yTop = w.is_sill ? Math.min(state.wallHeight - 0.15, w.y1) : (w.is_lintel ? state.wallHeight : Math.max(0.05, w.y1 * hScale));
  if (yTop <= yBot + 0.02) return [];

  const edgeCol = w.is_outer ? '#334155' : '#64748B';
  const nSlices = Math.max(1, Math.min(8, Math.ceil(L / 1.4)));
  const out = [];
  for (let i = 0; i < nSlices; i++) {
    const f0 = i / nSlices, f1 = (i + 1) / nSlices;
    const ax = w.x0 + dx * f0, az = w.z0 + dz * f0;
    const bx = w.x0 + dx * f1, bz = w.z0 + dz * f1;
    const p0 = [ax - nx, yBot, az - nz];
    const p1 = [bx - nx, yBot, bz - nz];
    const p2 = [bx + nx, yBot, bz + nz];
    const p3 = [ax + nx, yBot, az + nz];
    const q0 = [p0[0], yTop, p0[2]];
    const q1 = [p1[0], yTop, p1[2]];
    const q2 = [p2[0], yTop, p2[2]];
    const q3 = [p3[0], yTop, p3[2]];
    const noSeam = nSlices > 1;
    // CCW outward winding verified: front-facing quads yield negative 2D signed area in projectPt
    out.push({ pts: [p1, p0, q0, q1], fill: shadeRGB('#F8FAFC', -nx, 0.25, -nz, 1), stroke: edgeCol, noEdge: noSeam, cullBack: true });
    out.push({ pts: [p3, p2, q2, q3], fill: shadeRGB('#F8FAFC', nx, 0.25, nz, 1), stroke: edgeCol, noEdge: noSeam, cullBack: true });
    if (i === nSlices - 1) out.push({ pts: [p2, p1, q1, q2], fill: shadeRGB('#F8FAFC', ux, 0.25, uz, 1), stroke: edgeCol, cullBack: true });
    if (i === 0) out.push({ pts: [p0, p3, q3, q0], fill: shadeRGB('#F8FAFC', -ux, 0.25, -uz, 1), stroke: edgeCol, cullBack: true });
    out.push({
      pts: [q0, q3, q2, q1], fill: '#FFFFFF', stroke: edgeCol, noEdge: noSeam,
      cullBack: true, isTop: true, isFirstSlice: i === 0, isLastSlice: i === nSlices - 1,
    });
  }
  return out;
}

function boxCenterFaces(cx, cy, cz, bw, bh, bd, hex, stroke, alpha) {
  const hx = bw * 0.5, hy = bh * 0.5, hz = bd * 0.5;
  const p = [
    [cx-hx, cy-hy, cz-hz], [cx+hx, cy-hy, cz-hz], [cx+hx, cy+hy, cz-hz], [cx-hx, cy+hy, cz-hz],
    [cx-hx, cy-hy, cz+hz], [cx+hx, cy-hy, cz+hz], [cx+hx, cy+hy, cz+hz], [cx-hx, cy+hy, cz+hz],
  ];
  return [
    { idx: [4,5,6,7], n: [0,0,1] }, { idx: [1,0,3,2], n: [0,0,-1] },
    { idx: [5,1,2,6], n: [1,0,0] }, { idx: [0,4,7,3], n: [-1,0,0] },
    { idx: [7,6,2,3], n: [0,1,0] }, { idx: [0,1,5,4], n: [0,-1,0] },
  ].map(fd => ({
    pts: fd.idx.map(i => p[i]),
    fill: shadeRGB(hex, fd.n[0], fd.n[1], fd.n[2], alpha == null ? 1 : alpha),
    stroke: stroke || '#334155', edge: true, lw: 0.5,
  }));
}

function drawBackdrop(W, H) {
  const bg = ctx.createLinearGradient(0, 0, 0, H);
  if (IS_DARK) { bg.addColorStop(0, '#1D222B'); bg.addColorStop(1, '#101318'); }
  else { bg.addColorStop(0, '#F7F6FA'); bg.addColorStop(1, '#DDD9EA'); }
  ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
}

function drawTexturedTri(img, x0, y0, x1, y1, x2, y2, u0, v0, u1, v1, u2, v2) {
  ctx.save();
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.lineTo(x2, y2);
  ctx.closePath(); ctx.clip();
  const denom = u0 * (v2 - v1) - u1 * v2 + u2 * v1 + (u1 - u2) * v0;
  if (Math.abs(denom) > 1e-4) {
    const m11 = -(v0 * (x2 - x1) - v1 * x2 + v2 * x1 + (v1 - v2) * x0) / denom;
    const m12 = (v1 * y2 + v0 * (y1 - y2) - v2 * y1 + (v2 - v1) * y0) / denom;
    const m21 = (u0 * (x2 - x1) - u1 * x2 + u2 * x1 + (u1 - u2) * x0) / denom;
    const m22 = -(u1 * y2 + u0 * (y1 - y2) - u2 * y1 + (u2 - u1) * y0) / denom;
    const dx = (u0 * (v2 * x1 - v1 * x2) + v0 * (u1 * x2 - u2 * x1) + (u2 * v1 - u1 * v2) * x0) / denom;
    const dy = (u0 * (v2 * y1 - v1 * y2) + v0 * (u1 * y2 - u2 * y1) + (u2 * v1 - u1 * v2) * y0) / denom;
    ctx.transform(m11, m12, m21, m22, dx, dy);
    ctx.drawImage(img, 0, 0);
  }
  ctx.restore();
}

function renderFallbackGallery(W, H) {
  const spec = COMPONENTS[state.selectedSymbol];
  if (!spec) return;
  const dims = spec.dimensions_m || [0.1, 0.1, 0.05];
  const maxDim = Math.max(0.05, dims[0], dims[1], dims[2]);
  const fovScale = (Math.min(W - 300, H - 140) * 0.44 / maxDim) * state.galZoom;
  const distBase = maxDim * 3.8;
  const gPanX = state.galPanX + 135;
  const gPanY = state.galPanY;

  let minY = Infinity, maxY = -Infinity;
  const quads = [];
  for (const part of spec.parts || []) {
    for (const q of partToLocalQuads(part, 1.0)) {
      quads.push(q);
      for (const p of q.pts) { minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]); }
    }
  }
  const midY = isFinite(minY) ? (minY + maxY) * 0.5 : 0;

  const plinthR = maxDim * 0.80;
  const plinthY = (isFinite(minY) ? minY : -0.1) - midY - maxDim * 0.07;
  ctx.beginPath();
  for (let i = 0; i <= 32; i++) {
    const a = (i / 32) * Math.PI * 2;
    const p = projectPt(Math.cos(a) * plinthR, plinthY, Math.sin(a) * plinthR, W, H, fovScale, state.galYaw, state.galPitch, state.galZoom, distBase, 0.54, gPanX, gPanY);
    if (i === 0) ctx.moveTo(p.sx, p.sy); else ctx.lineTo(p.sx, p.sy);
  }
  ctx.closePath();
  ctx.fillStyle = IS_DARK ? 'rgba(30,41,59,0.72)' : 'rgba(226,232,240,0.90)';
  ctx.fill();
  ctx.strokeStyle = 'rgba(235,98,46,0.55)'; ctx.lineWidth = 1.6; ctx.stroke();

  const projected = quads.map(q => {
    const ppts = q.pts.map(p => projectPt(p[0], p[1] - midY, p[2], W, H, fovScale, state.galYaw, state.galPitch, state.galZoom, distBase, 0.54, gPanX, gPanY));
    const tBias = (q.texture === 'cinema_screen' || q.texture === 'split_ac_front') ? 0.25 * maxDim : (q.texture ? 0.04 * maxDim : 0);
    const avgD = (ppts[0].depth + ppts[1].depth + ppts[2].depth + ppts[3].depth) * 0.25 - tBias;
    return { ppts, avgD, fill: shadeRGB(q.color, q.n[0], q.n[1], q.n[2], q.opacity, q.emissive), texture: q.texture || '', noEdge: !!q.noEdge };
  }).sort((a, b) => b.avgD - a.avgD);

  for (const f of projected) {
    ctx.beginPath();
    ctx.moveTo(f.ppts[0].sx, f.ppts[0].sy); ctx.lineTo(f.ppts[1].sx, f.ppts[1].sy);
    ctx.lineTo(f.ppts[2].sx, f.ppts[2].sy); ctx.lineTo(f.ppts[3].sx, f.ppts[3].sy);
    ctx.closePath(); ctx.fillStyle = f.fill; ctx.fill();
    if (f.texture) {
      const tc = getProceduralCanvas(f.texture);
      if (tc) {
        const [p0, p1, p2, p3] = f.ppts;
        drawTexturedTri(tc, p0.sx, p0.sy, p1.sx, p1.sy, p2.sx, p2.sy, 0, 256, 256, 256, 256, 0);
        drawTexturedTri(tc, p0.sx, p0.sy, p2.sx, p2.sy, p3.sx, p3.sy, 0, 256, 256, 0, 0, 0);
      }
    }
    if (!f.noEdge) {
      ctx.strokeStyle = IS_DARK ? 'rgba(15,23,42,0.52)' : 'rgba(51,65,85,0.42)';
      ctx.lineWidth = 0.75; ctx.stroke();
    }
  }

  const texPart = (spec.parts || []).find(p => p.texture);
  if (texPart) {
    const tc = getProceduralCanvas(texPart.texture);
    if (tc) {
      const boxSz = Math.min(180, W * 0.14);
      const tx = W - boxSz - 20, ty = 72;
      ctx.fillStyle = IS_DARK ? 'rgba(15,23,42,0.82)' : 'rgba(255,255,255,0.92)';
      ctx.fillRect(tx - 6, ty - 20, boxSz + 12, boxSz + 28);
      ctx.strokeStyle = 'rgba(235,98,46,0.7)';
      ctx.strokeRect(tx - 6, ty - 20, boxSz + 12, boxSz + 28);
      ctx.fillStyle = IS_DARK ? '#E2E8F0' : '#0F172A';
      ctx.font = '700 10px Inter, Arial'; ctx.textAlign = 'left';
      ctx.fillText('Front Face Detail', tx, ty - 6);
      ctx.drawImage(tc, tx, ty, boxSz, boxSz);
    }
  }
}

function renderFallback() {
  const W = window.innerWidth, H = window.innerHeight;
  ctx.clearRect(0, 0, W, H);
  drawBackdrop(W, H);
  fallbackDeviceHits = [];

  if (state.mode === 'gallery') { renderFallbackGallery(W, H); return; }

  const fovScale = (Math.min(W, H) * 0.42 / Math.max(2, SCENE_RADIUS)) * state.zoom;
  const distBase = SCENE_RADIUS * 2.9;
  const hScale = state.wallHeight / Math.max(0.5, SCENE.wall_height_m || 3.0);
  const px = state.panX, py = state.panY;

  if (SCENE.slab_polygon && SCENE.slab_polygon.length >= 3) {
    ctx.beginPath();
    SCENE.slab_polygon.forEach((pt, idx) => {
      const p = projectPt(pt[0], 0, pt[1], W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py);
      if (idx === 0) ctx.moveTo(p.sx, p.sy); else ctx.lineTo(p.sx, p.sy);
    });
    ctx.closePath();
    ctx.fillStyle = IS_DARK ? 'rgba(226,232,240,0.92)' : 'rgba(255,255,255,0.96)';
    ctx.fill(); ctx.strokeStyle = '#64748B'; ctx.lineWidth = 1.4; ctx.stroke();
  }

  if (state.showZones) {
    for (const z of SCENE.zones || []) {
      if (!z.polygon || z.polygon.length < 3) continue;
      ctx.beginPath();
      z.polygon.forEach((pt, idx) => {
        const p = projectPt(pt[0], 0.02, pt[1], W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py);
        if (idx === 0) ctx.moveTo(p.sx, p.sy); else ctx.lineTo(p.sx, p.sy);
      });
      ctx.closePath();
      ctx.fillStyle = hexToRgba(z.color, 0.52); ctx.fill();
      ctx.strokeStyle = 'rgba(71,85,105,0.35)'; ctx.lineWidth = 0.8; ctx.stroke();
    }
  }

  const faces = [];
  for (const w of SCENE.walls || []) {
    if (!state.showInterior && !w.is_outer) continue;
    for (const f of wallBoxFaces(w, hScale)) {
      const ppts = f.pts.map(pt => projectPt(pt[0], pt[1], pt[2], W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py));
      if (f.cullBack) {
        const signedArea = (ppts[1].sx - ppts[0].sx) * (ppts[2].sy - ppts[0].sy) - (ppts[1].sy - ppts[0].sy) * (ppts[2].sx - ppts[0].sx);
        if (signedArea >= 0) continue;
      }
      const bias = f.isTop ? 0.04 : 0;
      faces.push({
        ppts, fill: f.fill, stroke: f.stroke,
        avgD: (ppts[0].depth + ppts[1].depth + ppts[2].depth + ppts[3].depth) * 0.25 - bias,
        edge: state.showEdges && !f.noEdge,
        topPerim: state.showEdges && !!f.isTop && !!f.noEdge,
        isFirstSlice: !!f.isFirstSlice, isLastSlice: !!f.isLastSlice,
      });
    }
  }

  // Architectural windows (translucent sky-blue glass panes + dark aluminum frame)
  for (const win of SCENE.windows || []) {
    const cy = Math.cos(win.yaw || 0), sy = Math.sin(win.yaw || 0);
    const hw = win.width * 0.5, hy = (win.head_y - win.sill_y) * 0.5, yc = 0.5 * (win.sill_y + win.head_y);
    const glassPts = [[-hw, -hy, 0], [hw, -hy, 0], [hw, hy, 0], [-hw, hy, 0]].map(p => {
      const wx = win.x + p[0] * cy + p[2] * sy;
      const wz = win.z - p[0] * sy + p[2] * cy;
      return projectPt(wx, yc + p[1], wz, W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py);
    });
    faces.push({
      ppts: glassPts, fill: 'rgba(147,197,253,0.40)', stroke: '#334155',
      avgD: (glassPts[0].depth+glassPts[1].depth+glassPts[2].depth+glassPts[3].depth)*0.25,
      edge: true, lw: 1.4,
    });
  }

  // 3D Staircases
  for (const st of SCENE.stairs || []) {
    for (const s of st.steps || []) {
      const col = s.is_landing ? '#D6B89C' : '#C89F79';
      for (const f of boxCenterFaces(s.x, s.y, s.z, s.w, s.h, s.d, col, '#6B4F37', 1.0)) {
        const ppts = f.pts.map(pt => projectPt(pt[0], pt[1], pt[2], W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py));
        faces.push({ ppts, fill: f.fill, stroke: f.stroke, avgD: (ppts[0].depth+ppts[1].depth+ppts[2].depth+ppts[3].depth)*0.25, edge: true, lw: 0.45 });
      }
    }
  }

  // Real multi-part oriented 3D components on the floor plan
  if (state.showDevices) {
    const devScale = state.componentScale;
    for (const d of SCENE.devices || []) {
      const spec = COMPONENTS[d.symbol_key] || COMPONENTS['generic_device'];
      const dy = (d.symbol_key === 'door_lock' || d.symbol_key === 'home_cinema') ? d.y : Math.min(d.y, state.wallHeight - 0.05);
      const cy = Math.cos(d.yaw || 0), sy = Math.sin(d.yaw || 0);
      const isSel = state.selectedDevice && state.selectedDevice.id === d.id;
      const centerP = projectPt(d.x, dy, d.z, W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py);
      fallbackDeviceHits.push({ d, sx: centerP.sx, sy: centerP.sy, r: Math.max(10, 14 * centerP.persp) });

      if (spec && spec.parts) {
        const effScale = (d.symbol_key === 'door_lock' || d.symbol_key === 'home_cinema') ? 1.0 : devScale;
        for (const part of spec.parts) {
          for (const q of partToLocalQuads(part, effScale)) {
            const ppts = q.pts.map(p => {
              const wx = d.x + p[0] * cy + p[2] * sy;
              const wz = d.z - p[0] * sy + p[2] * cy;
              return projectPt(wx, dy + p[1], wz, W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py);
            });
            faces.push({
              ppts, avgD: (ppts[0].depth+ppts[1].depth+ppts[2].depth+ppts[3].depth)*0.25,
              fill: shadeRGB(q.color, q.n[0], q.n[1], q.n[2], q.opacity, q.emissive),
              stroke: isSel ? '#EB622E' : '#1E293B',
              edge: !q.noEdge || isSel, lw: isSel ? 1.5 : 0.45,
            });
          }
        }
      }
    }
  }

  faces.sort((a, b) => b.avgD - a.avgD);
  for (const f of faces) {
    ctx.beginPath();
    ctx.moveTo(f.ppts[0].sx, f.ppts[0].sy); ctx.lineTo(f.ppts[1].sx, f.ppts[1].sy);
    ctx.lineTo(f.ppts[2].sx, f.ppts[2].sy); ctx.lineTo(f.ppts[3].sx, f.ppts[3].sy);
    ctx.closePath(); ctx.fillStyle = f.fill; ctx.fill();
    if (f.edge) {
      ctx.strokeStyle = f.stroke; ctx.lineWidth = f.lw || 0.65; ctx.stroke();
    } else if (f.topPerim) {
      // Top cap outer perimeter only: [q0, q3, q2, q1] -> sides are (q3->q2) and (q1->q0)
      ctx.strokeStyle = f.stroke; ctx.lineWidth = 0.7;
      ctx.beginPath();
      ctx.moveTo(f.ppts[1].sx, f.ppts[1].sy); ctx.lineTo(f.ppts[2].sx, f.ppts[2].sy);
      ctx.moveTo(f.ppts[3].sx, f.ppts[3].sy); ctx.lineTo(f.ppts[0].sx, f.ppts[0].sy);
      if (f.isFirstSlice) { ctx.moveTo(f.ppts[0].sx, f.ppts[0].sy); ctx.lineTo(f.ppts[1].sx, f.ppts[1].sy); }
      if (f.isLastSlice) { ctx.moveTo(f.ppts[2].sx, f.ppts[2].sy); ctx.lineTo(f.ppts[3].sx, f.ppts[3].sy); }
      ctx.stroke();
    }
  }

  if (state.showDevices) {
    for (const h of fallbackDeviceHits) {
      const isSel = state.selectedDevice && state.selectedDevice.id === h.d.id;
      if (isSel) {
        ctx.beginPath(); ctx.arc(h.sx, h.sy, 11, 0, Math.PI * 2);
        ctx.strokeStyle = '#EB622E'; ctx.lineWidth = 2.2; ctx.stroke();
      }
      ctx.beginPath(); ctx.arc(h.sx, h.sy, isSel ? 4.2 : 2.8, 0, Math.PI * 2);
      ctx.fillStyle = h.d.color || '#EB622E'; ctx.fill();
      ctx.strokeStyle = '#0F172A'; ctx.lineWidth = 0.8; ctx.stroke();
    }
  }

  if (state.showZones) {
    ctx.font = '700 10px Inter, Segoe UI, Arial, sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const z of SCENE.zones || []) {
      const p = projectPt(z.cx, 0.06, z.cz, W, H, fovScale, state.yaw, state.pitch, state.zoom, distBase, 0.56, px, py);
      const tw = ctx.measureText(z.name).width + 8;
      ctx.fillStyle = 'rgba(15,23,42,0.72)'; ctx.fillRect(p.sx - tw * 0.5, p.sy - 8, tw, 16);
      ctx.fillStyle = '#F8FAFC'; ctx.fillText(z.name, p.sx, p.sy);
    }
  }
}

// Mouse / Wheel / Keyboard controls (FULL PANNING in Canvas 3D fallback)
let dragging = false, activePan = false, downX = 0, downY = 0, lastX = 0, lastY = 0;
cv.addEventListener('contextmenu', e => e.preventDefault());
document.getElementById('viewport').addEventListener('contextmenu', e => e.preventDefault());
cv.addEventListener('mousedown', e => {
  dragging = true;
  activePan = (state.dragMode === 'pan' || e.button === 1 || e.button === 2 || e.shiftKey);
  downX = lastX = e.clientX; downY = lastY = e.clientY;
});
window.addEventListener('mouseup', e => {
  if (dragging && !activePan && !useWebGL && state.mode === 'floor' && Math.hypot(e.clientX - downX, e.clientY - downY) < 5) {
    let best = null, bestD = 18;
    for (const h of fallbackDeviceHits) {
      const d = Math.hypot(e.clientX - h.sx, e.clientY - h.sy);
      if (d < bestD) { bestD = d; best = h.d; }
    }
    selectFloorDevice(best);
  }
  dragging = false; activePan = false;
});
window.addEventListener('mousemove', e => {
  if (!dragging || useWebGL) return;
  const dx = e.clientX - lastX, dy = e.clientY - lastY;
  lastX = e.clientX; lastY = e.clientY;
  if (activePan || state.dragMode === 'pan' || e.shiftKey) {
    if (state.mode === 'gallery') { state.galPanX += dx; state.galPanY += dy; }
    else { state.panX += dx; state.panY += dy; }
  } else if (state.mode === 'gallery') {
    state.galYaw += dx * 0.011;
    state.galPitch = Math.max(-0.55, Math.min(1.25, state.galPitch + dy * 0.009));
  } else {
    state.yaw += dx * 0.008;
    state.pitch = Math.max(0.18, Math.min(1.52, state.pitch + dy * 0.008));
  }
  renderFallback();
});
cv.addEventListener('wheel', e => {
  if (useWebGL) return;
  e.preventDefault();
  const fac = e.deltaY < 0 ? 1.12 : 0.89;
  if (state.mode === 'gallery') state.galZoom = Math.max(0.45, Math.min(4.5, state.galZoom * fac));
  else state.zoom = Math.max(0.35, Math.min(5.0, state.zoom * fac));
  renderFallback();
}, { passive: false });

window.addEventListener('keydown', e => {
  const step = e.shiftKey ? 55 : 28;
  let dx = 0, dy = 0;
  if (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A') dx = step;
  else if (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D') dx = -step;
  else if (e.key === 'ArrowUp' || e.key === 'w' || e.key === 'W') dy = step;
  else if (e.key === 'ArrowDown' || e.key === 's' || e.key === 'S') dy = -step;
  else return;
  e.preventDefault();
  if (useWebGL && webglCtrl) webglCtrl.panByPixels(dx, dy);
  else {
    if (state.mode === 'gallery') { state.galPanX += dx; state.galPanY += dy; }
    else { state.panX += dx; state.panY += dy; }
    renderFallback();
  }
});

// ===================== UI / INSPECTOR / GALLERY LOGIC =====================
function fmtDimsMM(dims) {
  if (!dims || dims.length < 3) return '-';
  return `${Math.round(dims[0]*1000)} x ${Math.round(dims[1]*1000)} x ${Math.round(dims[2]*1000)} mm`;
}

function updateInspector() {
  const card = document.getElementById('inspectorCard');
  if (state.mode === 'gallery') {
    const spec = COMPONENTS[state.selectedSymbol];
    if (!spec) { card.style.display = 'none'; return; }
    card.style.display = 'block';
    document.getElementById('insTitle').textContent = spec.title;
    document.getElementById('insModel').textContent = spec.reference_model;
    document.getElementById('insCode').textContent = spec.symbol_key;
    document.getElementById('insMount').textContent = spec.mount;
    document.getElementById('insDims').textContent = fmtDimsMM(spec.dimensions_m);
    document.getElementById('rowRoom').style.display = 'none';
    document.getElementById('rowHeight').style.display = 'flex';
    document.getElementById('insHeight').textContent = `${spec.default_height_m.toFixed(2)} m`;
    document.getElementById('insFloorBtns').style.display = 'none';
  } else if (state.selectedDevice) {
    const d = state.selectedDevice;
    card.style.display = 'block';
    document.getElementById('insTitle').textContent = d.title || d.label;
    document.getElementById('insModel').textContent = d.model || '-';
    document.getElementById('insCode').textContent = d.code || d.symbol_key;
    document.getElementById('insMount').textContent = (d.mount || '-') + (d.snapped ? ' (snapped)' : '');
    document.getElementById('insDims').textContent = fmtDimsMM(d.dimensions_m);
    document.getElementById('rowRoom').style.display = 'flex';
    document.getElementById('insRoom').textContent = d.room || '-';
    document.getElementById('rowHeight').style.display = 'flex';
    document.getElementById('insHeight').textContent = `${Number(d.y || 0).toFixed(2)} m`;
    document.getElementById('insFloorBtns').style.display = 'flex';
  } else {
    card.style.display = 'none';
  }
}

function setDragMode(m) {
  state.dragMode = m === 'pan' ? 'pan' : 'orbit';
  document.body.classList.toggle('pan-mode', state.dragMode === 'pan');
  document.getElementById('btnOrbitMode').classList.toggle('primary', state.dragMode === 'orbit');
  document.getElementById('btnPanMode').classList.toggle('primary', state.dragMode === 'pan');
  document.getElementById('btnGalPan').classList.toggle('primary', state.dragMode === 'pan');
  if (useWebGL && webglCtrl) webglCtrl.setDragMode(state.dragMode);
}

function selectFloorDevice(dev) {
  state.selectedDevice = dev || null;
  updateInspector();
  syncAll();
}

function setMode(mode) {
  state.mode = mode === 'gallery' ? 'gallery' : 'floor';
  document.getElementById('btnModeFloor').classList.toggle('active', state.mode === 'floor');
  document.getElementById('btnModeGallery').classList.toggle('active', state.mode === 'gallery');
  document.getElementById('floorHud').style.display = state.mode === 'floor' ? 'block' : 'none';
  document.getElementById('galleryPanel').style.display = state.mode === 'gallery' ? 'flex' : 'none';
  document.getElementById('statsBar').textContent = state.mode === 'gallery'
    ? `${COMPONENT_KEYS.length} catalog shapes \u2022 Left-drag: orbit \u2022 Right/Shift-drag: pan \u2022 Scroll: zoom`
    : `__WALL_COUNT__ wall prisms \u2022 __WIN_COUNT__ windows \u2022 __ZONE_COUNT__ zones \u2022 __DEV_COUNT__ devices \u2022 Right/Shift-drag or Pan mode to pan`;
  updateInspector();
  if (useWebGL && webglCtrl) webglCtrl.setMode(state.mode);
  else renderFallback();
}

function buildGalleryUI() {
  const pillsEl = document.getElementById('catPills');
  const cats = ['All'].concat(SCENE.category_groups || []);
  pillsEl.innerHTML = '';
  for (const cat of cats) {
    const b = document.createElement('button');
    b.className = 'cat-pill' + (state.selectedCategory === cat ? ' active' : '');
    b.textContent = cat;
    b.addEventListener('click', () => { state.selectedCategory = cat; buildGalleryUI(); });
    pillsEl.appendChild(b);
  }
  const listEl = document.getElementById('compList');
  listEl.innerHTML = '';
  for (const key of COMPONENT_KEYS) {
    const spec = COMPONENTS[key];
    if (state.selectedCategory !== 'All' && spec.category_group !== state.selectedCategory) continue;
    const item = document.createElement('div');
    item.className = 'comp-item' + (state.selectedSymbol === key ? ' active' : '');
    item.innerHTML = `<div class="name">${spec.title}</div><div class="meta">${spec.reference_model} &bull; ${fmtDimsMM(spec.dimensions_m)}</div>`;
    item.addEventListener('click', () => {
      state.selectedSymbol = key;
      buildGalleryUI();
      updateInspector();
      if (useWebGL && webglCtrl) webglCtrl.selectGallerySymbol(key);
      else renderFallback();
    });
    listEl.appendChild(item);
  }
}

function syncAll() {
  document.getElementById('lblHeight').textContent = state.wallHeight.toFixed(1) + 'm';
  document.getElementById('lblScale').textContent = state.componentScale.toFixed(1) + 'x';
  if (useWebGL && webglCtrl) webglCtrl.sync();
  else renderFallback();
}

document.getElementById('btnModeFloor').addEventListener('click', () => setMode('floor'));
document.getElementById('btnModeGallery').addEventListener('click', () => setMode('gallery'));
document.getElementById('btnOrbitMode').addEventListener('click', () => setDragMode('orbit'));
document.getElementById('btnPanMode').addEventListener('click', () => setDragMode('pan'));
document.getElementById('btnGalPan').addEventListener('click', () => setDragMode(state.dragMode === 'pan' ? 'orbit' : 'pan'));
document.getElementById('rngHeight').addEventListener('input', e => { state.wallHeight = parseFloat(e.target.value); syncAll(); });
document.getElementById('rngScale').addEventListener('input', e => { state.componentScale = parseFloat(e.target.value); syncAll(); });
document.getElementById('chkInterior').addEventListener('change', e => { state.showInterior = e.target.checked; syncAll(); });
document.getElementById('chkZones').addEventListener('change', e => { state.showZones = e.target.checked; syncAll(); });
document.getElementById('chkDevices').addEventListener('change', e => { state.showDevices = e.target.checked; syncAll(); });
document.getElementById('chkEdges').addEventListener('change', e => { state.showEdges = e.target.checked; syncAll(); });
document.getElementById('chkAutoSpin').addEventListener('change', e => { state.autoSpin = e.target.checked; });
document.getElementById('btnIso').addEventListener('click', () => {
  state.yaw = 0.72; state.pitch = 0.56; state.zoom = 1.0; state.panX = 0; state.panY = 0;
  if (useWebGL && webglCtrl) webglCtrl.setCamera('iso'); else renderFallback();
});
document.getElementById('btnTop').addEventListener('click', () => {
  state.yaw = 0.0; state.pitch = 1.50; state.zoom = 1.05; state.panX = 0; state.panY = 0;
  if (useWebGL && webglCtrl) webglCtrl.setCamera('top'); else renderFallback();
});
document.getElementById('btnReset').addEventListener('click', () => {
  state.wallHeight = SCENE.wall_height_m || 3.0; state.componentScale = 1.0;
  document.getElementById('rngHeight').value = state.wallHeight;
  document.getElementById('rngScale').value = 1.0;
  state.yaw = 0.72; state.pitch = 0.56; state.zoom = 1.0; state.panX = 0; state.panY = 0;
  setDragMode('orbit');
  if (useWebGL && webglCtrl) webglCtrl.setCamera('iso');
  syncAll();
});
document.getElementById('btnGalReset').addEventListener('click', () => {
  state.galYaw = 0.52; state.galPitch = 0.24; state.galZoom = 1.0; state.galPanX = 0; state.galPanY = 0;
  setDragMode('orbit');
  if (useWebGL && webglCtrl) webglCtrl.resetGalleryCamera(); else renderFallback();
});
document.getElementById('btnFocusDev').addEventListener('click', () => {
  if (!state.selectedDevice) return;
  if (useWebGL && webglCtrl) webglCtrl.focusDevice(state.selectedDevice);
  else { state.zoom = 3.2; renderFallback(); }
});
document.getElementById('btnOpenInGal').addEventListener('click', () => {
  if (!state.selectedDevice) return;
  state.selectedSymbol = state.selectedDevice.symbol_key;
  buildGalleryUI();
  setMode('gallery');
  if (useWebGL && webglCtrl) webglCtrl.selectGallerySymbol(state.selectedSymbol);
});

buildGalleryUI();
setMode(state.mode);
window.addEventListener('resize', resizeCanvas);
resizeCanvas();
</script>

<!-- Optional Three.js WebGL Upgrade (auto-falls back cleanly to Offline Canvas 3D if unavailable) -->
<script type="module">
try {
  const THREE = await import('three');
  const { OrbitControls } = await import('three/addons/controls/OrbitControls.js');
  const vp = document.getElementById('viewport');
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  vp.appendChild(renderer.domElement);

  const threeTexCache = {};
  function getThreeTex(name) {
    if (!name) return null;
    if (threeTexCache[name]) return threeTexCache[name];
    const canvas = getProceduralCanvas(name);
    if (!canvas) return null;
    const t = new THREE.CanvasTexture(canvas);
    t.colorSpace = THREE.SRGBColorSpace;
    threeTexCache[name] = t;
    return t;
  }

  function buildThreeComponent(spec) {
    const grp = new THREE.Group();
    if (!spec || !spec.parts) return grp;
    for (const part of spec.parts) {
      const [sx, sy, sz] = part.size;
      let geo;
      if (part.kind === 'box') geo = new THREE.BoxGeometry(sx, sy, sz);
      else if (part.kind === 'cylinder' || part.kind === 'cone') geo = new THREE.CylinderGeometry(sx, sz, sy, 28);
      else if (part.kind === 'sphere') { geo = new THREE.SphereGeometry(1.0, 24, 18); geo.scale(sx, sy, sz); }
      else if (part.kind === 'hemisphere') { geo = new THREE.SphereGeometry(1.0, 24, 14, 0, Math.PI * 2, 0, Math.PI * 0.5); geo.scale(sx, sy, sz); }
      else if (part.kind === 'ring') geo = new THREE.TorusGeometry(sx, Math.max(sy, 0.001), 12, 32);
      else geo = new THREE.BoxGeometry(sx, sy, sz);

      const matOpts = {
        color: new THREE.Color(part.color || '#F8FAFC'),
        roughness: part.roughness != null ? part.roughness : 0.6,
        metalness: part.metalness != null ? part.metalness : 0.05,
      };
      if (part.emissive && part.emissive_intensity > 0) {
        matOpts.emissive = new THREE.Color(part.emissive);
        matOpts.emissiveIntensity = part.emissive_intensity;
      }
      if (part.opacity != null && part.opacity < 0.999) {
        matOpts.transparent = true; matOpts.opacity = part.opacity;
      }
      const tex = part.texture ? getThreeTex(part.texture) : null;
      let mat;
      if (tex && part.kind === 'box') {
        const plain = new THREE.MeshStandardMaterial({ ...matOpts });
        const face = new THREE.MeshStandardMaterial({ ...matOpts, map: tex, color: 0xffffff });
        mat = part.texture === 'wood_door' ? [plain, plain, plain, plain, face, face] : [plain, plain, plain, plain, face, plain];
      } else {
        if (tex) matOpts.map = tex;
        mat = new THREE.MeshStandardMaterial(matOpts);
      }
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(part.pos[0], part.pos[1], part.pos[2]);
      if (part.rot) mesh.rotation.set(part.rot[0], part.rot[1], part.rot[2], 'XYZ');
      mesh.castShadow = true; mesh.receiveShadow = true;
      grp.add(mesh);
    }
    return grp;
  }

  // ---- FLOOR SCENE ----
  const floorScene = new THREE.Scene();
  floorScene.background = new THREE.Color(IS_DARK ? '#16191D' : '#ECEAF3');
  const floorCam = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.02, 400);
  floorCam.position.set(SCENE_RADIUS * 1.4, SCENE_RADIUS * 1.15, SCENE_RADIUS * 1.5);
  const floorCtrl = new OrbitControls(floorCam, renderer.domElement);
  floorCtrl.enableDamping = true;
  floorCtrl.enablePan = true;
  floorCtrl.screenSpacePanning = true;
  floorCtrl.panSpeed = 1.15;

  floorScene.add(new THREE.HemisphereLight(0xf8fafc, 0x334155, 0.9));
  const fSun = new THREE.DirectionalLight(0xffffff, 0.95);
  fSun.position.set(SCENE_RADIUS * 1.2, SCENE_RADIUS * 2.0, SCENE_RADIUS * 0.9);
  fSun.castShadow = true; floorScene.add(fSun);

  const grid = new THREE.GridHelper(Math.ceil(SCENE_RADIUS * 2.6), 26, 0x334155, 0x262B33);
  grid.position.y = -0.04; floorScene.add(grid);

  if (SCENE.slab_polygon && SCENE.slab_polygon.length >= 3) {
    const s = new THREE.Shape();
    SCENE.slab_polygon.forEach((pt, i) => i === 0 ? s.moveTo(pt[0], -pt[1]) : s.lineTo(pt[0], -pt[1]));
    const geo = new THREE.ShapeGeometry(s); geo.rotateX(-Math.PI / 2);
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.92 }));
    mesh.receiveShadow = true; floorScene.add(mesh);
  }

  const zoneGroup = new THREE.Group();
  function makeRoomLabelSprite(text) {
    const c = document.createElement('canvas');
    const g = c.getContext('2d');
    const font = '700 28px Inter, Segoe UI, Arial, sans-serif';
    g.font = font;
    const tw = Math.ceil(g.measureText(text).width);
    c.width = Math.max(64, tw + 28);
    c.height = 46;
    g.font = font;
    g.fillStyle = 'rgba(15,23,42,0.78)';
    g.fillRect(0, 0, c.width, c.height);
    g.strokeStyle = 'rgba(235,98,46,0.55)';
    g.lineWidth = 2;
    g.strokeRect(1, 1, c.width - 2, c.height - 2);
    g.fillStyle = '#F8FAFC';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(text, c.width * 0.5, c.height * 0.52);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
    const sp = new THREE.Sprite(mat);
    const worldH = 0.42;
    sp.scale.set(worldH * (c.width / c.height), worldH, 1);
    sp.renderOrder = 20;
    return sp;
  }
  for (const z of SCENE.zones || []) {
    if (!z.polygon || z.polygon.length < 3) continue;
    const s = new THREE.Shape();
    z.polygon.forEach((pt, i) => i === 0 ? s.moveTo(pt[0], -pt[1]) : s.lineTo(pt[0], -pt[1]));
    const geo = new THREE.ShapeGeometry(s); geo.rotateX(-Math.PI / 2);
    const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: z.color, transparent: true, opacity: 0.55 }));
    m.position.y = 0.015; zoneGroup.add(m);
    if (z.name) {
      const sp = makeRoomLabelSprite(String(z.name));
      sp.position.set(z.cx || 0, 0.25, z.cz || 0);
      zoneGroup.add(sp);
    }
  }
  floorScene.add(zoneGroup);

  const wallMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.85, metalness: 0.02 });
  const edgeMat = new THREE.LineBasicMaterial({ color: 0x334155 });
  const wallOuterGroup = new THREE.Group();
  const wallInnerGroup = new THREE.Group();
  const edgeLines = [];
  for (const w of SCENE.walls || []) {
    const dx = w.x1 - w.x0, dz = w.z1 - w.z0;
    const len = Math.hypot(dx, dz); if (len < 0.02) continue;
    const h = Math.max(0.05, w.y1 - w.y0);
    const geo = new THREE.BoxGeometry(len, h, w.thickness);
    const mesh = new THREE.Mesh(geo, wallMat);
    mesh.castShadow = true; mesh.receiveShadow = true;
    const grp = new THREE.Group();
    grp.position.set((w.x0 + w.x1) * 0.5, 0, (w.z0 + w.z1) * 0.5);
    grp.rotation.y = -Math.atan2(dz, dx);
    mesh.position.y = w.y0 + h * 0.5;
    grp.add(mesh);
    const eLine = new THREE.LineSegments(new THREE.EdgesGeometry(geo), edgeMat);
    eLine.position.copy(mesh.position); grp.add(eLine);
    edgeLines.push(eLine);
    (w.is_outer ? wallOuterGroup : wallInnerGroup).add(grp);
  }
  floorScene.add(wallOuterGroup); floorScene.add(wallInnerGroup);

  // Architectural Windows (aluminum frame + mullion + sill + sky-blue glass)
  const winFrameMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.38, metalness: 0.72 });
  const winGlassMat = new THREE.MeshStandardMaterial({ color: 0x93c5fd, roughness: 0.08, metalness: 0.15, transparent: true, opacity: 0.34, side: THREE.DoubleSide });
  for (const win of SCENE.windows || []) {
    const grp = new THREE.Group();
    const wh = Math.max(0.25, win.head_y - win.sill_y);
    const wt = Math.max(0.06, win.thickness * 0.65);
    grp.position.set(win.x, win.sill_y + wh * 0.5, win.z);
    grp.rotation.y = win.yaw || 0;
    const glass = new THREE.Mesh(new THREE.BoxGeometry(win.width - 0.06, wh - 0.06, 0.018), winGlassMat);
    grp.add(glass);
    const topF = new THREE.Mesh(new THREE.BoxGeometry(win.width, 0.045, wt), winFrameMat); topF.position.y = wh * 0.5 - 0.022; grp.add(topF);
    const botF = new THREE.Mesh(new THREE.BoxGeometry(win.width + 0.08, 0.052, win.thickness + 0.05), winFrameMat); botF.position.y = -wh * 0.5 + 0.022; grp.add(botF);
    const lF = new THREE.Mesh(new THREE.BoxGeometry(0.045, wh, wt), winFrameMat); lF.position.x = -win.width * 0.5 + 0.022; grp.add(lF);
    const rF = new THREE.Mesh(new THREE.BoxGeometry(0.045, wh, wt), winFrameMat); rF.position.x = win.width * 0.5 - 0.022; grp.add(rF);
    const mul = new THREE.Mesh(new THREE.BoxGeometry(0.036, wh - 0.05, wt * 0.8), winFrameMat); grp.add(mul);
    floorScene.add(grp);
  }

  // 3D Staircases
  const stepMat = new THREE.MeshStandardMaterial({ color: 0xF1F5F9, roughness: 0.78 });
  const treadMat = new THREE.MeshStandardMaterial({ color: 0xB88960, roughness: 0.55 });
  const railMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.35, metalness: 0.78 });
  for (const st of SCENE.stairs || []) {
    for (const s of st.steps || []) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(s.w, s.h, s.d), stepMat);
      m.position.set(s.x, s.y, s.z); m.castShadow = true; m.receiveShadow = true; floorScene.add(m);
      const t = new THREE.Mesh(new THREE.BoxGeometry(s.w + 0.01, 0.032, s.d + 0.01), treadMat);
      t.position.set(s.x, s.y + s.h * 0.5 + 0.016, s.z); floorScene.add(t);
    }
    for (const r of st.rails || []) {
      const p = new THREE.Mesh(new THREE.CylinderGeometry(0.020, 0.020, r.h, 12), railMat);
      p.position.set(r.x, r.y, r.z); floorScene.add(p);
    }
  }

  const devGroup = new THREE.Group();
  const devMeshes = [];
  const haloMesh = new THREE.Mesh(
    new THREE.RingGeometry(0.18, 0.24, 32),
    new THREE.MeshBasicMaterial({ color: 0xEB622E, side: THREE.DoubleSide })
  );
  haloMesh.visible = false; floorScene.add(haloMesh);

  for (const d of SCENE.devices || []) {
    const spec = COMPONENTS[d.symbol_key] || COMPONENTS['generic_device'];
    const comp = buildThreeComponent(spec);
    comp.position.set(d.x, d.y, d.z);
    comp.rotation.y = d.yaw || 0;
    comp.userData = { device: d };
    comp.traverse(ch => { if (ch.isMesh) ch.userData = { device: d }; });
    devGroup.add(comp);
    devMeshes.push(comp);
  }
  floorScene.add(devGroup);

  // ---- GALLERY TURNTABLE SCENE ----
  const galScene = new THREE.Scene();
  galScene.background = new THREE.Color(IS_DARK ? '#13161B' : '#E8E5F0');
  const galCam = new THREE.PerspectiveCamera(36, window.innerWidth / window.innerHeight, 0.005, 50);
  const galCtrl = new OrbitControls(galCam, renderer.domElement);
  galCtrl.enableDamping = true;
  galCtrl.enablePan = true;
  galCtrl.screenSpacePanning = true;
  galScene.add(new THREE.HemisphereLight(0xffffff, 0x334155, 1.0));
  const gKey = new THREE.DirectionalLight(0xffffff, 1.35);
  gKey.position.set(2.2, 3.2, 2.8); gKey.castShadow = true; galScene.add(gKey);
  const gRim = new THREE.DirectionalLight(0x93c5fd, 0.65);
  gRim.position.set(-2.5, 1.2, -2.0); galScene.add(gRim);

  const plinth = new THREE.Mesh(
    new THREE.CylinderGeometry(0.55, 0.60, 0.025, 48),
    new THREE.MeshStandardMaterial({ color: IS_DARK ? 0x1E242E : 0xCBD5E1, roughness: 0.55, metalness: 0.25 })
  );
  plinth.receiveShadow = true; galScene.add(plinth);
  const plinthRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.552, 0.005, 10, 64),
    new THREE.MeshBasicMaterial({ color: 0xEB622E })
  );
  plinthRing.rotation.x = Math.PI / 2; plinthRing.position.y = 0.013; galScene.add(plinthRing);

  const galTurntable = new THREE.Group();
  galScene.add(galTurntable);

  function loadGallerySymbol(key) {
    while (galTurntable.children.length) galTurntable.remove(galTurntable.children[0]);
    const spec = COMPONENTS[key];
    if (!spec) return;
    const obj = buildThreeComponent(spec);
    galTurntable.add(obj);
    galTurntable.rotation.y = 0;
    const box = new THREE.Box3().setFromObject(obj);
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const maxDim = Math.max(0.05, size.x, size.y, size.z);
    obj.position.sub(center);
    plinth.position.y = -size.y * 0.5 - maxDim * 0.14;
    plinth.scale.setScalar((maxDim * 1.15) / 0.55);
    plinthRing.position.y = plinth.position.y + 0.013 * (maxDim * 1.15) / 0.55;
    plinthRing.scale.setScalar((maxDim * 1.15) / 0.55);
    galCam.position.set(maxDim * 1.25, maxDim * 0.72, maxDim * 2.15);
    galCtrl.target.set(-maxDim * 0.12, 0, 0);
    galCtrl.update();
  }
  loadGallerySymbol(state.selectedSymbol);

  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let pDown = [0, 0];
  renderer.domElement.addEventListener('pointerdown', e => { pDown = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener('pointerup', e => {
    if (state.mode !== 'floor' || state.dragMode === 'pan' || e.button !== 0 || Math.hypot(e.clientX - pDown[0], e.clientY - pDown[1]) > 5) return;
    pointer.x = (e.clientX / window.innerWidth) * 2 - 1;
    pointer.y = -(e.clientY / window.innerHeight) * 2 + 1;
    raycaster.setFromCamera(pointer, floorCam);
    const hits = raycaster.intersectObjects(devGroup.children, true);
    selectFloorDevice(hits.length ? hits[0].object.userData.device : null);
  });

  useWebGL = true;
  document.getElementById('fallback').style.display = 'none';
  vp.style.display = 'block';
  document.getElementById('engineBadge').textContent = 'Three.js WebGL';

  webglCtrl = {
    sync() {
      const hScale = state.wallHeight / Math.max(0.5, SCENE.wall_height_m || 3.0);
      wallOuterGroup.scale.y = hScale;
      wallInnerGroup.scale.y = hScale;
      wallInnerGroup.visible = state.showInterior;
      zoneGroup.visible = state.showZones;
      devGroup.visible = state.showDevices;
      edgeLines.forEach(l => l.visible = state.showEdges);
      for (const comp of devMeshes) {
        const key = comp.userData.device.symbol_key;
        const sc = (key === 'door_lock' || key === 'home_cinema') ? 1.0 : state.componentScale;
        comp.scale.setScalar(sc);
      }
      if (state.selectedDevice) {
        haloMesh.visible = true;
        haloMesh.position.set(state.selectedDevice.x, state.selectedDevice.y, state.selectedDevice.z);
        haloMesh.rotation.y = state.selectedDevice.yaw || 0;
        haloMesh.scale.setScalar(Math.max(1.0, state.componentScale * 0.9));
      } else haloMesh.visible = false;
    },
    setDragMode(m) {
      const leftAct = (m === 'pan') ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
      floorCtrl.mouseButtons = { LEFT: leftAct, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
      galCtrl.mouseButtons = { LEFT: leftAct, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
    },
    panByPixels(dx, dy) {
      const ctrl = state.mode === 'gallery' ? galCtrl : floorCtrl;
      const cam = state.mode === 'gallery' ? galCam : floorCam;
      const right = new THREE.Vector3().setFromMatrixColumn(cam.matrix, 0);
      const up = new THREE.Vector3().setFromMatrixColumn(cam.matrix, 1);
      const dist = cam.position.distanceTo(ctrl.target);
      const scale = dist * 0.0014;
      const off = new THREE.Vector3().addScaledVector(right, -dx * scale).addScaledVector(up, dy * scale);
      cam.position.add(off); ctrl.target.add(off); ctrl.update();
    },
    setMode(m) {
      floorCtrl.enabled = (m === 'floor');
      galCtrl.enabled = (m === 'gallery');
      if (m === 'gallery') loadGallerySymbol(state.selectedSymbol);
    },
    selectGallerySymbol(k) { loadGallerySymbol(k); },
    resetGalleryCamera() { loadGallerySymbol(state.selectedSymbol); },
    focusDevice(d) {
      const nx = Math.sin(d.yaw || 0), nz = Math.cos(d.yaw || 0);
      const dims = d.dimensions_m || [0.15, 0.15, 0.05];
      const dist = Math.max(0.65, Math.max(dims[0], dims[1], dims[2]) * 2.8 * state.componentScale);
      floorCam.position.set(d.x + nx * dist, d.y + dist * 0.28, d.z + nz * dist);
      floorCtrl.target.set(d.x, d.y, d.z); floorCtrl.update();
    },
    setCamera(mode) {
      if (mode === 'top') floorCam.position.set(0, SCENE_RADIUS * 2.4, 0.01);
      else floorCam.position.set(SCENE_RADIUS * 1.4, SCENE_RADIUS * 1.15, SCENE_RADIUS * 1.5);
      floorCtrl.target.set(0, 0.5, 0); floorCtrl.update();
    },
  };
  webglCtrl.setDragMode(state.dragMode);
  webglCtrl.setMode(state.mode);
  webglCtrl.sync();

  window.addEventListener('resize', () => {
    const a = window.innerWidth / window.innerHeight;
    floorCam.aspect = a; floorCam.updateProjectionMatrix();
    galCam.aspect = a; galCam.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });
  (function animate() {
    requestAnimationFrame(animate);
    if (state.mode === 'gallery') {
      if (state.autoSpin) galTurntable.rotation.y += 0.008;
      galCtrl.update(); renderer.render(galScene, galCam);
    } else {
      floorCtrl.update(); renderer.render(floorScene, floorCam);
    }
  })();
} catch (_err) {
  // Cleanly stays on Offline Canvas 3D fallback
}
</script>
</body>
</html>
"""
