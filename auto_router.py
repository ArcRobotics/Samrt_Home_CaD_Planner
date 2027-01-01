"""Automatic Cable Routing Engine (Feature #3), Dynamic Loop Uncrossing & Re-Ordering,
Strict Complex Outer-Wall & Exclusion-Zone Orthogonal Routing, Live Drag-Follow, & Auto Callouts — v1.8.
"""
from __future__ import annotations
import heapq
import math
from typing import Dict, List, Optional, Tuple

from models import CableRun, CalloutNote, ExclusionZone, FloorSheet, PlacedDevice, new_id
from symbols import (
    CAT6_STAR_KEYS,
    CENTRAL_SPEAKER_KEYS,
    KEYPAD_KEYS,
    KNX_LOOP_KEYS,
    SCREEN_KEYS,
    STANDALONE_SPEAKER_KEYS,
)


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _manhattan_dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _point_in_poly(px: float, py: float, poly: Optional[List[Tuple[float, float]]]) -> bool:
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


def _point_in_poly_with_margin(
    px: float,
    py: float,
    poly: Optional[List[Tuple[float, float]]],
    margin: float,
) -> bool:
    if not poly or len(poly) < 3:
        return True
    if not _point_in_poly(px, py, poly):
        return False
    if margin <= 0.0:
        return True
    return (
        _point_in_poly(px + margin, py, poly)
        and _point_in_poly(px - margin, py, poly)
        and _point_in_poly(px, py + margin, poly)
        and _point_in_poly(px, py - margin, poly)
    )


def _segment_outer_wall_violation(
    a: Tuple[float, float],
    b: Tuple[float, float],
    outer_poly: Optional[List[Tuple[float, float]]],
    margin: float = 0.0,
) -> int:
    """Check whether segment a->b leaves `outer_poly`.
    Returns:
      2 = strictly outside `outer_poly` (hard violation — never route outside the complex!)
      1 = inside `outer_poly` but hugs exterior boundary closer than `margin` (soft buffer violation)
      0 = cleanly inside `outer_poly` with full clearance
    """
    if not outer_poly or len(outer_poly) < 3:
        return 0
    ax, ay = a
    bx, by = b
    L = math.hypot(bx - ax, by - ay)
    steps = max(4, min(14, int(L / max(margin * 2.0, 10.0)) + 2))
    soft_hit = False
    for k in range(steps + 1):
        t = k / float(steps)
        px = ax + (bx - ax) * t
        py = ay + (by - ay) * t
        if not _point_in_poly(px, py, outer_poly):
            return 2
        if margin > 0.0 and not soft_hit:
            if not _point_in_poly_with_margin(px, py, outer_poly, margin):
                soft_hit = True
    return 1 if soft_hit else 0


def _segments_strictly_cross(
    a1: Tuple[float, float],
    a2: Tuple[float, float],
    b1: Tuple[float, float],
    b2: Tuple[float, float],
    eps: float = 1e-4,
) -> bool:
    """Return True if two segments properly cross in their interiors (shared endpoints do NOT count)."""
    # Ignore shared endpoints
    if (
        _dist(a1, b1) <= 1e-2
        or _dist(a1, b2) <= 1e-2
        or _dist(a2, b1) <= 1e-2
        or _dist(a2, b2) <= 1e-2
    ):
        return False
    # Fast AABB reject
    if max(a1[0], a2[0]) < min(b1[0], b2[0]) - eps or max(b1[0], b2[0]) < min(a1[0], a2[0]) - eps:
        return False
    if max(a1[1], a2[1]) < min(b1[1], b2[1]) - eps or max(b1[1], b2[1]) < min(a1[1], a2[1]) - eps:
        return False

    def _orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)
    return (o1 * o2 < -eps) and (o3 * o4 < -eps)


def _count_path_crossings(
    cand_pts: List[Tuple[float, float]],
    existing_pts: List[Tuple[float, float]],
) -> int:
    """Count strict segment crossings between `cand_pts` and already-routed segments in `existing_pts`."""
    if len(cand_pts) < 2 or len(existing_pts) < 2:
        return 0
    count = 0
    for i in range(len(cand_pts) - 1):
        ca, cb = cand_pts[i], cand_pts[i + 1]
        for j in range(len(existing_pts) - 1):
            ea, eb = existing_pts[j], existing_pts[j + 1]
            if _segments_strictly_cross(ca, cb, ea, eb):
                count += 1
    return count


def _ortho_seg_hits_rect(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    rect: Tuple[float, float, float, float],
    eps: float = 1e-4,
) -> bool:
    """Return True if segment p0->p1 enters the strict interior of rect=(x0,y0,x1,y1)."""
    rx0, ry0, rx1, ry1 = rect
    x0, y0 = p0
    x1, y1 = p1
    if max(x0, x1) <= rx0 + eps or min(x0, x1) >= rx1 - eps:
        return False
    if max(y0, y1) <= ry0 + eps or min(y0, y1) >= ry1 - eps:
        return False

    if abs(y0 - y1) <= 1e-6:
        return (ry0 + eps) < y0 < (ry1 - eps) and max(x0, x1) > (rx0 + eps) and min(x0, x1) < (rx1 - eps)
    if abs(x0 - x1) <= 1e-6:
        return (rx0 + eps) < x0 < (rx1 - eps) and max(y0, y1) > (ry0 + eps) and min(y0, y1) < (ry1 - eps)

    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x0 - (rx0 + eps)),
        (dx, (rx1 - eps) - x0),
        (-dy, y0 - (ry0 + eps)),
        (dy, (ry1 - eps) - y0),
    ):
        if abs(p) < 1e-12:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 < t1 - 1e-6


