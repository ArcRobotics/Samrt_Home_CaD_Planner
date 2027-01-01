"""Pure-Data 2.5D / 3D White-Wall Extrusion Preview Engine (v2.1.0 — Zero PyQt6).

Generates a self-contained interactive HTML viewer from a `FloorSheet`:
  - Triangulated floor slab from `outer_wall_polygon`
  - Pastel-tinted room zone floor plates with labels
  - Extruded matte-white architectural walls (with doorway openings & header lintels!)
  - Color-coded 3D smart-home device markers at real-world mounting heights (1.40m UI, ceiling sensors, etc.)
  - Dual renderer: Three.js WebGL (with soft shadows + OrbitControls) + automatic zero-dependency
    HTML5 Canvas 3D painter's-algorithm fallback so it works 100% offline or without WebGL.
"""
from __future__ import annotations
import json
import math
import os
from typing import Dict, List, Optional, Tuple

from models import DoorMarker, FloorSheet, WallSegment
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
LOW_DEVICE_KEYS = {"flood_detector", "water_valve", "gas_valve", "gas_sensor"}
PANEL_DEVICE_KEYS = {"ha_panel", "network_rack", "nvr", "poe_switch"}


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
        # Sensible fallback: assume building max dimension is ~16 m
        u_per_m = max(span_x, span_y) / 16.0
    return (u_per_m, cx, cy)


def _split_wall_for_doors(
    wall: WallSegment,
    doors: List[DoorMarker],
    u_per_m: float,
    cx: float,
    cy: float,
    wall_height_m: float,
    door_height_m: float,
) -> List[dict]:
    """Split a wall segment into solid base->top prisms and lintel prisms over intersecting doors."""
    dx = wall.x1 - wall.x0
    dy = wall.y1 - wall.y0
    length_w = math.hypot(dx, dy)
    if length_w < 1e-4:
        return []

    raw_th_m = (wall.thickness / u_per_m) if wall.thickness > 0 else (0.22 if wall.is_outer else 0.15)
    th_m = max(0.10, min(0.35, raw_th_m))
    ux, uy = dx / length_w, dy / length_w

    # Collect parametric cutout intervals [t0, t1] in [0, length_w]
    cutouts: List[Tuple[float, float]] = []
    for dr in doors:
        if dr.radius <= 0:
            continue
        vx = dr.x - wall.x0
        vy = dr.y - wall.y0
        proj = vx * ux + vy * uy
        perp = abs(-uy * vx + ux * vy)
        if perp > dr.radius * 0.65:
            continue
        # Estimate door opening width (double door spans ~2*r, single door ~1*r)
        if dr.door_type == "double" and dr.second_hinge is not None:
            hx2, hy2 = dr.second_hinge
            proj2 = (hx2 - wall.x0) * ux + (hy2 - wall.y0) * uy
            a, b = min(proj, proj2), max(proj, proj2)
        else:
            a, b = proj, proj + dr.radius
            # Also try leaf end direction if available so cutout sits over the true opening
            if dr.leaf_end is not None:
                lx, ly = dr.leaf_end
                proj_l = (lx - wall.x0) * ux + (ly - wall.y0) * uy
                if abs(proj_l - proj) >= dr.radius * 0.45:
                    a, b = min(proj, proj_l), max(proj, proj_l)
        a = max(0.0, a)
        b = min(length_w, b)
        if b - a >= dr.radius * 0.35:
            cutouts.append((a, b))

    # Merge overlapping cutouts
    cutouts.sort()
    merged: List[Tuple[float, float]] = []
    for a, b in cutouts:
        if merged and a <= merged[-1][1] + 1e-3:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    def _to_m(px: float, py: float) -> Tuple[float, float]:
        # World X -> 3D X, World Y (up in 2D) -> -3D Z so top-down view matches 2D floor plan orientation!
        return (round((px - cx) / u_per_m, 4), round(-(py - cy) / u_per_m, 4))

    def _make_seg(t0: float, t1: float, z0: float, z1: float, is_lintel: bool = False) -> Optional[dict]:
        if t1 - t0 < max(0.03 * u_per_m, 1e-3):
            return None
        p0 = _to_m(wall.x0 + ux * t0, wall.y0 + uy * t0)
        p1 = _to_m(wall.x0 + ux * t1, wall.y0 + uy * t1)
        return {
            "x0": p0[0],
            "z0": p0[1],
            "x1": p1[0],
            "z1": p1[1],
            "thickness": round(th_m, 4),
            "y0": round(z0, 4),
            "y1": round(z1, 4),
            "is_outer": bool(wall.is_outer),
            "is_lintel": is_lintel,
        }

    out: List[dict] = []
    cursor = 0.0
    dh = min(door_height_m, wall_height_m - 0.15)
    for a, b in merged:
        s_pre = _make_seg(cursor, a, 0.0, wall_height_m, False)
        if s_pre:
            out.append(s_pre)
        if dh > 0.2 and wall_height_m > dh + 0.05:
            s_lin = _make_seg(a, b, dh, wall_height_m, True)
            if s_lin:
                out.append(s_lin)
        cursor = max(cursor, b)
    s_post = _make_seg(cursor, length_w, 0.0, wall_height_m, False)
    if s_post:
        out.append(s_post)
    return out


