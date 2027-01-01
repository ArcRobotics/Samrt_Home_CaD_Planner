"""Architectural Wall Detection, Complex Outer-Wall Envelope Extraction & Wall-Snapped Room Polygons (v1.5).

Pipeline:
  1. Filter architectural straight segments (skipping hidden layers, exclusion zones, right-side title/legend
     sidebars, outer drawing sheet borders, furniture/dimension/hatch layers, and colored dimension hairlines).
     Automatically detects if the drawing uses distinct architectural lineweights (e.g. >= 0.40 pt in CAD PDFs
     or >= 0.25 mm in DXF) and prioritizes thick wall strokes while ignoring fine furniture/hatch hairlines.
  2. Detect parallel double-line architectural walls at any angle (0, 90, 45, angled exterior bay walls) plus
     long wall-layer or heavy-lineweight architectural strokes, merging collinear overlaps into clean WallSegments.
  3. Build a padded 2D occupancy grid (Pillow), seal doorway/window openings, flood-fill exterior space from
     the outside border, isolate the main complex (villa/apartment) footprint component, trace & simplify its
     exact exterior perimeter polygon (`outer_wall_polygon`), and classify every WallSegment as `is_outer=True`
     (complex outer wall) or `is_outer=False` (interior partition wall).
  4. Snap auto-detected RoomZone boundaries to their true enclosing architectural walls via doorway-bridged
     interior flood-fill (preventing leaks into adjacent rooms, with wall ray-cast fallback for open-plan
     spaces, and never overwriting manually highlighted rooms).
"""
from __future__ import annotations
import math
from collections import deque
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

from models import DoorMarker, ExclusionZone, RoomZone, WallSegment, new_id
from cad_loader import LoadedPlan
from detectors import _estimate_legend_x_cutoff, _point_in_exclusions


CLUTTER_LAYER_TOKENS = (
    "dim", "furn", "fur", "move", "hatch", "text", "anno", "grid", "axis", "defpoint",
    "title", "border", "frame", "sheet", "legend", "sym", "elec", "knx",
    "hvac", "plumb", "sanit", "tree", "plant", "car", "tile", "pattern",
    "note", "callout", "tag", "stamp", "logo", "viewport", "vport",
)

WALL_LAYER_TOKENS = (
    "wall", "wal", "a-wall", "m-wall", "arc-wal", "struct", "struc", "col", "clmn", "conc", "masonry",
    "partition", "arch_wall", "جدار", "حوائط", "حائط", "اعمده", "أعمدة",
)


OPENING_LAYER_TOKENS = (
    "door", "doors", "window", "windows", "glaz", "glass", "shutter",
)

WINDOW_LAYER_TOKENS = (
    "window", "windows", "glaz", "glass",
)


def _is_clutter_layer(layer: str) -> bool:
    low = (layer or "").lower()
    if any(w in low for w in WALL_LAYER_TOKENS):
        return False
    return any(tok in low for tok in CLUTTER_LAYER_TOKENS)


def _is_explicit_wall_layer(layer: str) -> bool:
    low = (layer or "").lower()
    return any(w in low for w in WALL_LAYER_TOKENS)


def _is_opening_layer(layer: str) -> bool:
    low = (layer or "").lower()
    if _is_explicit_wall_layer(low):
        return False
    return any(tok in low for tok in OPENING_LAYER_TOKENS)


def _is_window_layer(layer: str) -> bool:
    low = (layer or "").lower()
    if _is_explicit_wall_layer(low):
        return False
    return any(tok in low for tok in WINDOW_LAYER_TOKENS)


def _is_colorful_annotation_color(col: Tuple[int, int, int]) -> bool:
    """Detect saturated orange/red/green annotation/dimension/plant strokes in CAD PDFs (black/gray walls are neutral)."""
    r, g, b = col
    return (max(r, g, b) - min(r, g, b)) > 55