def _polyline_hits_any_rect(
    pts: List[Tuple[float, float]],
    rects: List[Tuple[float, float, float, float]],
) -> bool:
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        for r in rects:
            if _ortho_seg_hits_rect(a, b, r):
                return True
    return False


def _polyline_outside_outer_wall(
    pts: List[Tuple[float, float]],
    outer_poly: Optional[List[Tuple[float, float]]],
    margin: float = 0.0,
) -> int:
    """Return worst outer-wall violation across all segments of `pts` (0=clean, 1=near-edge, 2=outside)."""
    if not outer_poly or len(outer_poly) < 3:
        return 0
    worst = 0
    for i in range(len(pts) - 1):
        v = _segment_outer_wall_violation(pts[i], pts[i + 1], outer_poly, margin=margin)
        if v > worst:
            worst = v
            if worst == 2:
                return 2
    return worst


def _collapse_collinear(
    pts: List[Tuple[float, float]],
    pinned: Optional[List[Tuple[float, float]]] = None,
) -> List[Tuple[float, float]]:
    """Remove ONLY strictly forward-collinear intermediate waypoints (a -> b -> c moving in the SAME direction).

    NEVER deletes 180-degree hairpin reversals (spurs to a device) or pinned device coordinates.
    """
    if len(pts) <= 2:
        return list(pts)
    dedup: List[Tuple[float, float]] = [pts[0]]
    for pt in pts[1:]:
        if _dist(dedup[-1], pt) > 1e-3:
            dedup.append(pt)
    if len(dedup) <= 2:
        return dedup

    pinned_list = pinned or []

    def _is_pinned(pt: Tuple[float, float]) -> bool:
        return any(_dist(pt, p) <= 1e-2 for p in pinned_list)

    out: List[Tuple[float, float]] = [dedup[0]]
    for i in range(1, len(dedup) - 1):
        ax, ay = out[-1]
        bx, by = dedup[i]
        cx, cy = dedup[i + 1]
        v_same = abs(ax - bx) <= 1e-4 and abs(bx - cx) <= 1e-4 and ((by - ay) * (cy - by) > 0.0)
        h_same = abs(ay - by) <= 1e-4 and abs(by - cy) <= 1e-4 and ((bx - ax) * (cx - bx) > 0.0)
        if (v_same or h_same) and not _is_pinned((bx, by)):
            continue
        out.append((bx, by))
    out.append(dedup[-1])
    return out