def _device_mount_height(symbol_key: str, wall_height_m: float) -> float:
    if symbol_key in LOW_DEVICE_KEYS:
        return 0.35
    if symbol_key in HEIGHT_140_KEYS:
        return 1.40
    if symbol_key in PANEL_DEVICE_KEYS:
        return 1.50
    if symbol_key in CEILING_DEVICE_KEYS:
        return max(1.80, round(wall_height_m - 0.12, 3))
    return 1.20


def build_3d_scene_data(
    floor: FloorSheet,
    wall_height_m: float = 3.0,
    door_height_m: float = 2.1,
) -> dict:
    """Build pure-data JSON-serializable 3D scene dictionary (metric, centered at origin)."""
    u_per_m, cx, cy = _resolve_scale_and_origin(floor)

    def _to_xz(px: float, py: float) -> List[float]:
        return [round((px - cx) / u_per_m, 4), round(-(py - cy) / u_per_m, 4)]

    # Floor slab contour
    if floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3:
        slab_poly = [_to_xz(px, py) for px, py in floor.outer_wall_polygon]
    else:
        xmin, ymin, xmax, ymax = floor.bounds
        slab_poly = [_to_xz(xmin, ymin), _to_xz(xmax, ymin), _to_xz(xmax, ymax), _to_xz(xmin, ymax)]

    # Zones (colored floor plates + labels)
    zones_out: List[dict] = []
    for rm in floor.rooms:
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

    # Walls (with doorway cutouts & lintels)
    walls_out: List[dict] = []
    for w in floor.walls:
        walls_out.extend(_split_wall_for_doors(w, floor.doors, u_per_m, cx, cy, wall_height_m, door_height_m))

    # Smart devices at realistic mounting heights
    devices_out: List[dict] = []
    for d in floor.devices:
        spec = SYMBOL_CATALOG.get(d.symbol_key, SYMBOL_CATALOG["generic_device"])
        pos = _to_xz(d.x, d.y)
        devices_out.append({
            "code": spec.code,
            "label": d.label or spec.display_name,
            "symbol_key": d.symbol_key,
            "color": spec.fill_hex,
            "stroke": spec.stroke_hex,
            "x": pos[0],
            "y": _device_mount_height(d.symbol_key, wall_height_m),
            "z": pos[1],
            "room": d.room_name,
        })

    return {
        "floor_name": floor.name,
        "wall_height_m": round(float(wall_height_m), 3),
        "door_height_m": round(float(door_height_m), 3),
        "units_per_meter": round(u_per_m, 4),
        "slab_polygon": slab_poly,
        "zones": zones_out,
        "walls": walls_out,
        "devices": devices_out,
    }