def _extract_raw_segments(
    plan: LoadedPlan,
    hidden_layers: Optional[List[str]] = None,
    exclusions: Optional[List[ExclusionZone]] = None,
) -> Tuple[List[Tuple[float, float, float, float, str, float]], Tuple[float, float, float, float], bool, List[Tuple[float, float, float, float]]]:
    """Return filtered architectural straight segments (x0, y0, x1, y1, layer, lineweight),
    active geometry bounds, whether distinct thick wall lineweights were detected, and facade seal segments.
    """
    hidden = set(hidden_layers or [])
    legend_x = _estimate_legend_x_cutoff(plan)
    px0, py0, px1, py1 = plan.bounds
    pw = max(1.0, px1 - px0)
    ph = max(1.0, py1 - py0)
    full_span = max(pw, ph)

    all_segs: List[Tuple[float, float, float, float, str, float, Tuple[int, int, int]]] = []
    window_segs: List[Tuple[float, float, float, float]] = []
    min_seg_len = full_span * 0.0025

    def _is_pdf_border(ax: float, ay: float, bx: float, by: float) -> bool:
        if plan.source_type != "pdf":
            return False
        dx, dy = abs(bx - ax), abs(by - ay)
        if dy <= ph * 0.006 and (max(ay, by) <= py0 + ph * 0.015 or min(ay, by) >= py1 - ph * 0.015):
            return True
        if dx <= pw * 0.006 and (max(ax, bx) <= px0 + pw * 0.009 or min(ax, bx) >= px1 - pw * 0.009):
            return True
        if dx >= pw * 0.95 and dy <= ph * 0.008:
            return True
        if dy >= ph * 0.95 and dx <= pw * 0.008:
            return True
        return False

    def _maybe_collect(ax: float, ay: float, bx: float, by: float, layer: str, lw: float, col: Tuple[int, int, int]) -> None:
        L = math.hypot(bx - ax, by - ay)
        if L < min_seg_len:
            return
        mx, my = 0.5 * (ax + bx), 0.5 * (ay + by)
        if legend_x is not None and (mx >= legend_x or max(ax, bx) >= legend_x + pw * 0.03):
            return
        if _point_in_exclusions(mx, my, exclusions):
            return
        if _is_pdf_border(ax, ay, bx, by):
            return
        if _is_window_layer(layer):
            window_segs.append((ax, ay, bx, by))
            return
        if _is_opening_layer(layer):
            return
        all_segs.append((ax, ay, bx, by, layer, lw, col))

    for seg in plan.segments:
        if seg.is_dimension or seg.layer in hidden or _is_clutter_layer(seg.layer):
            continue
        if seg.kind == "line" and len(seg.points) == 2:
            (x0, y0), (x1, y1) = seg.points
            _maybe_collect(x0, y0, x1, y1, seg.layer, seg.lineweight, seg.color)
        elif seg.kind == "polyline" and len(seg.points) >= 2:
            for i in range(len(seg.points) - 1):
                x0, y0 = seg.points[i]
                x1, y1 = seg.points[i + 1]
                _maybe_collect(x0, y0, x1, y1, seg.layer, seg.lineweight, seg.color)

    if not all_segs:
        return [], plan.bounds, False, []

    # Check if the drawing encodes architectural walls using heavier lineweights (common in AutoCAD PDFs & layered DXFs)
    heavy_segs = [s for s in all_segs if s[5] >= 0.65 and not _is_colorful_annotation_color(s[6])]
    med_segs = [s for s in all_segs if s[5] >= 0.30 and not _is_colorful_annotation_color(s[6])]
    has_heavy_tier = (len(heavy_segs) >= 120) and (len(heavy_segs) <= len(all_segs) * 0.30)
    has_distinct_lw = has_heavy_tier or ((len(med_segs) >= 40) and (len(med_segs) <= len(all_segs) * 0.55))

    if has_heavy_tier:
        # Two-tier CAD PDF (e.g. walls at 0.72-0.96 pt, furniture/dims at 0.48 pt, hatches at 0.0 pt):
        # Keep ONLY structural heavy-lineweight segments (>= 0.65 pt), eliminating furniture, sofas, and dim lines!
        raw = [(s[0], s[1], s[2], s[3], s[4], s[5]) for s in heavy_segs]
    elif has_distinct_lw:
        raw = [(s[0], s[1], s[2], s[3], s[4], s[5]) for s in med_segs]
    else:
        # Uniform lineweight drawing (standard DXF): drop saturated annotation colors if PDF, keep neutral architectural lines
        if plan.source_type == "pdf":
            neutral = [s for s in all_segs if not _is_colorful_annotation_color(s[6])]
            chosen = neutral if len(neutral) >= 40 else all_segs
        else:
            chosen = all_segs
        raw = [(s[0], s[1], s[2], s[3], s[4], s[5]) for s in chosen]

    if not raw:
        return [], plan.bounds, False, []

    xs = [p for s in raw for p in (s[0], s[2])]
    ys = [p for s in raw for p in (s[1], s[3])]
    if len(xs) > 40:
        xs_s, ys_s = sorted(xs), sorted(ys)
        lo = int(len(xs_s) * 0.004)
        hi = max(lo + 1, int(len(xs_s) * 0.996) - 1)
        ab = (xs_s[lo], ys_s[lo], xs_s[hi], ys_s[hi])
    else:
        ab = (min(xs), min(ys), max(xs), max(ys))

    active_span = max(ab[2] - ab[0], ab[3] - ab[1], 1.0)
    win_pad = active_span * 0.08
    ab_wx0, ab_wy0, ab_wx1, ab_wy1 = ab[0] - win_pad, ab[1] - win_pad, ab[2] + win_pad, ab[3] + win_pad

    # Non-dimension medium/heavy neutral architectural lines (>= 1.8% span) + nearby window-layer lines
    # used ONLY to seal facade windows for outer envelope
    seal_min = full_span * 0.018
    facade_seal = [
        (s[0], s[1], s[2], s[3])
        for s in all_segs
        if (not _is_colorful_annotation_color(s[6]))
        and (s[5] >= 0.30 if has_distinct_lw else True)
        and math.hypot(s[2] - s[0], s[3] - s[1]) >= seal_min
    ]
    for wx0, wy0, wx1, wy1 in window_segs:
        wmx, wmy = 0.5 * (wx0 + wx1), 0.5 * (wy0 + wy1)
        if ab_wx0 <= wmx <= ab_wx1 and ab_wy0 <= wmy <= ab_wy1:
            facade_seal.append((wx0, wy0, wx1, wy1))
    return raw, ab, has_distinct_lw, facade_seal