def _route_pair_orthogonal(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    exclusions: Optional[List[ExclusionZone]],
    sym_size: float,
    prefer_horizontal_first: bool = True,
    outer_poly: Optional[List[Tuple[float, float]]] = None,
    clearance_pad: float = 0.0,
    existing_pts: Optional[List[Tuple[float, float]]] = None,
) -> List[Tuple[float, float]]:
    """Compute a crisp 90-degree orthogonal route from p0 to p1 that:
      1) Strictly avoids every ExclusionZone,
      2) Strictly stays INSIDE `outer_poly` (complex villa/apartment boundary) when an interior route exists,
      3) Minimizes orthogonal crossings against already-routed segments (`existing_pts`).
    """
    x0, y0 = p0
    x1, y1 = p1
    if _dist(p0, p1) <= 1e-3:
        return [p0]

    raw_rects = [ez.normalized() for ez in (exclusions or [])]
    has_outer = bool(outer_poly and len(outer_poly) >= 3)
    pad = max(clearance_pad, sym_size * 0.40, 2.5)
    outer_margin = max(clearance_pad * 0.75, sym_size * 0.25, 1.5)
    pad_rects = [(r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad) for r in raw_rects]
    prev_pts = existing_pts or []

    # Fast path: check straight line or the two 1-elbow L-paths
    if abs(x1 - x0) <= 1e-3 or abs(y1 - y0) <= 1e-3:
        direct = [p0, p1]
        if (not _polyline_hits_any_rect(direct, pad_rects)) and (_polyline_outside_outer_wall(direct, outer_poly, margin=0.0) == 0):
            return direct
    else:
        cand_h = [p0, (x1, y0), p1]
        cand_v = [p0, (x0, y1), p1]
        order_cands = [cand_h, cand_v] if prefer_horizontal_first else [cand_v, cand_h]

        scored_valid = []
        for idx_c, c_pts in enumerate(order_cands):
            if _polyline_hits_any_rect(c_pts, pad_rects):
                continue
            ov = _polyline_outside_outer_wall(c_pts, outer_poly, margin=outer_margin)
            if ov == 2:
                # Hard reject fast-path L-elbow that leaves complex outer boundary!
                continue
            crossings = _count_path_crossings(c_pts, prev_pts)
            # Rank by: (fewest crossings, no outer-wall near-edge hug, preferred orientation)
            scored_valid.append((crossings, ov, idx_c, c_pts))

        if scored_valid:
            scored_valid.sort(key=lambda t: (t[0], t[1], t[2]))
            return scored_valid[0][3]

    # Exact compressed Hanan grid orthogonal pathfinder around all exclusion boxes & concave outer-wall vertices
    xs_set = {x0, x1}
    ys_set = {y0, y1}
    tiny_pad = max(0.5, pad * 0.18)
    for rx0, ry0, rx1, ry1 in raw_rects:
        xs_set.update([rx0 - pad, rx1 + pad, rx0 - tiny_pad, rx1 + tiny_pad])
        ys_set.update([ry0 - pad, ry1 + pad, ry0 - tiny_pad, ry1 + tiny_pad])

    # Include interior grid lines near concave corners of `outer_poly` (within local bbox) so routes can turn around L/U-shaped wings inside the building
    if has_outer and outer_poly:
        b_pad = max(_dist(p0, p1) * 0.65, sym_size * 6.0)
        lo_x, hi_x = min(x0, x1) - b_pad, max(x0, x1) + b_pad
        lo_y, hi_y = min(y0, y1) - b_pad, max(y0, y1) + b_pad
        oxs_poly: List[float] = []
        oys_poly: List[float] = []
        for vx, vy in outer_poly:
            if lo_x <= vx <= hi_x and lo_y <= vy <= hi_y:
                # Inset candidates on both sides so we get an interior track parallel to concave walls
                oxs_poly.extend([vx - pad, vx + pad])
                oys_poly.extend([vy - pad, vy + pad])
        # Cap extra outer-poly grid lines so Hanan grid stays tiny & < 1 ms
        if len(oxs_poly) <= 24:
            xs_set.update(oxs_poly)
        if len(oys_poly) <= 24:
            ys_set.update(oys_poly)

    def _compress_coords(vals, keep):
        s = sorted(vals)
        out: List[float] = []
        for v in s:
            if not out or abs(v - out[-1]) > max(0.5, sym_size * 0.06):
                out.append(v)
        for kv in keep:
            if not any(abs(kv - v) <= 1e-3 for v in out):
                out.append(kv)
        out.sort()
        return out

    xs = _compress_coords(xs_set, (x0, x1))
    ys = _compress_coords(ys_set, (y0, y1))

    sx = min(range(len(xs)), key=lambda i: abs(xs[i] - x0))
    sy = min(range(len(ys)), key=lambda i: abs(ys[i] - y0))
    gx = min(range(len(xs)), key=lambda i: abs(xs[i] - x1))
    gy = min(range(len(ys)), key=lambda i: abs(ys[i] - y1))

    nx_len = len(xs)
    ny_len = len(ys)
    turn_penalty = max(0.5, sym_size * 0.10)

    # Check if start or goal itself sits outside outer_poly (if so, allow entering from it without false hard-wall deadlock)
    start_in_outer = (not has_outer) or _point_in_poly(x0, y0, outer_poly)
    goal_in_outer = (not has_outer) or _point_in_poly(x1, y1, outer_poly)

    def _edge_cost(ax: float, ay: float, bx: float, by: float) -> float:
        seg_len = abs(bx - ax) + abs(by - ay)
        if seg_len <= 1e-6:
            return 0.0
        a, b = (ax, ay), (bx, by)
        # Tier 1: Hard block against raw ExclusionZone interior
        for r in raw_rects:
            if _ortho_seg_hits_rect(a, b, r, eps=1e-4):
                return 1e8 + seg_len * 1e4

        # Tier 2: Strict near-hard block against leaving complex outer-wall boundary (`outer_poly`)!
        # Prevents routing outside the building rim (e.g. left of an excluded shaft touching the facade)
        if has_outer and start_in_outer and goal_in_outer:
            ov = _segment_outer_wall_violation(a, b, outer_poly, margin=outer_margin)
            if ov == 2:
                return 1e6 + seg_len * 500.0
            if ov == 1:
                # Hugging the outer wall too tightly (Aux wire might touch outside) -> strong soft penalty
                cost = seg_len * 14.0
            else:
                cost = seg_len
        else:
            cost = seg_len

        # Tier 3: Soft clearance penalty inside padded exclusion buffer (keeps parallel Aux Loop clean too)
        for pr in pad_rects:
            if _ortho_seg_hits_rect(a, b, pr, eps=1e-4):
                cost += seg_len * 18.0
                break
        return cost

    start_state = (sx, sy, 0)
    dist_map: Dict[Tuple[int, int, int], float] = {start_state: 0.0}
    parent: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
    pq: List[Tuple[float, int, int, int]] = [(0.0, sx, sy, 0)]
    goal_state: Optional[Tuple[int, int, int]] = None

    while pq:
        d, ix, iy, prev_dir = heapq.heappop(pq)
        st = (ix, iy, prev_dir)
        if d > dist_map.get(st, 1e18):
            continue
        if ix == gx and iy == gy:
            goal_state = st
            break

        cx, cy = xs[ix], ys[iy]
        for dx_i, dy_i, ndir in ((-1, 0, 1), (1, 0, 1), (0, -1, 2), (0, 1, 2)):
            nix, niy = ix + dx_i, iy + dy_i
            if not (0 <= nix < nx_len and 0 <= niy < ny_len):
                continue
            ec = _edge_cost(cx, cy, xs[nix], ys[niy])
            tp = turn_penalty if (prev_dir != 0 and prev_dir != ndir) else 0.0
            nd = d + ec + tp
            nst = (nix, niy, ndir)
            if nd < dist_map.get(nst, 1e18):
                dist_map[nst] = nd
                parent[nst] = st
                heapq.heappush(pq, (nd, nix, niy, ndir))

    if goal_state is None:
        mid = (x1, y0) if prefer_horizontal_first else (x0, y1)
        return [p0, mid, p1]

    path: List[Tuple[float, float]] = []
    cur: Optional[Tuple[int, int, int]] = goal_state
    while cur is not None:
        path.append((xs[cur[0]], ys[cur[1]]))
        cur = parent.get(cur)
    path.reverse()
    path[0] = p0
    path[-1] = p1
    return _collapse_collinear(path, pinned=[p0, p1])


def _pair_tour_cost(
    a: Tuple[float, float],
    b: Tuple[float, float],
    raw_rects: List[Tuple[float, float, float, float]],
) -> float:
    """Blended Euclidean + Manhattan tour edge metric with exclusion-crossing penalty for 2-opt/Or-opt uncrossing."""
    # Euclidean strictly guarantees 2-opt removes all straight-line crossings; Manhattan encourages orthogonal locality
    base = 0.65 * _dist(a, b) + 0.35 * _manhattan_dist(a, b)
    if raw_rects:
        for r in raw_rects:
            if _ortho_seg_hits_rect(a, b, r, eps=1e-4):
                # Add approximate detour penalty around the exclusion rect
                base += min(r[2] - r[0], r[3] - r[1]) * 1.4
                break
    return base