def export_3d_preview_html(
    floor: FloorSheet,
    output_html_path: str,
    project_name: str = "Arc",
    wall_height_m: float = 3.0,
    theme_mode: str = "dark",
) -> str:
    """Write a self-contained interactive 3D white-wall preview HTML file and return its path."""
    scene = build_3d_scene_data(floor, wall_height_m=wall_height_m)
    scene_json = json.dumps(scene, ensure_ascii=False)
    t = get_theme(theme_mode)
    is_dark = str(theme_mode).lower() != "light"
    canvas_bg = "#13161B" if is_dark else "#ECEAF3"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{project_name} — {floor.name} 3D White-Wall Preview</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; overflow: hidden;
    font-family: "Inter", "Segoe UI", Arial, sans-serif;
    background: {canvas_bg}; color: {t["text_primary"]};
  }}
  #viewport {{ position: fixed; inset: 0; width: 100vw; height: 100vh; }}
  #fallback {{ position: fixed; inset: 0; width: 100vw; height: 100vh; display: block; cursor: grab; }}
  #fallback:active {{ cursor: grabbing; }}
  .hud {{
    position: fixed; top: 14px; left: 14px; z-index: 20;
    background: {t["bg_surface"]}E6; border: 1px solid {t["border_default"]};
    border-left: 4px solid {t["accent_yellow"]};
    border-radius: 9px; padding: 10px 14px; backdrop-filter: blur(8px);
    min-width: 245px; max-width: 300px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.28);
  }}
  .hud h1 {{ margin: 0 0 2px; font-size: 13px; color: {t["accent_text"]}; letter-spacing: 0.3px; }}
  .hud .sub {{ font-size: 11px; color: {t["text_secondary"]}; margin-bottom: 8px; }}
  .ctrl {{ margin: 6px 0; font-size: 11px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
  .ctrl input[type="range"] {{ flex: 1; accent-color: {t["accent_yellow"]}; }}
  .toggles {{ display: grid; grid-template-columns: 1fr 1fr; gap: 4px 8px; margin: 7px 0; font-size: 11px; }}
  .toggles label {{ display: flex; align-items: center; gap: 5px; cursor: pointer; }}
  .btns {{ display: flex; gap: 5px; margin-top: 8px; }}
  button {{
    flex: 1; font-size: 10.5px; font-weight: 700; padding: 5px 6px;
    border-radius: 4px; cursor: pointer;
    background: {t["secondary_btn"]}; color: {t["text_primary"]};
    border: 1px solid {t["border_default"]};
  }}
  button:hover {{ border-color: {t["accent_yellow"]}; }}
  button.primary {{ background: {t["accent_yellow"]}; color: {t["text_on_yellow"]}; border-color: {t["accent_yellow"]}; }}
  .stats {{
    position: fixed; bottom: 12px; left: 14px; z-index: 20;
    background: {t["bg_surface"]}D9; border: 1px solid {t["border_default"]};
    border-radius: 6px; padding: 5px 10px; font-size: 11px; color: {t["text_secondary"]};
  }}
  .engine-badge {{
    position: fixed; bottom: 12px; right: 14px; z-index: 20;
    background: {t["bg_surface"]}D9; border: 1px solid {t["border_default"]};
    border-radius: 6px; padding: 5px 10px; font-size: 10.5px; font-weight: 700; color: {t["accent_text"]};
  }}
</style>
</head>
<body>
<canvas id="fallback"></canvas>
<div id="viewport" style="display:none;"></div>

<div class="hud">
  <h1>Arc 3D White-Wall Preview</h1>
  <div class="sub">{project_name} &bull; {floor.name}</div>
  <div class="ctrl">
    <span>Wall Height</span>
    <input id="rngHeight" type="range" min="2.2" max="4.5" step="0.1" value="{scene['wall_height_m']}">
    <strong id="lblHeight">{scene['wall_height_m']:.1f}m</strong>
  </div>
  <div class="toggles">
    <label><input id="chkInterior" type="checkbox" checked> Interior Walls</label>
    <label><input id="chkZones" type="checkbox" checked> Zones &amp; Labels</label>
    <label><input id="chkDevices" type="checkbox" checked> Smart Devices</label>
    <label><input id="chkEdges" type="checkbox" checked> Crisp Edges</label>
  </div>
  <div class="btns">
    <button id="btnIso" class="primary">Isometric</button>
    <button id="btnTop">Top View</button>
    <button id="btnReset">Reset</button>
  </div>
</div>

<div class="stats" id="statsBar">
  {len(scene['walls'])} wall prisms &bull; {len(scene['zones'])} zones &bull; {len(scene['devices'])} devices &bull; Drag to orbit, scroll to zoom
</div>
<div class="engine-badge" id="engineBadge">Offline Canvas 3D</div>

<script>
const SCENE = {scene_json};

const state = {{
  wallHeight: SCENE.wall_height_m || 3.0,
  showInterior: true,
  showZones: true,
  showDevices: true,
  showEdges: true,
  yaw: 0.72,
  pitch: 0.56,
  zoom: 1.0,
  panX: 0,
  panY: 0,
}};

function computeExtent() {{
  let maxR = 6.0;
  for (const p of SCENE.slab_polygon || []) {{
    maxR = Math.max(maxR, Math.hypot(p[0], p[1]));
  }}
  for (const w of SCENE.walls || []) {{
    maxR = Math.max(maxR, Math.hypot(w.x0, w.z0), Math.hypot(w.x1, w.z1));
  }}
  return maxR;
}}
const SCENE_RADIUS = computeExtent();

// ===================== ZERO-DEPENDENCY CANVAS 3D RENDERER =====================
const cv = document.getElementById('fallback');
const ctx = cv.getContext('2d');
let useWebGL = false;
let webglCtrl = null;

function resizeCanvas() {{
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.floor(window.innerWidth * dpr);
  cv.height = Math.floor(window.innerHeight * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (!useWebGL) renderFallback();
}}

function projectPt(x, y, z, w, h, fovScale) {{
  const cy = Math.cos(state.yaw), sy = Math.sin(state.yaw);
  const cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
  const rx = x * cy - z * sy;
  const rz = x * sy + z * cy;
  // Camera orbits above XZ plane at +Y, +Z looking down toward origin:
  // Higher Y and nearer +Z have SMALLER depth_away (drawn on top, larger persp).
  const ry = y * cp - rz * sp;
  const depth = -y * sp - rz * cp;
  const dist = SCENE_RADIUS * 2.9 / Math.max(0.25, state.zoom);
  const persp = dist / Math.max(0.5, dist + depth);
  return {{
    sx: w * 0.5 + state.panX + rx * fovScale * persp,
    sy: h * 0.56 + state.panY - ry * fovScale * persp,
    depth: depth,
    persp: persp,
  }};
}}

function shadeWhite(nx, ny, nz) {{
  const nl = Math.hypot(nx, ny, nz) || 1.0;
  const unx = nx / nl, uny = ny / nl, unz = nz / nl;
  const lx = 0.48, ly = 0.78, lz = 0.40;
  const dot = Math.max(0, unx * lx + uny * ly + unz * lz);
  const v = Math.round(192 + dot * 56);
  return `rgb(${{v}}, ${{v}}, ${{Math.min(255, v + 3)}})`;
}}

function hexToRgba(hex, alpha) {{
  const h = (hex || '#CBD5E1').replace('#', '');
  const r = parseInt(h.slice(0, 2), 16) || 200;
  const g = parseInt(h.slice(2, 4), 16) || 210;
  const b = parseInt(h.slice(4, 6), 16) || 220;
  return `rgba(${{r}},${{g}},${{b}},${{alpha}})`;
}}

function wallBoxFaces(w, hScale) {{
  const dx = w.x1 - w.x0, dz = w.z1 - w.z0;
  const L = Math.hypot(dx, dz);
  if (L < 1e-4) return [];
  const ux = dx / L, uz = dz / L;
  const nx = -uz * (w.thickness * 0.5), nz = ux * (w.thickness * 0.5);
  const y0 = w.y0 * hScale;
  const y1 = (w.is_lintel ? SCENE.wall_height_m : w.y1) * (w.is_lintel ? 1.0 : hScale);
  const yTop = Math.max(y0 + 0.05, w.is_lintel ? state.wallHeight : y1);
  const yBot = w.is_lintel ? Math.min(state.wallHeight - 0.15, w.y0) : 0;

  const p0 = [w.x0 - nx, yBot, w.z0 - nz];
  const p1 = [w.x1 - nx, yBot, w.z1 - nz];
  const p2 = [w.x1 + nx, yBot, w.z1 + nz];
  const p3 = [w.x0 + nx, yBot, w.z0 + nz];
  const q0 = [p0[0], yTop, p0[2]];
  const q1 = [p1[0], yTop, p1[2]];
  const q2 = [p2[0], yTop, p2[2]];
  const q3 = [p3[0], yTop, p3[2]];

  const edgeCol = w.is_outer ? '#334155' : '#64748B';
  return [
    {{ pts: [p0, p1, q1, q0], fill: shadeWhite(-nx, 0.25, -nz), stroke: edgeCol }},
    {{ pts: [p2, p3, q3, q2], fill: shadeWhite(nx, 0.25, nz), stroke: edgeCol }},
    {{ pts: [p1, p2, q2, q1], fill: shadeWhite(ux, 0.25, uz), stroke: edgeCol }},
    {{ pts: [p3, p0, q0, q3], fill: shadeWhite(-ux, 0.25, -uz), stroke: edgeCol }},
    {{ pts: [q0, q1, q2, q3], fill: '#FFFFFF', stroke: edgeCol }},
  ];
}}

function renderFallback() {{
  const W = window.innerWidth, H = window.innerHeight;
  ctx.clearRect(0, 0, W, H);

  // Subtle backdrop gradient
  const bg = ctx.createLinearGradient(0, 0, 0, H);
  if ({'true' if is_dark else 'false'}) {{
    bg.addColorStop(0, '#1B2028');
    bg.addColorStop(1, '#111419');
  }} else {{
    bg.addColorStop(0, '#F6F5F9');
    bg.addColorStop(1, '#DFDCEB');
  }}
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  const fovScale = (Math.min(W, H) * 0.42 / Math.max(2, SCENE_RADIUS)) * state.zoom;
  const hScale = state.wallHeight / Math.max(0.5, SCENE.wall_height_m || 3.0);

  // 1. Floor slab
  if (SCENE.slab_polygon && SCENE.slab_polygon.length >= 3) {{
    ctx.beginPath();
    SCENE.slab_polygon.forEach((pt, idx) => {{
      const p = projectPt(pt[0], 0, pt[1], W, H, fovScale);
      if (idx === 0) ctx.moveTo(p.sx, p.sy);
      else ctx.lineTo(p.sx, p.sy);
    }});
    ctx.closePath();
    ctx.fillStyle = {'"rgba(226, 232, 240, 0.92)"' if is_dark else '"rgba(255, 255, 255, 0.96)"'};
    ctx.fill();
    ctx.strokeStyle = '#64748B';
    ctx.lineWidth = 1.4;
    ctx.stroke();
  }}

  // 2. Room Zone Plates
  if (state.showZones) {{
    for (const z of SCENE.zones || []) {{
      if (!z.polygon || z.polygon.length < 3) continue;
      ctx.beginPath();
      z.polygon.forEach((pt, idx) => {{
        const p = projectPt(pt[0], 0.02, pt[1], W, H, fovScale);
        if (idx === 0) ctx.moveTo(p.sx, p.sy);
        else ctx.lineTo(p.sx, p.sy);
      }});
      ctx.closePath();
      ctx.fillStyle = hexToRgba(z.color, 0.52);
      ctx.fill();
      ctx.strokeStyle = 'rgba(71, 85, 105, 0.35)';
      ctx.lineWidth = 0.8;
      ctx.stroke();
    }}
  }}

  // 3. Depth-sorted extruded white wall quads
  const faces = [];
  for (const w of SCENE.walls || []) {{
    if (!state.showInterior && !w.is_outer) continue;
    for (const f of wallBoxFaces(w, hScale)) {{
      const ppts = f.pts.map(pt => projectPt(pt[0], pt[1], pt[2], W, H, fovScale));
      const avgD = (ppts[0].depth + ppts[1].depth + ppts[2].depth + ppts[3].depth) * 0.25;
      faces.push({{ ppts, fill: f.fill, stroke: f.stroke, avgD }});
    }}
  }}
  faces.sort((a, b) => b.avgD - a.avgD);

  for (const f of faces) {{
    ctx.beginPath();
    ctx.moveTo(f.ppts[0].sx, f.ppts[0].sy);
    ctx.lineTo(f.ppts[1].sx, f.ppts[1].sy);
    ctx.lineTo(f.ppts[2].sx, f.ppts[2].sy);
    ctx.lineTo(f.ppts[3].sx, f.ppts[3].sy);
    ctx.closePath();
    ctx.fillStyle = f.fill;
    ctx.fill();
    if (state.showEdges) {{
      ctx.strokeStyle = f.stroke;
      ctx.lineWidth = 0.65;
      ctx.stroke();
    }}
  }}

  // 4. Smart Devices (at real mounting heights)
  if (state.showDevices) {{
    const devs = (SCENE.devices || []).map(d => ({{
      d,
      p: projectPt(d.x, Math.min(d.y, state.wallHeight - 0.08), d.z, W, H, fovScale),
      b: projectPt(d.x, 0.04, d.z, W, H, fovScale),
    }})).sort((a, b) => b.p.depth - a.p.depth);
    for (const item of devs) {{
      ctx.beginPath();
      ctx.moveTo(item.b.sx, item.b.sy);
      ctx.lineTo(item.p.sx, item.p.sy);
      ctx.strokeStyle = 'rgba(235, 98, 46, 0.45)';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(item.p.sx, item.p.sy, Math.max(4, 5.5 * item.p.persp), 0, Math.PI * 2);
      ctx.fillStyle = item.d.color || '#EB622E';
      ctx.fill();
      ctx.strokeStyle = '#0F172A';
      ctx.lineWidth = 1.1;
      ctx.stroke();
    }}
  }}

  // 5. Floating Zone Labels
  if (state.showZones) {{
    ctx.font = '700 10px Inter, Segoe UI, Arial, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (const z of SCENE.zones || []) {{
      const p = projectPt(z.cx, 0.06, z.cz, W, H, fovScale);
      const tw = ctx.measureText(z.name).width + 8;
      ctx.fillStyle = 'rgba(15, 23, 42, 0.72)';
      ctx.fillRect(p.sx - tw * 0.5, p.sy - 8, tw, 16);
      ctx.fillStyle = '#F8FAFC';
      ctx.fillText(z.name, p.sx, p.sy);
    }}
  }}
}}

// Mouse / Wheel controls for Canvas 3D fallback
let dragging = false, lastX = 0, lastY = 0;
cv.addEventListener('mousedown', e => {{ dragging = true; lastX = e.clientX; lastY = e.clientY; }});
window.addEventListener('mouseup', () => dragging = false);
window.addEventListener('mousemove', e => {{
  if (!dragging || useWebGL) return;
  const dx = e.clientX - lastX, dy = e.clientY - lastY;
  lastX = e.clientX; lastY = e.clientY;
  state.yaw += dx * 0.008;
  state.pitch = Math.max(0.18, Math.min(1.52, state.pitch + dy * 0.008));
  renderFallback();
}});
cv.addEventListener('wheel', e => {{
  if (useWebGL) return;
  e.preventDefault();
  state.zoom = Math.max(0.35, Math.min(4.0, state.zoom * (e.deltaY < 0 ? 1.12 : 0.89)));
  renderFallback();
}}, {{ passive: false }});

// Wire HUD controls
function syncAll() {{
  document.getElementById('lblHeight').textContent = state.wallHeight.toFixed(1) + 'm';
  if (useWebGL && webglCtrl) webglCtrl.sync();
  else renderFallback();
}}

document.getElementById('rngHeight').addEventListener('input', e => {{
  state.wallHeight = parseFloat(e.target.value);
  syncAll();
}});
document.getElementById('chkInterior').addEventListener('change', e => {{ state.showInterior = e.target.checked; syncAll(); }});
document.getElementById('chkZones').addEventListener('change', e => {{ state.showZones = e.target.checked; syncAll(); }});
document.getElementById('chkDevices').addEventListener('change', e => {{ state.showDevices = e.target.checked; syncAll(); }});
document.getElementById('chkEdges').addEventListener('change', e => {{ state.showEdges = e.target.checked; syncAll(); }});
document.getElementById('btnIso').addEventListener('click', () => {{
  state.yaw = 0.72; state.pitch = 0.56; state.zoom = 1.0; state.panX = 0; state.panY = 0;
  if (useWebGL && webglCtrl) webglCtrl.setCamera('iso'); else renderFallback();
}});
document.getElementById('btnTop').addEventListener('click', () => {{
  state.yaw = 0.0; state.pitch = 1.50; state.zoom = 1.05; state.panX = 0; state.panY = 0;
  if (useWebGL && webglCtrl) webglCtrl.setCamera('top'); else renderFallback();
}});
document.getElementById('btnReset').addEventListener('click', () => {{
  state.wallHeight = SCENE.wall_height_m || 3.0;
  document.getElementById('rngHeight').value = state.wallHeight;
  state.yaw = 0.72; state.pitch = 0.56; state.zoom = 1.0; state.panX = 0; state.panY = 0;
  if (useWebGL && webglCtrl) webglCtrl.setCamera('iso');
  syncAll();
}});

window.addEventListener('resize', resizeCanvas);
resizeCanvas();
</script>

<!-- Optional Three.js WebGL Upgrade (auto-falls back cleanly to Offline Canvas 3D if unavailable) -->
<script type="module">
try {{
  const THREE = await import('https://unpkg.com/three@0.160.0/build/three.module.js');
  const {{ OrbitControls }} = await import('https://unpkg.com/three@0.160.0/examples/jsm/controls/OrbitControls.js');
  const vp = document.getElementById('viewport');
  const renderer = new THREE.WebGLRenderer({{ antialias: true }});
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  vp.appendChild(renderer.domElement);

  const scene3 = new THREE.Scene();
  scene3.background = new THREE.Color({'"#16191D"' if is_dark else '"#ECEAF3"'});
  const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.1, 400);
  camera.position.set(SCENE_RADIUS * 1.4, SCENE_RADIUS * 1.15, SCENE_RADIUS * 1.5);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;

  scene3.add(new THREE.AmbientLight(0xffffff, 0.72));
  const sun = new THREE.DirectionalLight(0xffffff, 0.85);
  sun.position.set(SCENE_RADIUS * 1.2, SCENE_RADIUS * 2.0, SCENE_RADIUS * 0.9);
  sun.castShadow = true;
  scene3.add(sun);

  const grid = new THREE.GridHelper(Math.ceil(SCENE_RADIUS * 2.6), 26, 0x334155, 0x262B33);
  grid.position.y = -0.04;
  scene3.add(grid);

  if (SCENE.slab_polygon && SCENE.slab_polygon.length >= 3) {{
    const s = new THREE.Shape();
    SCENE.slab_polygon.forEach((pt, i) => i === 0 ? s.moveTo(pt[0], -pt[1]) : s.lineTo(pt[0], -pt[1]));
    const geo = new THREE.ShapeGeometry(s);
    geo.rotateX(-Math.PI / 2);
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({{ color: 0xe2e8f0, roughness: 0.92 }}));
    mesh.receiveShadow = true;
    scene3.add(mesh);
  }}

  const zoneGroup = new THREE.Group();
  for (const z of SCENE.zones || []) {{
    if (!z.polygon || z.polygon.length < 3) continue;
    const s = new THREE.Shape();
    z.polygon.forEach((pt, i) => i === 0 ? s.moveTo(pt[0], -pt[1]) : s.lineTo(pt[0], -pt[1]));
    const geo = new THREE.ShapeGeometry(s);
    geo.rotateX(-Math.PI / 2);
    const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({{ color: z.color, transparent: true, opacity: 0.55 }}));
    m.position.y = 0.015;
    zoneGroup.add(m);
  }}
  scene3.add(zoneGroup);

  const wallMat = new THREE.MeshStandardMaterial({{ color: 0xf8fafc, roughness: 0.85, metalness: 0.02 }});
  const edgeMat = new THREE.LineBasicMaterial({{ color: 0x334155 }});
  const wallOuterGroup = new THREE.Group();
  const wallInnerGroup = new THREE.Group();
  const edgeLines = [];

  for (const w of SCENE.walls || []) {{
    const dx = w.x1 - w.x0, dz = w.z1 - w.z0;
    const len = Math.hypot(dx, dz);
    if (len < 0.02) continue;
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
    eLine.position.copy(mesh.position);
    grp.add(eLine);
    edgeLines.push(eLine);
    grp.userData = w;
    (w.is_outer ? wallOuterGroup : wallInnerGroup).add(grp);
  }}
  scene3.add(wallOuterGroup);
  scene3.add(wallInnerGroup);

  const devGroup = new THREE.Group();
  for (const d of SCENE.devices || []) {{
    const s = new THREE.Mesh(new THREE.SphereGeometry(0.16, 12, 12), new THREE.MeshStandardMaterial({{ color: d.color || '#EB622E' }}));
    s.position.set(d.x, d.y, d.z);
    devGroup.add(s);
  }}
  scene3.add(devGroup);

  useWebGL = true;
  document.getElementById('fallback').style.display = 'none';
  vp.style.display = 'block';
  document.getElementById('engineBadge').textContent = 'Three.js WebGL';

  webglCtrl = {{
    sync() {{
      const scale = state.wallHeight / Math.max(0.5, SCENE.wall_height_m || 3.0);
      wallOuterGroup.scale.y = scale;
      wallInnerGroup.scale.y = scale;
      wallInnerGroup.visible = state.showInterior;
      zoneGroup.visible = state.showZones;
      devGroup.visible = state.showDevices;
      edgeLines.forEach(l => l.visible = state.showEdges);
    }},
    setCamera(mode) {{
      if (mode === 'top') {{
        camera.position.set(0, SCENE_RADIUS * 2.4, 0.01);
      }} else {{
        camera.position.set(SCENE_RADIUS * 1.4, SCENE_RADIUS * 1.15, SCENE_RADIUS * 1.5);
      }}
      controls.target.set(0, 0.5, 0);
      controls.update();
    }},
  }};
  webglCtrl.sync();
  window.addEventListener('resize', () => {{
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  }});
  (function animate() {{
    requestAnimationFrame(animate);
    controls.update();
    renderer.render(scene3, camera);
  }})();
}} catch (_err) {{
  // Cleanly stays on Offline Canvas 3D fallback
}}
</script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(output_html_path)), exist_ok=True)
    with open(output_html_path, "w", encoding="utf-8") as f:
        f.write(html)
    return output_html_path