def _merge_collinear_walls(
    items: List[Tuple[float, float, float, float, float, str, float]],
    angle_tol_deg: float = 3.0,
    perp_tol: float = 2.0,
    gap_tol: float = 3.0,
) -> List[Tuple[float, float, float, float, float, str, float]]:
    if not items:
        return []

    buckets: Dict[int, List[Tuple[float, float, float, float, float, str, float, float]]] = {}
    for x0, y0, x1, y1, th, lyr, conf in items:
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0
        b = int(round(ang / angle_tol_deg)) % int(round(180.0 / angle_tol_deg))
        buckets.setdefault(b, []).append((x0, y0, x1, y1, th, lyr, conf, ang))

    merged_out: List[Tuple[float, float, float, float, float, str, float]] = []

    for _b, group in buckets.items():
        rep = max(group, key=lambda g: math.hypot(g[2] - g[0], g[3] - g[1]))
        rad = math.radians(rep[7])
        ux, uy = math.cos(rad), math.sin(rad)
        nx, ny = -uy, ux

        proj = []
        for x0, y0, x1, y1, th, lyr, conf, _ang in group:
            u0 = x0 * ux + y0 * uy
            u1 = x1 * ux + y1 * uy
            n0 = x0 * nx + y0 * ny
            n1 = x1 * nx + y1 * ny
            proj.append((0.5 * (n0 + n1), min(u0, u1), max(u0, u1), th, lyr, conf))

        proj.sort(key=lambda t: t[0])
        clusters: List[List[Tuple[float, float, float, float, str, float]]] = []
        for p in proj:
            if not clusters or abs(p[0] - clusters[-1][-1][0]) > perp_tol:
                clusters.append([p])
            else:
                clusters[-1].append(p)

        for cl in clusters:
            cl.sort(key=lambda t: t[1])
            cur_n_sum = cl[0][0] * (cl[0][2] - cl[0][1])
            cur_w_sum = max(1e-4, cl[0][2] - cl[0][1])
            cur_u0, cur_u1 = cl[0][1], cl[0][2]
            cur_th = cl[0][3]
            cur_lyr = cl[0][4]
            cur_conf = cl[0][5]

            def _emit() -> None:
                avg_n = cur_n_sum / cur_w_sum
                wx0 = cur_u0 * ux + avg_n * nx
                wy0 = cur_u0 * uy + avg_n * ny
                wx1 = cur_u1 * ux + avg_n * nx
                wy1 = cur_u1 * uy + avg_n * ny
                merged_out.append((wx0, wy0, wx1, wy1, cur_th, cur_lyr, cur_conf))

            for n_val, u0, u1, th, lyr, conf in cl[1:]:
                if u0 <= cur_u1 + gap_tol:
                    w = max(1e-4, u1 - u0)
                    cur_n_sum += n_val * w
                    cur_w_sum += w
                    cur_u1 = max(cur_u1, u1)
                    cur_th = max(cur_th, th)
                    cur_conf = max(cur_conf, conf)
                else:
                    _emit()
                    w = max(1e-4, u1 - u0)
                    cur_n_sum = n_val * w
                    cur_w_sum = w
                    cur_u0, cur_u1 = u0, u1
                    cur_th = th
                    cur_lyr = lyr
                    cur_conf = conf
            _emit()

    return merged_out


def _douglas_peucker(pts: List[Tuple[float, float]], eps: float) -> List[Tuple[float, float]]:
    if len(pts) <= 3:
        return pts

    def _pt_line_dist(p: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = dx * dx + dy * dy
        if l2 < 1e-12:
            return math.hypot(p[0] - a[0], p[1] - a[1])
        t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2
        t = max(0.0, min(1.0, t))
        return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))

    dmax = 0.0
    idx = 0
    for i in range(1, len(pts) - 1):
        d = _pt_line_dist(pts[i], pts[0], pts[-1])
        if d > dmax:
            dmax = d
            idx = i
    if dmax > eps:
        left = _douglas_peucker(pts[: idx + 1], eps)
        right = _douglas_peucker(pts[idx:], eps)
        return left[:-1] + right
    return [pts[0], pts[-1]]


def _simplify_closed_polygon(pts: List[Tuple[float, float]], eps: float) -> List[Tuple[float, float]]:
    if len(pts) < 4:
        return pts
    p0 = pts[0]
    far_idx = max(range(1, len(pts)), key=lambda i: math.hypot(pts[i][0] - p0[0], pts[i][1] - p0[1]))
    half1 = _douglas_peucker(pts[: far_idx + 1], eps)
    half2 = _douglas_peucker(pts[far_idx:] + [p0], eps)
    combined = half1[:-1] + half2[:-1]
    cleaned: List[Tuple[float, float]] = []
    for p in combined:
        if not cleaned or math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) > eps * 0.5:
            cleaned.append(p)
    if len(cleaned) >= 2 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) <= eps * 0.5:
        cleaned.pop()
    return cleaned


def _trace_binary_contour(mask: bytearray, gw: int, gh: int) -> List[Tuple[int, int]]:
    start = None
    for y in range(1, gh - 1):
        row_off = y * gw
        for x in range(1, gw - 1):
            if mask[row_off + x]:
                start = (x, y)
                break
        if start:
            break
    if start is None:
        return []

    nbrs = [(-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1)]
    contour: List[Tuple[int, int]] = [start]
    cx, cy = start
    backtrack_dir = 0
    max_steps = gw * gh * 2

    for _ in range(max_steps):
        found = False
        for k in range(8):
            d = (backtrack_dir + k) % 8
            nx, ny = cx + nbrs[d][0], cy + nbrs[d][1]
            if 0 <= nx < gw and 0 <= ny < gh and mask[ny * gw + nx]:
                cx, cy = nx, ny
                backtrack_dir = (d + 5) % 8
                found = True
                break
        if not found:
            break
        if (cx, cy) == start and len(contour) > 3:
            break
        contour.append((cx, cy))

    return contour


def _find_largest_component(mask: bytearray, gw: int, gh: int) -> bytearray:
    visited = bytearray(gw * gh)
    best_comp: List[int] = []

    for idx in range(gw * gh):
        if mask[idx] and not visited[idx]:
            comp: List[int] = []
            q = deque([idx])
            visited[idx] = 1
            while q:
                cur = q.popleft()
                comp.append(cur)
                x = cur % gw
                y = cur // gw
                if x > 0:
                    ni = cur - 1
                    if mask[ni] and not visited[ni]:
                        visited[ni] = 1
                        q.append(ni)
                if x + 1 < gw:
                    ni = cur + 1
                    if mask[ni] and not visited[ni]:
                        visited[ni] = 1
                        q.append(ni)
                if y > 0:
                    ni = cur - gw
                    if mask[ni] and not visited[ni]:
                        visited[ni] = 1
                        q.append(ni)
                if y + 1 < gh:
                    ni = cur + gw
                    if mask[ni] and not visited[ni]:
                        visited[ni] = 1
                        q.append(ni)
            if len(comp) > len(best_comp):
                best_comp = comp

    out = bytearray(gw * gh)
    for idx in best_comp:
        out[idx] = 1
    return out