def _refine_closed_tour_local(
    tour_pts: List[Tuple[float, float]],
    raw_rects: Optional[List[Tuple[float, float, float, float]]] = None,
) -> List[int]:
    """Improve an EXISTING closed tour [0, 1, 2, ..., m-1, 0] via 2-opt uncrossing + Or-opt-1 node relocation.

    Starting from the current order guarantees zero jitter during drag while immediately reordering
    devices (e.g. AC before Shutter vs. Shutter before AC) whenever it eliminates a crossing or shortens wire!
    Returns the new permutation of interior indices `1..m-1` (index 0 = HA Panel stays fixed at start & end).
    """
    m = len(tour_pts)  # includes panel at index 0; closed loop is [0, *order, 0]
    if m <= 2:
        return list(range(1, m))
    rects = raw_rects or []
    tour = list(range(m)) + [0]  # length m + 1

    def _edge(u: int, v: int) -> float:
        return _pair_tour_cost(tour_pts[u], tour_pts[v], rects)

    n = len(tour)
    improved = True
    passes = 0
    while improved and passes < 35:
        improved = False
        passes += 1

        # Pass A: 2-opt uncrossing & shortening
        for i in range(1, n - 2):
            for j in range(i + 1, n - 1):
                a, b = tour[i - 1], tour[i]
                c, d = tour[j], tour[j + 1]
                d_old = _edge(a, b) + _edge(c, d)
                d_new = _edge(a, c) + _edge(b, d)
                cross = _segments_strictly_cross(tour_pts[a], tour_pts[b], tour_pts[c], tour_pts[d])
                # Uncross immediately, or reverse if strictly shorter by meaningful margin
                if (cross and d_new <= d_old * 1.05) or (d_new + 1e-4 < d_old):
                    tour[i : j + 1] = reversed(tour[i : j + 1])
                    improved = True

        # Pass B: Or-opt-1 (relocate any single device before/after another if strictly shorter!)
        # Perfect for moving AC before/after SH when dragging one past the other!
        for i in range(1, n - 1):
            node = tour[i]
            prev_n = tour[i - 1]
            next_n = tour[i + 1]
            remove_gain = (_edge(prev_n, node) + _edge(node, next_n)) - _edge(prev_n, next_n)

            best_pos = -1
            best_net = 1e-4  # require strict improvement so order never oscillates
            for j in range(1, n):
                if j == i or j == i + 1:
                    continue
                u = tour[j - 1]
                v = tour[j]
                insert_cost = (_edge(u, node) + _edge(node, v)) - _edge(u, v)
                net = remove_gain - insert_cost
                if net > best_net:
                    best_net = net
                    best_pos = j

            if best_pos != -1:
                tour.pop(i)
                if best_pos > i:
                    best_pos -= 1
                tour.insert(best_pos, node)
                improved = True
                break

    return tour[1:-1]


def _optimize_closed_tour_indices(
    panel_pt: Tuple[float, float],
    pts: List[Tuple[float, float]],
    exclusions: Optional[List[ExclusionZone]] = None,
) -> List[int]:
    """Build initial closed loop starting/ending at panel_pt via Nearest-Neighbor + 2-opt + Or-opt-1."""
    if not pts:
        return []
    raw_rects = [ez.normalized() for ez in (exclusions or [])]
    remaining = list(range(len(pts)))
    order: List[int] = []
    cur = panel_pt
    while remaining:
        nxt = min(remaining, key=lambda idx: _pair_tour_cost(cur, pts[idx], raw_rects))
        order.append(nxt)
        remaining.remove(nxt)
        cur = pts[nxt]

    # Run 2-opt + Or-opt-1 refinement on [panel_pt, pts[order[0]], ...]
    ordered_pts = [panel_pt] + [pts[i] for i in order]
    refined_rel = _refine_closed_tour_local(ordered_pts, raw_rects=raw_rects)
    return [order[idx - 1] for idx in refined_rel]


def reoptimize_cable_device_order(
    cab: CableRun,
    devices_by_id: Dict[str, PlacedDevice],
    exclusions: Optional[List[ExclusionZone]] = None,
) -> bool:
    """Dynamically reorder a closed loop cable's `device_ids` (2-opt + Or-opt-1) to uncross and shorten routes.

    Returns True if `cab.device_ids` changed.
    """
    if not cab.device_ids or len(cab.device_ids) < 4:
        return False
    if cab.cable_type not in ("knx", "knx_aux"):
        return False
    if cab.device_ids[0] != cab.device_ids[-1]:
        return False  # Only reorder closed loops anchored at panel

    panel_id = cab.device_ids[0]
    if panel_id not in devices_by_id:
        return False

    interior_ids = [did for did in cab.device_ids[1:-1] if did in devices_by_id]
    if len(interior_ids) < 2:
        return False

    tour_pts = [(devices_by_id[panel_id].x, devices_by_id[panel_id].y)] + [
        (devices_by_id[did].x, devices_by_id[did].y) for did in interior_ids
    ]
    raw_rects = [ez.normalized() for ez in (exclusions or [])]
    new_rel = _refine_closed_tour_local(tour_pts, raw_rects=raw_rects)
    new_ids = [panel_id] + [interior_ids[idx - 1] for idx in new_rel] + [panel_id]

    if new_ids != cab.device_ids:
        cab.device_ids = new_ids
        return True
    return False


def _manhattan_path(
    points: List[Tuple[float, float]],
    prefer_horizontal_first: bool = True,
    exclusions: Optional[List[ExclusionZone]] = None,
    sym_size: float = 14.0,
    outer_poly: Optional[List[Tuple[float, float]]] = None,
    clearance_pad: float = 0.0,
) -> List[Tuple[float, float]]:
    if len(points) < 2:
        return list(points)
    out: List[Tuple[float, float]] = [points[0]]
    horiz = prefer_horizontal_first
    n = len(points)
    for i in range(1, n):
        p_prev = out[-1]
        p_cur = points[i]
        leg_horiz = horiz
        if i + 1 < n and abs(p_cur[0] - p_prev[0]) > 1e-3 and abs(p_cur[1] - p_prev[1]) > 1e-3:
            p_next = points[i + 1]
            dx_in = p_cur[0] - p_prev[0]
            dy_in = p_cur[1] - p_prev[1]
            dx_out = p_next[0] - p_cur[0]
            dy_out = p_next[1] - p_cur[1]
            v_first_backtracks = (dx_in * dx_out < 0.0) and (abs(dy_out) <= abs(dx_out) * 0.35)
            h_first_backtracks = (dy_in * dy_out < 0.0) and (abs(dx_out) <= abs(dy_out) * 0.35)
            if v_first_backtracks and not h_first_backtracks:
                leg_horiz = True
            elif h_first_backtracks and not v_first_backtracks:
                leg_horiz = False

        seg = _route_pair_orthogonal(
            p_prev,
            p_cur,
            exclusions=exclusions,
            sym_size=sym_size,
            prefer_horizontal_first=leg_horiz,
            outer_poly=outer_poly,
            clearance_pad=clearance_pad,
            existing_pts=out[:-1],
        )
        out.extend(seg[1:])
        horiz = not leg_horiz
    return _collapse_collinear(out, pinned=points)


def _push_point_outside_exclusions(
    px: float,
    py: float,
    exclusions: Optional[List[ExclusionZone]],
    margin: float = 0.8,
) -> Tuple[float, float]:
    if not exclusions:
        return (px, py)
    x, y = px, py
    for ez in exclusions:
        rx0, ry0, rx1, ry1 = ez.normalized()
        if (rx0 - 1e-4) <= x <= (rx1 + 1e-4) and (ry0 - 1e-4) <= y <= (ry1 + 1e-4):
            dl = abs(x - rx0)
            dr = abs(rx1 - x)
            db = abs(y - ry0)
            dt = abs(ry1 - y)
            m = min(dl, dr, db, dt)
            if m == dt:
                y = ry1 + margin
            elif m == db:
                y = ry0 - margin
            elif m == dl:
                x = rx0 - margin
            else:
                x = rx1 + margin
    return (x, y)


def _offset_polyline(
    pts: List[Tuple[float, float]],
    offset: float,
    exclusions: Optional[List[ExclusionZone]] = None,
    outer_poly: Optional[List[Tuple[float, float]]] = None,
) -> List[Tuple[float, float]]:
    """Create a parallel offset polyline (Auxiliary Loop) that stays clear of ExclusionZones AND inside `outer_poly`."""
    if len(pts) < 2:
        return list(pts)

    normals: List[Tuple[float, float]] = []
    for i in range(len(pts) - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        L = math.hypot(dx, dy)
        if L < 1e-6:
            normals.append((0.0, 1.0))
        else:
            normals.append((-dy / L, dx / L))

    raw_rects = [ez.normalized() for ez in (exclusions or [])]
    has_outer = bool(outer_poly and len(outer_poly) >= 3)

    def _is_bad(x: float, y: float) -> bool:
        if raw_rects and any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in raw_rects):
            return True
        if has_outer and not _point_in_poly(x, y, outer_poly):
            return True
        return False

    def _resolve_pt(px: float, py: float, vx: float, vy: float) -> Tuple[float, float]:
        cx, cy = px + vx, py + vy
        if not _is_bad(cx, cy):
            return (cx, cy)
        # Flip to opposite normal side (inward into building / away from exclusion)
        alt_x, alt_y = px - vx, py - vy
        if not _is_bad(alt_x, alt_y):
            return (alt_x, alt_y)
        # Shrink offset toward base KNX point if narrow corridor
        for frac in (0.5, 0.25):
            if not _is_bad(px + vx * frac, py + vy * frac):
                return (px + vx * frac, py + vy * frac)
            if not _is_bad(px - vx * frac, py - vy * frac):
                return (px - vx * frac, py - vy * frac)
        return _push_point_outside_exclusions(px, py, exclusions, margin=max(0.8, abs(offset) * 0.4))

    out: List[Tuple[float, float]] = []
    n_pts = len(pts)
    for i in range(n_pts):
        px, py = pts[i]
        if i == 0:
            vx, vy = normals[0][0] * offset, normals[0][1] * offset
            out.append(_resolve_pt(px, py, vx, vy))
        elif i == n_pts - 1:
            vx, vy = normals[-1][0] * offset, normals[-1][1] * offset
            out.append(_resolve_pt(px, py, vx, vy))
        else:
            n1x, n1y = normals[i - 1]
            n2x, n2y = normals[i]
            bx, by = n1x + n2x, n1y + n2y
            bl = math.hypot(bx, by)
            if bl < 1e-3:
                for nx_c, ny_c in ((n1x, n1y), (n2x, n2y)):
                    out.append(_resolve_pt(px, py, nx_c * offset, ny_c * offset))
                continue
            dot = max(0.35, (n1x * (bx / bl) + n1y * (by / bl)))
            scale = min(2.0, 1.0 / dot) * offset
            vx, vy = (bx / bl) * scale, (by / bl) * scale
            out.append(_resolve_pt(px, py, vx, vy))

    return out