def _find_doorway_bridge_lines(
    walls: List[WallSegment], max_door_gap: float
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Find short doorway/opening gaps where a wall endpoint aligns toward another wall (for sealing rooms)."""
    bridges: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    for i, w in enumerate(walls):
        dx, dy = w.x1 - w.x0, w.y1 - w.y0
        L = math.hypot(dx, dy)
        if L < 1e-4:
            continue
        ux, uy = dx / L, dy / L
        for tip, dir_x, dir_y in (((w.x0, w.y0), -ux, -uy), ((w.x1, w.y1), ux, uy)):
            best_t = max_door_gap + 1.0
            best_hit = None
            for j, w2 in enumerate(walls):
                if i == j:
                    continue
                sx, sy = w2.x1 - w2.x0, w2.y1 - w2.y0
                denom = dir_x * sy - dir_y * sx
                if abs(denom) > 1e-5:
                    qx, qy = w2.x0 - tip[0], w2.y0 - tip[1]
                    t = (qx * sy - qy * sx) / denom
                    u = (qx * dir_y - qy * dir_x) / denom
                    if 0.5 < t <= max_door_gap and -0.05 <= u <= 1.05 and t < best_t:
                        best_t = t
                        best_hit = (tip[0] + dir_x * t, tip[1] + dir_y * t)
                else:
                    for end2 in ((w2.x0, w2.y0), (w2.x1, w2.y1)):
                        vx, vy = end2[0] - tip[0], end2[1] - tip[1]
                        along = vx * dir_x + vy * dir_y
                        perp = abs(vx * (-dir_y) + vy * dir_x)
                        if 0.5 < along <= max_door_gap and perp <= max(w.thickness, w2.thickness, max_door_gap * 0.14) and along < best_t:
                            best_t = along
                            best_hit = end2
            if best_hit is not None:
                bridges.append((tip, best_hit))
    return bridges


def _build_grid_envelope(
    walls: List[WallSegment],
    doors: Optional[List[DoorMarker]],
    active_bounds: Tuple[float, float, float, float],
    grid_max: int = 380,
    bridge_doorways: bool = False,
    facade_seal_segs: Optional[List[Tuple[float, float, float, float]]] = None,
) -> Tuple[bytearray, bytearray, bytearray, int, int, float, float, float]:
    ax0, ay0, ax1, ay1 = active_bounds
    bw = max(1.0, ax1 - ax0)
    bh = max(1.0, ay1 - ay0)
    span = max(bw, bh)
    pad_px = 14
    scale = (grid_max - 2 * pad_px) / span
    gw = max(64, int(round(bw * scale)) + 2 * pad_px)
    gh = max(64, int(round(bh * scale)) + 2 * pad_px)
    ox = ax0 - pad_px / scale
    oy = ay1 + pad_px / scale

    def to_grid(wx: float, wy: float) -> Tuple[float, float]:
        return ((wx - ox) * scale, (oy - wy) * scale)

    img_wall = Image.new("L", (gw, gh), 0)
    draw_w = ImageDraw.Draw(img_wall)
    for w in walls:
        p0 = to_grid(w.x0, w.y0)
        p1 = to_grid(w.x1, w.y1)
        lw = max(2, int(round(max(w.thickness * scale, 2.0))))
        draw_w.line([p0, p1], fill=255, width=lw)

    img_room_barrier = img_wall.copy()
    draw_rb = ImageDraw.Draw(img_room_barrier)
    for dr in (doors or []):
        hx, hy = dr.x, dr.y
        p_s = (hx + dr.radius * math.cos(math.radians(dr.start_angle)), hy + dr.radius * math.sin(math.radians(dr.start_angle)))
        p_e = (hx + dr.radius * math.cos(math.radians(dr.end_angle)), hy + dr.radius * math.sin(math.radians(dr.end_angle)))
        draw_rb.line([to_grid(hx, hy), to_grid(p_s[0], p_s[1])], fill=255, width=2)
        draw_rb.line([to_grid(hx, hy), to_grid(p_e[0], p_e[1])], fill=255, width=2)
        if dr.door_type == "double" and dr.second_hinge is not None:
            draw_rb.line([to_grid(hx, hy), to_grid(dr.second_hinge[0], dr.second_hinge[1])], fill=255, width=2)

    if bridge_doorways:
        for b0, b1 in _find_doorway_bridge_lines(walls, max_door_gap=span * 0.085):
            draw_rb.line([to_grid(b0[0], b0[1]), to_grid(b1[0], b1[1])], fill=255, width=2)

    # Build outer-shell barrier: walls + doors + non-dimension facade window/railing lines (seals wide bay windows!)
    img_outer_shell = img_room_barrier.copy()
    if facade_seal_segs:
        draw_os = ImageDraw.Draw(img_outer_shell)
        for sx0, sy0, sx1, sy1 in facade_seal_segs:
            draw_os.line([to_grid(sx0, sy0), to_grid(sx1, sy1)], fill=255, width=2)

    close_r = max(5, min(13, int(round(grid_max * 0.024))))
    if close_r % 2 == 0:
        close_r += 1
    closed = img_outer_shell.filter(ImageFilter.MaxFilter(close_r))
    closed = closed.filter(ImageFilter.MaxFilter(5))
    closed = closed.filter(ImageFilter.MinFilter(5))
    closed = closed.filter(ImageFilter.MinFilter(max(3, close_r - 2)))

    closed_bytes = closed.tobytes()

    exterior = bytearray(gw * gh)
    q = deque([0])
    exterior[0] = 1
    while q:
        cur = q.popleft()
        x = cur % gw
        y = cur // gw
        if x > 0:
            ni = cur - 1
            if not exterior[ni] and closed_bytes[ni] == 0:
                exterior[ni] = 1
                q.append(ni)
        if x + 1 < gw:
            ni = cur + 1
            if not exterior[ni] and closed_bytes[ni] == 0:
                exterior[ni] = 1
                q.append(ni)
        if y > 0:
            ni = cur - gw
            if not exterior[ni] and closed_bytes[ni] == 0:
                exterior[ni] = 1
                q.append(ni)
        if y + 1 < gh:
            ni = cur + gw
            if not exterior[ni] and closed_bytes[ni] == 0:
                exterior[ni] = 1
                q.append(ni)

    non_ext = bytearray(1 if exterior[i] == 0 else 0 for i in range(gw * gh))
    footprint = _find_largest_component(non_ext, gw, gh)
    clean_exterior = bytearray(1 if footprint[i] == 0 else 0 for i in range(gw * gh))
    room_barrier = bytearray(1 if b > 0 else 0 for b in img_room_barrier.tobytes())

    return room_barrier, clean_exterior, footprint, gw, gh, scale, ox, oy


def _subtract_intervals(
    a: float, b: float, covered: List[Tuple[float, float]], margin: float = 0.0
) -> List[Tuple[float, float]]:
    """Return uncovered sub-intervals of `[a, b]` after subtracting `covered` spans."""
    if b <= a:
        return []
    if not covered:
        return [(a, b)]
    clipped = sorted(
        (max(a, ca - margin), min(b, cb + margin))
        for ca, cb in covered
        if cb + margin > a and ca - margin < b
    )
    if not clipped:
        return [(a, b)]
    out: List[Tuple[float, float]] = []
    cur = a
    for ca, cb in clipped:
        if ca > cur:
            out.append((cur, ca))
        if cb > cur:
            cur = cb
    if cur < b:
        out.append((cur, b))
    return out


def detect_walls_and_outer_envelope(
    plan: LoadedPlan,
    doors: Optional[List[DoorMarker]] = None,
    min_thickness_override: float = 0.0,
    max_thickness_override: float = 0.0,
    hidden_layers: Optional[List[str]] = None,
    exclusions: Optional[List[ExclusionZone]] = None,
) -> Tuple[List[WallSegment], List[Tuple[float, float]]]:
    """Detect architectural walls (interior + exterior) and the villa/apartment complex outer-wall polygon."""
    raw_segs, active_bounds, has_distinct_lw, facade_seal = _extract_raw_segments(plan, hidden_layers=hidden_layers, exclusions=exclusions)
    if not raw_segs:
        return [], []

    ax0, ay0, ax1, ay1 = active_bounds
    active_span = max(ax1 - ax0, ay1 - ay0, 1.0)

    t_min = min_thickness_override if min_thickness_override > 0 else active_span * 0.0022
    t_max = max_thickness_override if max_thickness_override > 0 else active_span * 0.032
    if t_max <= t_min:
        t_max = t_min * 4.0

    min_wall_len = max(t_min * 2.5, active_span * 0.013)

    angle_step = 3.0
    n_bins = int(round(180.0 / angle_step))
    bins: Dict[int, List[Tuple[float, float, float, float, str, float, float, float]]] = {}
    for x0, y0, x1, y1, lyr, lw in raw_segs:
        L = math.hypot(x1 - x0, y1 - y0)
        if L < min_wall_len * 0.65:
            continue
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0
        b = int(round(ang / angle_step)) % n_bins
        bins.setdefault(b, []).append((x0, y0, x1, y1, lyr, ang, L, lw))

    raw_wall_candidates: List[Tuple[float, float, float, float, float, str, float]] = []

    for _b, segs in bins.items():
        rep = max(segs, key=lambda s: s[6])
        rad = math.radians(rep[5])
        ux, uy = math.cos(rad), math.sin(rad)
        nx, ny = -uy, ux

        proj = []
        for x0, y0, x1, y1, lyr, _ang, L, lw in segs:
            u0 = x0 * ux + y0 * uy
            u1 = x1 * ux + y1 * uy
            nc = 0.5 * ((x0 * nx + y0 * ny) + (x1 * nx + y1 * ny))
            proj.append((nc, min(u0, u1), max(u0, u1), lyr, L, lw))

        proj.sort(key=lambda p: p[0])
        m = len(proj)

        stripe_counts = [0] * m
        for i in range(m):
            ni, ui0, ui1, _lyi, Li, _lwi = proj[i]
            for j in range(i + 1, m):
                nj, uj0, uj1, _lyj, Lj, _lwj = proj[j]
                gap = nj - ni
                if gap > t_max * 1.1:
                    break
                if gap >= t_min * 0.4:
                    ov = min(ui1, uj1) - max(ui0, uj0)
                    if ov >= min(Li, Lj) * 0.55 and abs(Li - Lj) <= max(Li, Lj) * 0.25:
                        stripe_counts[i] += 1
                        stripe_counts[j] += 1

        ang_mod90 = min(rep[5] % 90.0, 90.0 - (rep[5] % 90.0))
        is_diagonal_bin = ang_mod90 > 12.0

        def _is_hatch_stripe(idx: int) -> bool:
            li = proj[idx][4]
            return (stripe_counts[idx] >= 4 and li < active_span * 0.085) or (
                is_diagonal_bin and stripe_counts[idx] >= 2 and li < active_span * 0.14
            )

        # Interval-covering multi-partner pairing: prioritize tightest true wall gaps first,
        # allowing one long continuous wall line to pair with multiple disjoint opposite segments.
        pair_candidates: List[Tuple[float, int, int, float, float, float]] = []
        for i in range(m):
            if _is_hatch_stripe(i):
                continue
            ni, ui0, ui1, lyi, _Li, lwi = proj[i]
            for j in range(i + 1, m):
                nj, uj0, uj1, lyj, _Lj, lwj = proj[j]
                gap = nj - ni
                if gap > t_max:
                    break
                if gap < t_min or _is_hatch_stripe(j):
                    continue
                ov0 = max(ui0, uj0)
                ov1 = min(ui1, uj1)
                ov = ov1 - ov0
                min_ov = max(min_wall_len * 0.85, gap * 1.10)
                if ov < min_ov:
                    continue
                wall_bonus = 1.35 if (_is_explicit_wall_layer(lyi) or _is_explicit_wall_layer(lyj)) else 1.0
                lw_bonus = 1.25 if (lwi >= 0.45 and lwj >= 0.45) else 1.0
                score = (wall_bonus * lw_bonus * (ov ** 0.35)) / (gap + t_min * 0.6)
                pair_candidates.append((score, i, j, ov0, ov1, gap))

        pair_candidates.sort(key=lambda it: it[0], reverse=True)
        covered: List[List[Tuple[float, float]]] = [[] for _ in range(m)]
        paired_flags = [False] * m
        sub_margin = max(1e-4, active_span * 0.0005)

        for _score, i, j, ov0, ov1, gap in pair_candidates:
            ni, _ui0, _ui1, lyi, _Li, _lwi = proj[i]
            nj, _uj0, _uj1, lyj, _Lj, _lwj = proj[j]
            rem = _subtract_intervals(ov0, ov1, covered[i], margin=sub_margin)
            if not rem:
                continue
            rem2: List[Tuple[float, float]] = []
            for sa, sb in rem:
                rem2.extend(_subtract_intervals(sa, sb, covered[j], margin=sub_margin))
            min_ov = max(min_wall_len * 0.85, gap * 1.10)
            mid_n = 0.5 * (ni + nj)
            conf = 0.94 if (_is_explicit_wall_layer(lyi) or _is_explicit_wall_layer(lyj) or has_distinct_lw) else 0.84
            for sa, sb in rem2:
                if sb - sa < min_ov:
                    continue
                wx0 = sa * ux + mid_n * nx
                wy0 = sa * uy + mid_n * ny
                wx1 = sb * ux + mid_n * nx
                wy1 = sb * uy + mid_n * ny
                raw_wall_candidates.append((wx0, wy0, wx1, wy1, gap, lyi, conf))
                covered[i].append((sa, sb))
                covered[j].append((sa, sb))
                paired_flags[i] = True
                paired_flags[j] = True

        # Keep unpaired long segments on explicit wall layers OR heavy structural lineweights (>= 0.65 pt)
        for i in range(m):
            if paired_flags[i]:
                continue
            ni, ui0, ui1, lyi, Li, lwi = proj[i]
            if stripe_counts[i] >= 4:
                continue
            if (_is_explicit_wall_layer(lyi) and Li >= active_span * 0.022) or (has_distinct_lw and lwi >= 0.65 and Li >= active_span * 0.032):
                wx0 = ui0 * ux + ni * nx
                wy0 = ui0 * uy + ni * ny
                wx1 = ui1 * ux + ni * nx
                wy1 = ui1 * uy + ni * ny
                raw_wall_candidates.append((wx0, wy0, wx1, wy1, t_min * 1.6, lyi, 0.82))

    if not raw_wall_candidates:
        return [], []

    merged = _merge_collinear_walls(
        raw_wall_candidates,
        angle_tol_deg=3.0,
        perp_tol=max(t_min * 1.15, active_span * 0.004),
        gap_tol=max(t_max * 0.85, active_span * 0.006),
    )

    walls: List[WallSegment] = [
        WallSegment(
            wall_id=new_id("wl"),
            x0=wx0,
            y0=wy0,
            x1=wx1,
            y1=wy1,
            thickness=th,
            is_outer=False,
            layer=lyr,
            confidence=round(conf, 2),
        )
        for wx0, wy0, wx1, wy1, th, lyr, conf in merged
        if math.hypot(wx1 - wx0, wy1 - wy0) >= min_wall_len * 0.9
    ]

    if not walls:
        return [], []

    w_xs = [p for w in walls for p in (w.x0, w.x1)]
    w_ys = [p for w in walls for p in (w.y0, w.y1)]
    wall_bounds = (min(w_xs), min(w_ys), max(w_xs), max(w_ys))

    # Expand wall_bounds slightly to include facade window lines so bay windows/terraces stay inside grid
    all_bx = w_xs + [p for s in facade_seal for p in (s[0], s[2])]
    all_by = w_ys + [p for s in facade_seal for p in (s[1], s[3])]
    env_bounds = (min(all_bx), min(all_by), max(all_bx), max(all_by))
    _rb, exterior, footprint, gw, gh, scale, ox, oy = _build_grid_envelope(
        walls, doors, env_bounds, grid_max=400, bridge_doorways=True, facade_seal_segs=facade_seal
    )

    def _is_exterior_world(wx: float, wy: float) -> bool:
        gx = int(round((wx - ox) * scale))
        gy = int(round((oy - wy) * scale))
        if gx < 0 or gx >= gw or gy < 0 or gy >= gh:
            return True
        return exterior[gy * gw + gx] == 1

    kept_walls: List[WallSegment] = []
    for w in walls:
        dx, dy = w.x1 - w.x0, w.y1 - w.y0
        L = math.hypot(dx, dy)
        if L < 1e-4:
            continue
        nx, ny = -dy / L, dx / L
        probe_d = max(w.thickness * 0.9 + (4.5 / scale), 6.0 / scale)

        ext_votes = 0
        int_both_votes = 0
        ext_both_votes = 0
        for t in (0.25, 0.50, 0.75):
            px = w.x0 + dx * t
            py = w.y0 + dy * t
            e1 = _is_exterior_world(px + nx * probe_d, py + ny * probe_d)
            e2 = _is_exterior_world(px - nx * probe_d, py - ny * probe_d)
            if e1 != e2:
                ext_votes += 1
            elif not e1 and not e2:
                int_both_votes += 1
            else:
                ext_both_votes += 1

        if ext_votes >= 2:
            w.is_outer = True
            kept_walls.append(w)
        elif int_both_votes >= 1 or ext_votes >= 1:
            w.is_outer = ext_votes >= 1 and ext_both_votes >= 1
            kept_walls.append(w)
        else:
            if _is_explicit_wall_layer(w.layer) and L >= active_span * 0.05:
                w.is_outer = True
                kept_walls.append(w)

    contour_grid = _trace_binary_contour(footprint, gw, gh)
    outer_poly: List[Tuple[float, float]] = []
    if len(contour_grid) >= 4:
        world_pts = [(ox + gx / scale, oy - gy / scale) for gx, gy in contour_grid]
        eps = max(2.2 / scale, active_span * 0.0045)
        outer_poly = _simplify_closed_polygon(world_pts, eps)

    return kept_walls, outer_poly


def snap_rooms_to_walls(
    rooms: List[RoomZone],
    walls: List[WallSegment],
    doors: Optional[List[DoorMarker]] = None,
    outer_poly: Optional[List[Tuple[float, float]]] = None,
) -> int:
    """Expand auto-detected RoomZone boxes to match their true enclosing architectural walls.

    Never modifies manually highlighted rooms (`room.source == 'manual'`).
    """
    if not rooms or not walls:
        return 0

    w_xs = [p for w in walls for p in (w.x0, w.x1)]
    w_ys = [p for w in walls for p in (w.y0, w.y1)]
    wall_bounds = (min(w_xs), min(w_ys), max(w_xs), max(w_ys))
    w_span = max(wall_bounds[2] - wall_bounds[0], wall_bounds[3] - wall_bounds[1], 1.0)

    room_barrier, _ext, footprint, gw, gh, scale, ox, oy = _build_grid_envelope(
        walls, doors, wall_bounds, grid_max=340, bridge_doorways=True
    )
    footprint_area = max(1, sum(footprint))

    room_grid_pts: Dict[str, Tuple[int, int]] = {}
    for r in rooms:
        gx = int(round((r.x - ox) * scale))
        gy = int(round((oy - r.y) * scale))
        if 0 <= gx < gw and 0 <= gy < gh:
            room_grid_pts[r.room_id] = (gx, gy)

    def _ray_box_fallback(rm: RoomZone) -> Optional[Tuple[float, float, float, float]]:
        max_reach = w_span * 0.28
        left_x = rm.x - max_reach
        right_x = rm.x + max_reach
        bot_y = rm.y - max_reach
        top_y = rm.y + max_reach
        hit_any = False

        for w in walls:
            if min(w.x0, w.x1) - 1.0 <= rm.x <= max(w.x0, w.x1) + 1.0 and abs(w.x1 - w.x0) > 1e-4:
                t = (rm.x - w.x0) / (w.x1 - w.x0)
                if -0.05 <= t <= 1.05:
                    iy = w.y0 + t * (w.y1 - w.y0)
                    if iy > rm.y and iy < top_y:
                        top_y = iy
                        hit_any = True
                    elif iy < rm.y and iy > bot_y:
                        bot_y = iy
                        hit_any = True
            if min(w.y0, w.y1) - 1.0 <= rm.y <= max(w.y0, w.y1) + 1.0 and abs(w.y1 - w.y0) > 1e-4:
                t = (rm.y - w.y0) / (w.y1 - w.y0)
                if -0.05 <= t <= 1.05:
                    ix = w.x0 + t * (w.x1 - w.x0)
                    if ix > rm.x and ix < right_x:
                        right_x = ix
                        hit_any = True
                    elif ix < rm.x and ix > left_x:
                        left_x = ix
                        hit_any = True

        if not hit_any:
            return None
        cap = w_span * 0.22
        left_x = max(wall_bounds[0], left_x, rm.x - cap)
        right_x = min(wall_bounds[2], right_x, rm.x + cap)
        bot_y = max(wall_bounds[1], bot_y, rm.y - cap)
        top_y = min(wall_bounds[3], top_y, rm.y + cap)
        if (right_x - left_x) < w_span * 0.025 or (top_y - bot_y) < w_span * 0.025:
            return None
        return (left_x, bot_y, right_x, top_y)

    snapped = 0
    max_room_cells = int(footprint_area * 0.24)
    min_room_cells = max(25, int(footprint_area * 0.004))

    for rm in rooms:
        if rm.source == "manual":
            continue
        if rm.room_id not in room_grid_pts:
            continue
        gx0, gy0 = room_grid_pts[rm.room_id]
        if not (1 <= gx0 < gw - 1 and 1 <= gy0 < gh - 1):
            continue

        seed = None
        if room_barrier[gy0 * gw + gx0] == 0 and footprint[gy0 * gw + gx0] == 1:
            seed = (gx0, gy0)
        else:
            for r in range(1, 6):
                for dx in range(-r, r + 1):
                    for dy in range(-r, r + 1):
                        nx, ny = gx0 + dx, gy0 + dy
                        if 1 <= nx < gw - 1 and 1 <= ny < gh - 1:
                            if room_barrier[ny * gw + nx] == 0 and footprint[ny * gw + nx] == 1:
                                seed = (nx, ny)
                                break
                    if seed:
                        break
                if seed:
                    break

        flooded_ok = False
        if seed is not None:
            sx, sy = seed
            rm_mask = bytearray(gw * gh)
            s_idx = sy * gw + sx
            rm_mask[s_idx] = 1
            q = deque([s_idx])
            count = 0
            overflow = False
            while q:
                cur = q.popleft()
                count += 1
                if count > max_room_cells:
                    overflow = True
                    break
                for ni in (cur - 1, cur + 1, cur - gw, cur + gw):
                    if 0 <= ni < gw * gh and not rm_mask[ni] and room_barrier[ni] == 0 and footprint[ni] == 1:
                        rm_mask[ni] = 1
                        q.append(ni)

            swallowed_other = False
            if not overflow:
                for other_id, (ogx, ogy) in room_grid_pts.items():
                    if other_id != rm.room_id and rm_mask[ogy * gw + ogx] == 1:
                        swallowed_other = True
                        break

            if not overflow and not swallowed_other and count >= min_room_cells:
                contour = _trace_binary_contour(rm_mask, gw, gh)
                if len(contour) >= 4:
                    w_pts = [(ox + gx / scale, oy - gy / scale) for gx, gy in contour]
                    poly = _simplify_closed_polygon(w_pts, max(2.0 / scale, w_span * 0.005))
                    if len(poly) >= 3:
                        xs = [p[0] for p in poly]
                        ys = [p[1] for p in poly]
                        rm.polygon = poly
                        rm.bbox = (min(xs), min(ys), max(xs), max(ys))
                        snapped += 1
                        flooded_ok = True

        if not flooded_ok:
            rb = _ray_box_fallback(rm)
            if rb is not None:
                x0, y0, x1, y1 = rb
                rm.bbox = rb
                rm.polygon = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                snapped += 1

    return snapped


def find_nearest_outer_wall_point(
    x: float,
    y: float,
    walls: List[WallSegment],
    max_dist: float,
) -> Optional[Tuple[float, float]]:
    """Project (x, y) onto the closest detected OUTER wall segment (for Curtain/Shutter/AC placement)."""
    outer = [w for w in walls if w.is_outer]
    if not outer:
        return None
    best_pt = None
    best_d = max_dist
    for w in outer:
        dx, dy = w.x1 - w.x0, w.y1 - w.y0
        l2 = dx * dx + dy * dy
        if l2 < 1e-6:
            continue
        t = max(0.1, min(0.9, ((x - w.x0) * dx + (y - w.y0) * dy) / l2))
        px, py = w.x0 + t * dx, w.y0 + t * dy
        d = math.hypot(x - px, y - py)
        if d < best_d:
            best_d = d
            best_pt = (px, py)
    return best_pt


def detect_drawing_scale(
    plan: LoadedPlan,
    doors: Optional[List[DoorMarker]] = None,
    walls: Optional[List[WallSegment]] = None,
) -> Tuple[float, str]:
    """Automatically estimate `units_per_meter` (world CAD/PDF units per 1.0 real meter).

    Priority chain:
      1) Dimension-line text consensus (matches dimension lines to decimal meter text -> highest precision!)
      2) DXF $INSUNITS header (4=mm -> 1000, 5=cm -> 100, 6=m -> 1, 1=in -> 39.37, 2=ft -> 3.281)
      3) Detected Door Radii (median door leaf radius / 0.85 m)
      4) Detected Outer Wall Thicknesses (median outer wall thickness / 0.22 m)
      5) Fallback relative to active floor span (active_span / 18.0)

    Returns (units_per_meter, human_readable_source_tag).
    """
    import re
    xmin, ymin, xmax, ymax = plan.bounds
    span = max(xmax - xmin, ymax - ymin, 1.0)

    # 1. Dimension-line consensus (reads the drawing's actual printed dimensions!)
    dim_texts: List[Tuple[float, float, float, float, float]] = []
    for seg in plan.segments:
        if seg.kind == "text" and seg.points and seg.text:
            t = seg.text.strip()
            if re.match(r"^\d+\.\d{1,2}\s*m?$", t, re.I):
                num_s = re.sub(r"[^\d.]", "", t)
                try:
                    val = float(num_s)
                except ValueError:
                    continue
                if not (0.20 <= val <= 35.0):
                    continue
                rev_s = num_s[::-1]
                try:
                    rev_val = float(rev_s) if re.match(r"^\d+\.\d{1,2}$", rev_s) else val
                except ValueError:
                    rev_val = val
                tx, ty = seg.points[0]
                dim_texts.append((tx, ty, max(3.5, seg.text_height), val, rev_val))

    if len(dim_texts) >= 4:
        ratios: List[float] = []
        for seg in plan.segments:
            if seg.kind != "line" or len(seg.points) != 2:
                continue
            (x0, y0), (x1, y1) = seg.points
            L = math.hypot(x1 - x0, y1 - y0)
            if L < span * 0.008 or L > span * 0.60:
                continue
            ux, uy = (x1 - x0) / L, (y1 - y0) / L
            is_h = abs(uy) < 0.12
            is_v = abs(ux) < 0.12
            if not (is_h or is_v):
                continue
            nx, ny = -uy, ux
            for tx, ty, th, val, rval in dim_texts:
                vx, vy = tx - x0, ty - y0
                along = vx * ux + vy * uy
                if -4.0 <= along <= L + 4.0 and abs(vx * nx + vy * ny) <= max(th * 1.45, span * 0.0085):
                    v_use = val if is_h else (rval if 0.25 <= rval <= 25.0 else val)
                    if 0.25 <= v_use <= 25.0:
                        r = L / v_use
                        if 0.05 <= r <= 5000.0:
                            ratios.append(r)
                    break

        if len(ratios) >= 5:
            # Find tightest consensus cluster (within +-12% of a candidate value)
            ratios.sort()
            best_cluster: List[float] = []
            for r0 in ratios:
                cl = [r for r in ratios if abs(r - r0) <= r0 * 0.12]
                if len(cl) > len(best_cluster):
                    best_cluster = cl
            if len(best_cluster) >= 4:
                med = best_cluster[len(best_cluster) // 2]
                return (round(med, 3), f"auto:dims ({len(best_cluster)} matches)")

    # 2. DXF $INSUNITS header (reliable when DXF was drawn at 1:1 modelspace)
    insunits_map = {1: (39.3701, "dxf:inches"), 2: (3.28084, "dxf:feet"), 4: (1000.0, "dxf:mm"), 5: (100.0, "dxf:cm"), 6: (1.0, "dxf:meters")}
    if plan.source_type in ("dwg", "dxf") and plan.insunits in insunits_map:
        upm, tag = insunits_map[plan.insunits]
        # Sanity check: building span should fall in plausible 4m..120m range
        est_m = span / upm
        if 4.0 <= est_m <= 160.0:
            return (upm, tag)

    # 3. Detected Door Radii (typical residential interior door = 0.85 m)
    valid_doors = [d.radius for d in (doors or []) if d.radius > 0]
    if len(valid_doors) >= 2:
        valid_doors.sort()
        med_r = valid_doors[len(valid_doors) // 2]
        upm = med_r / 0.85
        if 0.05 <= upm <= 5000.0:
            return (round(upm, 3), f"auto:doors ({len(valid_doors)})")

    # 4. Detected Outer Wall Thickness (typical masonry exterior wall = 0.22 m)
    outer_ts = sorted(w.thickness for w in (walls or []) if w.is_outer and w.thickness > 0)
    if len(outer_ts) >= 3:
        med_t = outer_ts[len(outer_ts) // 2]
        upm = med_t / 0.22
        if 0.05 <= upm <= 5000.0:
            return (round(upm, 3), f"auto:walls ({len(outer_ts)})")

    # 5. Fallback heuristic (~18 m average residential floor span)
    return (round(span / 18.0, 3), "auto:span")