def recompute_cable_geometry(
    cab: CableRun,
    devices_by_id: Dict[str, PlacedDevice],
    sym_size: float,
    exclusions: Optional[List[ExclusionZone]] = None,
    outer_poly: Optional[List[Tuple[float, float]]] = None,
) -> bool:
    """Recompute exclusion-avoiding, outer-wall-respecting orthogonal geometry of a topology-linked CableRun."""
    if not cab.device_ids:
        return False

    live_devs = [devices_by_id[did] for did in cab.device_ids if did in devices_by_id]
    if len(live_devs) < 2:
        return False

    sym = max(4.0, sym_size)
    aux_off = cab.parallel_offset if cab.parallel_offset > 0 else max(1.8, sym * 0.28)
    route_pad = max(aux_off * 1.75, sym * 0.45)

    if cab.cable_type in ("knx_direct", "cat6", "speaker") and len(live_devs) == 2:
        src, hub = live_devs[0], live_devs[1]
        stagger_step = max(1.5, sym * 0.22)
        idx = cab.stagger_index
        entry_pt = (hub.x + idx * stagger_step, hub.y + idx * stagger_step * 0.5)
        cab.points = _route_pair_orthogonal(
            (src.x, src.y),
            entry_pt,
            exclusions=exclusions,
            sym_size=sym,
            prefer_horizontal_first=(idx % 2 != 0),
            outer_poly=outer_poly,
            clearance_pad=max(sym * 0.35, 2.0),
        )
        return True

    raw_pts = [(d.x, d.y) for d in live_devs]
    ortho = _manhattan_path(
        raw_pts,
        prefer_horizontal_first=True,
        exclusions=exclusions,
        sym_size=sym,
        outer_poly=outer_poly,
        clearance_pad=route_pad,
    )
    if cab.cable_type == "knx_aux":
        aux_pts = _offset_polyline(ortho, aux_off, exclusions=exclusions, outer_poly=outer_poly)
        if len(aux_pts) >= 2:
            p0 = raw_pts[0]
            sx, sy = p0[0] + aux_off, p0[1]
            if outer_poly and len(outer_poly) >= 3 and not _point_in_poly(sx, sy, outer_poly):
                sx = p0[0] - aux_off
            s_pt = _push_point_outside_exclusions(sx, sy, exclusions, margin=0.8)
            aux_pts[0] = s_pt
            if raw_pts[0] == raw_pts[-1]:
                aux_pts[-1] = s_pt
        cab.points = aux_pts
    else:
        cab.points = ortho
    return True


def recompute_all_auto_cables(floor: FloorSheet, reoptimize_order: bool = False) -> List[CableRun]:
    """Recompute all topology-linked cables on `floor` (optionally re-optimizing loop order to uncross wires)."""
    devices_by_id = {d.instance_id: d for d in floor.devices}
    sym = max(4.0, floor.symbol_scale_world)

    # If re-optimizing, optimize primary KNX loop first and sync parallel Aux loops to the exact same sequence!
    synced_loop_ids: Optional[List[str]] = None
    if reoptimize_order:
        for cab in floor.cables:
            if cab.cable_type == "knx" and cab.device_ids:
                reoptimize_cable_device_order(cab, devices_by_id, exclusions=floor.exclusions)
                synced_loop_ids = list(cab.device_ids)
                break
        if synced_loop_ids:
            for cab in floor.cables:
                if cab.cable_type == "knx_aux" and cab.device_ids and set(cab.device_ids) == set(synced_loop_ids):
                    cab.device_ids = list(synced_loop_ids)

    updated: List[CableRun] = []
    for cab in floor.cables:
        if cab.device_ids:
            if recompute_cable_geometry(
                cab,
                devices_by_id,
                sym,
                exclusions=floor.exclusions,
                outer_poly=floor.outer_wall_polygon,
            ):
                updated.append(cab)
    return updated


def update_cables_for_moved_device(
    floor: FloorSheet,
    device: PlacedDevice,
    old_x: float,
    old_y: float,
    reoptimize_order: bool = True,
) -> List[CableRun]:
    """Update all auto-routed cables linked to `device` (dynamically reordering loops to eliminate crossings,
    avoiding exclusions, and staying inside complex outer walls) AND snapped manual cables.
    """
    devices_by_id = {d.instance_id: d for d in floor.devices}
    sym = max(4.0, floor.symbol_scale_world)
    snap_tol = max(sym * 1.15, 6.0)
    modified: List[CableRun] = []

    # Re-optimize primary KNX loop order when a loop device moves so wires never tangle or cross!
    synced_loop_ids: Optional[List[str]] = None
    if reoptimize_order:
        for cab in floor.cables:
            if cab.cable_type == "knx" and cab.device_ids and device.instance_id in cab.device_ids:
                reoptimize_cable_device_order(cab, devices_by_id, exclusions=floor.exclusions)
                synced_loop_ids = list(cab.device_ids)
                break

    for cab in floor.cables:
        if cab.device_ids and device.instance_id in cab.device_ids:
            if synced_loop_ids and cab.cable_type == "knx_aux" and set(cab.device_ids) == set(synced_loop_ids):
                cab.device_ids = list(synced_loop_ids)
            if recompute_cable_geometry(
                cab,
                devices_by_id,
                sym,
                exclusions=floor.exclusions,
                outer_poly=floor.outer_wall_polygon,
            ):
                modified.append(cab)
        elif not cab.device_ids and cab.points:
            changed = False
            new_pts = list(cab.points)
            for idx, (px, py) in enumerate(new_pts):
                if math.hypot(px - old_x, py - old_y) <= snap_tol:
                    new_pts[idx] = (device.x, device.y)
                    changed = True
            if changed:
                cab.points = new_pts
                modified.append(cab)

    return modified


def auto_route_floor_cables(
    floor: FloorSheet,
    clear_existing_auto: bool = True,
    include_aux_loop: bool = True,
    include_screen_direct: bool = True,
    include_cat6_star: bool = True,
    include_speaker_runs: bool = True,
) -> Tuple[Dict[str, int], Optional[str]]:
    """Generate uncrossed, exclusion-avoiding, outer-wall-contained automation & ELV cables:
      - KNX Bus Loop + Parallel Auxiliary Loop + Direct Screen Home-Runs (-> HA Panel)
      - Cat 6 Star Runs (CCTV + AP + Screens + Intercom -> Network Rack or HA Panel fallback)
      - Speaker Runs (Central Speakers -> Amplifier, Standalone Speakers -> Standalone Amp)
    """
    if clear_existing_auto:
        floor.cables = [c for c in floor.cables if not c.auto_generated]

    exclusions = floor.exclusions or []
    active_devs = [
        d for d in floor.devices
        if not any(ez.contains_point(d.x, d.y) for ez in exclusions)
    ]

    panels = [d for d in active_devs if d.symbol_key == "ha_panel"]
    if not panels:
        panels = [d for d in floor.devices if d.symbol_key == "ha_panel"]
    racks = [d for d in active_devs if d.symbol_key == "network_rack"]
    if not racks:
        racks = [d for d in floor.devices if d.symbol_key == "network_rack"]
    if not panels and not racks:
        return (
            {"knx_loop_devices": 0, "aux_loop": 0, "screen_direct_runs": 0, "cat6_star_runs": 0, "speaker_runs": 0},
            "No HA Panel or Network Rack found on this floor. Place an HA Panel first so loops can terminate.",
        )

    sym = max(4.0, floor.symbol_scale_world)
    devices_by_id = {d.instance_id: d for d in floor.devices}
    stats = {
        "knx_loop_devices": 0,
        "aux_loop": 0,
        "screen_direct_runs": 0,
        "cat6_star_runs": 0,
        "speaker_runs": 0,
    }

    if panels:
        panel = panels[0]
        panel_pt = (panel.x, panel.y)
        loop_devices = [d for d in active_devs if d.symbol_key in KNX_LOOP_KEYS]
        screens = [d for d in active_devs if d.symbol_key in SCREEN_KEYS]
        stats["knx_loop_devices"] = len(loop_devices)

        if loop_devices:
            order = _optimize_closed_tour_indices(panel_pt, [(d.x, d.y) for d in loop_devices], exclusions=exclusions)
            loop_ids = [panel.instance_id] + [loop_devices[i].instance_id for i in order] + [panel.instance_id]

            knx_cab = CableRun(
                cable_id=new_id("cb"),
                cable_type="knx",
                points=[],
                label="KNX Bus Loop",
                auto_generated=True,
                device_ids=list(loop_ids),
            )
            recompute_cable_geometry(
                knx_cab,
                devices_by_id,
                sym,
                exclusions=exclusions,
                outer_poly=floor.outer_wall_polygon,
            )
            floor.cables.append(knx_cab)

            if include_aux_loop:
                aux_offset = max(1.8, sym * 0.28)
                aux_cab = CableRun(
                    cable_id=new_id("cb"),
                    cable_type="knx_aux",
                    points=[],
                    label="Auxiliary Loop (Parallel)",
                    auto_generated=True,
                    device_ids=list(loop_ids),
                    parallel_offset=aux_offset,
                )
                recompute_cable_geometry(
                    aux_cab,
                    devices_by_id,
                    sym,
                    exclusions=exclusions,
                    outer_poly=floor.outer_wall_polygon,
                )
                floor.cables.append(aux_cab)
                stats["aux_loop"] = 1

        if include_screen_direct and screens:
            half = (len(screens) - 1) * 0.5
            for idx, scr in enumerate(screens):
                stagger_idx = int(round(idx - half))
                dir_cab = CableRun(
                    cable_id=new_id("cb"),
                    cable_type="knx_direct",
                    points=[],
                    label=f"KNX Direct ({scr.label})",
                    auto_generated=True,
                    device_ids=[scr.instance_id, panel.instance_id],
                    stagger_index=stagger_idx,
                )
                recompute_cable_geometry(
                    dir_cab,
                    devices_by_id,
                    sym,
                    exclusions=exclusions,
                    outer_poly=floor.outer_wall_polygon,
                )
                floor.cables.append(dir_cab)
                stats["screen_direct_runs"] += 1

    # Cat 6 Star Runs: CCTV + AP + Screens + Intercom -> Network Rack (fallback: HA Panel)
    if include_cat6_star:
        cat6_hub = racks[0] if racks else (panels[0] if panels else None)
        cat6_devs = [d for d in active_devs if d.symbol_key in CAT6_STAR_KEYS]
        if cat6_hub is not None and cat6_devs:
            half = (len(cat6_devs) - 1) * 0.5
            for idx, dev in enumerate(cat6_devs):
                stagger_idx = int(round(idx - half))
                c6_cab = CableRun(
                    cable_id=new_id("cb"),
                    cable_type="cat6",
                    points=[],
                    label=f"Cat 6 ({dev.label})",
                    auto_generated=True,
                    device_ids=[dev.instance_id, cat6_hub.instance_id],
                    stagger_index=stagger_idx,
                )
                recompute_cable_geometry(
                    c6_cab,
                    devices_by_id,
                    sym,
                    exclusions=exclusions,
                    outer_poly=floor.outer_wall_polygon,
                )
                floor.cables.append(c6_cab)
                stats["cat6_star_runs"] += 1

    # Speaker Runs: pair each speaker with its nearest matching amplifier (Central vs Standalone)
    if include_speaker_runs:
        for spk_keys, amp_key in (
            (CENTRAL_SPEAKER_KEYS, "amplifier"),
            (STANDALONE_SPEAKER_KEYS, "amp_standalone"),
        ):
            amps = [d for d in active_devs if d.symbol_key == amp_key]
            spks = [d for d in active_devs if d.symbol_key in spk_keys]
            if not amps or not spks:
                continue
            for idx, spk in enumerate(spks):
                nearest_amp = min(amps, key=lambda a: _dist((spk.x, spk.y), (a.x, a.y)))
                spk_cab = CableRun(
                    cable_id=new_id("cb"),
                    cable_type="speaker",
                    points=[],
                    label=f"Speaker ({spk.label})",
                    auto_generated=True,
                    device_ids=[spk.instance_id, nearest_amp.instance_id],
                    stagger_index=(idx % 3) - 1,
                )
                recompute_cable_geometry(
                    spk_cab,
                    devices_by_id,
                    sym,
                    exclusions=exclusions,
                    outer_poly=floor.outer_wall_polygon,
                )
                floor.cables.append(spk_cab)
                stats["speaker_runs"] += 1

    return stats, None


def auto_place_callouts(
    floor: FloorSheet,
    clear_existing_auto: bool = True,
    include_ac_cat6: bool = False,
) -> int:
    """Automatically place non-overlapping Arabic callouts (avoiding ExclusionZones & staying inside outer wall)."""
    if clear_existing_auto:
        floor.callouts = [n for n in floor.callouts if not n.auto_generated]

    sym = max(4.0, floor.symbol_scale_world)
    xmin, ymin, xmax, ymax = floor.bounds
    plan_cx = 0.5 * (xmin + xmax)
    plan_cy = 0.5 * (ymin + ymax)
    exclusions = floor.exclusions or []

    occupied_pts: List[Tuple[float, float]] = [(d.x, d.y) for d in floor.devices] + [(n.x, n.y) for n in floor.callouts]
    created = 0

    def _in_excl(x: float, y: float) -> bool:
        return any(ez.contains_point(x, y, pad=sym * 0.25) for ez in exclusions)

    def _pick_callout_anchor(dev: PlacedDevice, step_mult: float = 1.6) -> Tuple[float, float]:
        base_ang = math.atan2(dev.y - plan_cy, dev.x - plan_cx)
        best_pt = (dev.x + sym * step_mult, dev.y + sym * step_mult)
        best_score = -1e9
        for ring in (step_mult, step_mult * 1.65, step_mult * 2.3):
            dist = sym * ring
            for k in range(8):
                ang = base_ang + (k * math.pi / 4.0)
                cx = dev.x + math.cos(ang) * dist
                cy = dev.y + math.sin(ang) * dist
                if _in_excl(cx, cy):
                    continue
                min_d = min((_dist((cx, cy), op) for op in occupied_pts), default=dist)
                score = min(min_d, sym * 3.0) - (ring * sym * 0.25)
                if score > best_score:
                    best_score = score
                    best_pt = (cx, cy)
            if best_score > sym * 1.2:
                break
        if _in_excl(best_pt[0], best_pt[1]):
            best_pt = _push_point_outside_exclusions(best_pt[0], best_pt[1], exclusions, margin=sym * 0.4)
        occupied_pts.append(best_pt)
        return best_pt

    callout_font_world = max(2.5, sym * 0.38)
    line_gap = max(sym * 0.65, callout_font_world * 1.55)
    has_outer = bool(floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3)
    if has_outer:
        from stats_placer import clamp_inside_outer_wall

    for dev in floor.devices:
        if any(ez.contains_point(dev.x, dev.y) for ez in exclusions):
            continue
        entries: List[Tuple[str, str]] = []
        if dev.symbol_key in SCREEN_KEYS:
            entries.append(("كابل كات 6 من الراك", "#2563EB"))
            entries.append(("ارتفاع 140 سم من الأرض", "#E11D48"))
        elif dev.symbol_key in KEYPAD_KEYS:
            entries.append(("ارتفاع 140 سم من الأرض", "#E11D48"))
        elif dev.symbol_key == "access_point":
            entries.append(("كابل كات 6 من الراك", "#2563EB"))
        elif dev.symbol_key == "intercom":
            entries.append(("كابل كات 6 من الراك", "#2563EB"))
            entries.append(("ارتفاع 140 سم من الأرض", "#E11D48"))
        elif include_ac_cat6 and dev.symbol_key == "ir_ac_tx":
            entries.append(("كابل كات 6 من لوحة الأوتوميشن", "#0F766E"))

        if not entries:
            continue

        ax, ay = _pick_callout_anchor(dev, step_mult=1.55)
        if has_outer:
            ax, ay = clamp_inside_outer_wall(ax, ay, floor, anchor_x=dev.x, anchor_y=dev.y, inward_margin=sym * 0.25)
        for idx, (text, col_hex) in enumerate(entries):
            ny = ay - idx * line_gap
            if _in_excl(ax, ny):
                ny = ay + (idx + 1) * line_gap
            occupied_pts.append((ax, ny))
            note = CalloutNote(
                note_id=new_id("nt"),
                text=text,
                x=ax,
                y=ny,
                target_x=dev.x if idx == 0 else None,
                target_y=dev.y if idx == 0 else None,
                font_size=callout_font_world,
                rotation=0.0,
                color_hex=col_hex,
                auto_generated=True,
                source_device_id=dev.instance_id,
            )
            floor.callouts.append(note)
            created += 1

    return created
