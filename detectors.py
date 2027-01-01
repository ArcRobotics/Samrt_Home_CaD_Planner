"""Auto Room Detection and Auto Door Swing Detection (Single & Double Swing Doors) for DXF/DWG and Vector PDF plans.

Door geometry rules match standard CAD architectural blocks:
- Single Swing Door: ~70-110 deg circular swing arc strictly paired with a physical door leaf
  (straight line or narrow rectangular leaf anchored at the arc center/hinge and meeting one arc endpoint).
- Double Swing Door (French Door): Two valid single-swing doors with matching radii (~<=18% diff),
  opposing hinges spaced ~1.6*r..2.35*r apart, and swing endpoints meeting near the center.
- False-positive protection: Rejects isolated arcs without a door leaf (e.g., speaker icons, legend symbols,
  furniture curves) and excludes detected legend/title-block tables.
"""
from __future__ import annotations
import math
import re
from collections import defaultdict
from typing import Dict, List, Tuple, Optional

from models import ExclusionZone, VectorSegment, RoomZone, DoorMarker, new_id
from cad_loader import LoadedPlan


ROOM_PATTERNS: List[Tuple[str, str]] = [
    (r"\b(master\s*bed\s*room|m\.?\s*bedroom|master\s*suite)\b", "master_bedroom"),
    (r"\b(bed\s*room|bedroom|bed\s*rm|غرفة\s*نوم|نوم)\b", "bedroom"),
    (r"\b(guest\s*bath\s*room|bath\s*room|bathroom|bath|toilet|w\.?c\.?|lavatory|حمام|تواليت)\b", "bathroom"),
    (r"\b(living\s*room|living|family\s*room|lounge|معيشة|ليفنج)\b", "living"),
    (r"\b(reception|reciption|rec\.?|salon|saloon|guest\s*room|ريسبشن|استقبال|صالون)\b", "reception"),
    (r"\b(kitchen|kitchenette|pantry|مطبخ|اوفيس)\b", "kitchen"),
    (r"\b(dining\s*room|dining|سفرة|طعام)\b", "dining"),
    (r"\b(dressing|wardrobe|closet|walk.?in|دريسنج|ملابس)\b", "dressing"),
    (r"\b(corridor|hallway|hall|lobby|foyer|passage|طرقة|ممر|هول|لوبي)\b", "corridor"),
    (r"\b(terrace|balcony|veranda|patio|تراس|بلكونة|شرفة)\b", "balcony"),
    (r"\b(maid|nanny|driver|laundry|lundry|utility|store|storage|مخزن|غسيل|خادمة)\b", "utility"),
    (r"\b(office|study|library|مكتب)\b", "office"),
    (r"\b(entrance|entry|porch|مدخل)\b", "entrance"),
    (r"\b(stair|stairs|elevator|lift|سلم|مصعد)\b", "circulation"),
    (r"\b(garage|parking|جراج)\b", "garage"),
]


NON_ROOM_QUALIFIERS = (
    "window", "windows", "win.", "door", "doors", "detail", "details",
    "elevation", "section", "schedule", "legend", "scale", "curtain",
    "shutter", "glass", "frame", "aluminum", "aluminium", "railing",
    "balustrade", "cabinet", "vanity", "sink", "shower", "mirror",
    "dimension", "profile", "sill", "lintel", "mullion",
    "شباك", "نافذة", "باب", "قطاع", "واجهة", "تفصيل", "جدول",
)


def _point_in_exclusions(x: float, y: float, exclusions: Optional[List[ExclusionZone]]) -> bool:
    if not exclusions:
        return False
    return any(ez.contains_point(x, y) for ez in exclusions)


def _classify_room_text(text: str) -> Optional[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) < 2 or len(clean) > 45:
        return None
    low = clean.lower()
    # Reject architectural schedule/elevation labels such as "MASTER BEDROOM WINDOW" or "BATHROOM DETAIL"
    if any(re.search(rf"\b{re.escape(q)}\b", low) if q.isascii() else (q in low) for q in NON_ROOM_QUALIFIERS):
        return None
    for pattern, cat in ROOM_PATTERNS:
        if re.search(pattern, low, re.I):
            return cat
    return None


def _estimate_legend_x_cutoff(plan: LoadedPlan) -> Optional[float]:
    """Detect if the right side of the drawing contains a Legend or Title-block sidebar.
    Returns the X coordinate where the right sidebar begins, or None if absent.
    """
    xmin, ymin, xmax, ymax = plan.bounds
    w = xmax - xmin
    if w <= 1.0:
        return None
    legend_keywords = ("description", "device", "drg. title", "drawn by", "project manager", "knx cable")
    titleblock_keywords = ("general notes", "general", "key plan", "revisions", "project name", "drawing description", "client", "dissipline", "discipline")
    legend_xs = []
    tb_xs = []
    for seg in plan.segments:
        if seg.kind == "text" and seg.points and seg.text:
            low = seg.text.lower().strip()
            tx = seg.points[0][0]
            if tx > xmin + w * 0.55:
                if any(k in low for k in legend_keywords):
                    legend_xs.append(tx)
                if any(k == low or (len(k) >= 6 and k in low) for k in titleblock_keywords):
                    tb_xs.append(tx)
    if len(tb_xs) >= 3 and min(tb_xs) > xmin + w * 0.78:
        # Tight right-edge engineering title block (e.g. AMARA sidebar at x~86%): step just 0.8% left to keep adjacent rooms intact
        return min(tb_xs) - w * 0.008
    if len(legend_xs) >= 2:
        # Wider NexGen symbol+description legend sidebar
        margin_f = 0.09 if plan.source_type == "pdf" else 0.06
        return max(xmin + w * 0.50, min(legend_xs) - w * margin_f)
    if plan.source_type == "pdf":
        return xmin + w * 0.84
    return None


def detect_rooms(
    plan: LoadedPlan,
    exclusions: Optional[List[ExclusionZone]] = None,
    use_ocr_fallback: bool = False,
) -> List[RoomZone]:
    """Detect rooms from DXF TEXT/MTEXT or PDF text coordinates, merging multi-word nearby tokens.
    When `use_ocr_fallback=True` and native text yields < 2 rooms (e.g., stroke-rendered DXFs),
    runs the pluggable offline OCR adapter over text-like layers.
    """
    text_segs = [s for s in plan.segments if s.kind == "text" and s.points and s.text.strip()]
    xmin, ymin, xmax, ymax = plan.bounds
    span = max(xmax - xmin, ymax - ymin, 1.0)
    merge_dist = span * 0.036
    legend_x = _estimate_legend_x_cutoff(plan)

    used = [False] * len(text_segs)
    merged_tokens: List[Tuple[str, float, float, float]] = []

    def _is_dimension_number(tok: str) -> bool:
        t = tok.strip()
        if re.match(r"^[+-]?\d+\.\d+\s*(m|cm|mm)?$", t, re.I):
            return True
        if re.match(r"^\d{3,}\s*(cm|mm)?$", t, re.I):
            return True
        return False

    for i, seg in enumerate(text_segs):
        if used[i]:
            continue
        t0 = seg.text.strip()
        if _is_dimension_number(t0):
            used[i] = True
            continue
        x0, y0 = seg.points[0]
        group = [(x0, y0, t0, seg.text_height)]
        used[i] = True
        for j in range(i + 1, len(text_segs)):
            if used[j]:
                continue
            tj = text_segs[j].text.strip()
            if _is_dimension_number(tj):
                continue
            xj, yj = text_segs[j].points[0]
            if abs(yj - y0) <= max(seg.text_height * 1.10, span * 0.007) and abs(xj - x0) <= merge_dist:
                group.append((xj, yj, tj, text_segs[j].text_height))
                used[j] = True
        group.sort(key=lambda g: g[0])
        combined = " ".join(g[2] for g in group)
        combined = re.sub(r"\b\d+\.\d+\b", "", combined)
        combined = re.sub(r"\s+", " ", combined).strip()
        avg_x = sum(g[0] for g in group) / len(group)
        avg_y = sum(g[1] for g in group) / len(group)
        max_h = max(g[3] for g in group)
        merged_tokens.append((combined, avg_x, avg_y, max_h))

    rooms: List[RoomZone] = []
    dedup_r = span * 0.02
    box_half = span * 0.045

    for txt, x, y, th in merged_tokens:
        cat = _classify_room_text(txt)
        if not cat:
            continue
        if legend_x is not None and x >= legend_x:
            continue
        if _point_in_exclusions(x, y, exclusions):
            continue
        if any(math.hypot(x - r.x, y - r.y) < dedup_r and r.category == cat for r in rooms):
            continue
        rooms.append(
            RoomZone(
                room_id=new_id("rm"),
                name=txt.upper() if txt.isascii() else txt,
                category=cat,
                x=x,
                y=y,
                bbox=(x - box_half, y - box_half * 0.6, x + box_half, y + box_half * 0.6),
                confidence=0.92,
                source="auto",
            )
        )

    # Disambiguate identical room names (e.g., BEDROOM -> BEDROOM 1, BEDROOM 2) ordered top-to-bottom, left-to-right
    name_counts: Dict[str, int] = {}
    for r in rooms:
        name_counts[r.name] = name_counts.get(r.name, 0) + 1
    rooms.sort(key=lambda r: (-round(r.y, 1), round(r.x, 1)))
    seen_idx: Dict[str, int] = {}
    for r in rooms:
        if name_counts[r.name] > 1:
            seen_idx[r.name] = seen_idx.get(r.name, 0) + 1
            r.name = f"{r.name} {seen_idx[r.name]}"

    if use_ocr_fallback and len(rooms) < 2:
        try:
            from ocr_adapter import recognize_rooms_ocr
            ocr_rooms, _raw_cnt = recognize_rooms_ocr(plan, exclusions=exclusions)
            for oroom in ocr_rooms:
                if not any(math.hypot(oroom.x - r.x, oroom.y - r.y) < dedup_r for r in rooms):
                    rooms.append(oroom)
        except Exception:
            pass

    return rooms


def _fit_circle_3pts(
    p1: Tuple[float, float], p2: Tuple[float, float], p3: Tuple[float, float]
) -> Optional[Tuple[float, float, float]]:
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    d = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-6:
        return None
    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    if not math.isfinite(r) or r <= 1e-4:
        return None
    return (ux, uy, r)


def _arc_sweep_deg(start_deg: float, end_deg: float) -> float:
    return (end_deg - start_deg) % 360.0


def _angle_pt(cx: float, cy: float, r: float, deg: float) -> Tuple[float, float]:
    rad = math.radians(deg)
    return (cx + r * math.cos(rad), cy + r * math.sin(rad))


def _test_polyline_as_door_arc(
    pts: List[Tuple[float, float]], min_r: float, max_r: float
) -> Optional[Tuple[float, float, float, float, float]]:
    """Test whether an open polyline approximates a ~70-110 deg circular door swing arc."""
    if len(pts) < 4:
        return None
    p_start, p_mid, p_end = pts[0], pts[len(pts) // 2], pts[-1]
    if math.hypot(p_end[0] - p_start[0], p_end[1] - p_start[1]) < min_r * 0.7:
        return None
    fit = _fit_circle_3pts(p_start, p_mid, p_end)
    if not fit:
        return None
    cx, cy, r = fit
    if not (min_r <= r <= max_r):
        return None
    max_err = max(abs(math.hypot(px - cx, py - cy) - r) for px, py in pts)
    if max_err > r * 0.06:
        return None
    chord = math.hypot(p_end[0] - p_start[0], p_end[1] - p_start[1])
    ratio = chord / r
    # 72 deg -> 1.175, 90 deg -> 1.414, 108 deg -> 1.618
    if not (1.15 <= ratio <= 1.65):
        return None
    a1 = math.degrees(math.atan2(p_start[1] - cy, p_start[0] - cx)) % 360.0
    a2 = math.degrees(math.atan2(p_end[1] - cy, p_end[0] - cx)) % 360.0
    if _arc_sweep_deg(a1, a2) > 180.0:
        a1, a2 = a2, a1
    sweep = _arc_sweep_deg(a1, a2)
    if not (68.0 <= sweep <= 112.0):
        return None
    return (cx, cy, r, a1, a2)


def _extract_straight_segments(plan: LoadedPlan, min_len: float, max_len: float) -> List[Tuple[float, float, float, float, float]]:
    """Extract all straight line segments (from LINE and LWPOLYLINE edges) that could be a door leaf."""
    segs: List[Tuple[float, float, float, float, float]] = []
    for seg in plan.segments:
        if seg.kind == "line" and len(seg.points) == 2:
            (x0, y0), (x1, y1) = seg.points
            d = math.hypot(x1 - x0, y1 - y0)
            if min_len <= d <= max_len:
                segs.append((x0, y0, x1, y1, d))
        elif seg.kind == "polyline" and len(seg.points) >= 2:
            # Skip dense curved polylines; only examine architectural walls/leaf rectangles
            if len(seg.points) <= 8:
                for i in range(len(seg.points) - 1):
                    x0, y0 = seg.points[i]
                    x1, y1 = seg.points[i + 1]
                    d = math.hypot(x1 - x0, y1 - y0)
                    if min_len <= d <= max_len:
                        segs.append((x0, y0, x1, y1, d))
    return segs


def _find_attached_door_leaf(
    cx: float,
    cy: float,
    r: float,
    start_deg: float,
    end_deg: float,
    leaf_lines: List[Tuple[float, float, float, float, float]],
) -> Tuple[Optional[Tuple[float, float]], bool]:
    """Verify the CAD door signature from image_d38a57.png:
    A physical door leaf connects the hinge (cx, cy) radially to one of the two arc endpoints.
    Returns (leaf_tip_point, has_threshold_line).
    """
    p_start = _angle_pt(cx, cy, r, start_deg)
    p_end = _angle_pt(cx, cy, r, end_deg)
    # Allow small offset for double-line leaf thickness (typical leaf thickness is 4-12% of door width)
    hinge_tol = max(r * 0.20, 0.5)
    tip_tol = max(r * 0.22, 0.5)

    matched_start = False
    matched_end = False

    for x0, y0, x1, y1, d in leaf_lines:
        if not (r * 0.72 <= d <= r * 1.24):
            continue
        d0_hinge = math.hypot(x0 - cx, y0 - cy)
        d1_hinge = math.hypot(x1 - cx, y1 - cy)

        # Check (p0 near hinge, p1 near arc endpoint) OR (p1 near hinge, p0 near arc endpoint)
        if d0_hinge <= hinge_tol:
            if math.hypot(x1 - p_start[0], y1 - p_start[1]) <= tip_tol:
                matched_start = True
            if math.hypot(x1 - p_end[0], y1 - p_end[1]) <= tip_tol:
                matched_end = True
        if d1_hinge <= hinge_tol:
            if math.hypot(x0 - p_start[0], y0 - p_start[1]) <= tip_tol:
                matched_start = True
            if math.hypot(x0 - p_end[0], y0 - p_end[1]) <= tip_tol:
                matched_end = True

    if matched_start and matched_end:
        return p_end, True
    if matched_end:
        return p_end, False
    if matched_start:
        return p_start, False
    return None, False


def detect_doors(
    plan: LoadedPlan,
    min_radius_override: float = 0.0,
    max_radius_override: float = 0.0,
    hidden_layers: Optional[List[str]] = None,
    exclusions: Optional[List[ExclusionZone]] = None,
) -> List[DoorMarker]:
    """Detect single & double architectural swing doors matching standard CAD door blocks.

    Requires BOTH a ~70-110 deg swing arc AND a matching straight door leaf (hinge -> arc endpoint)
    to eliminate false positives over legends, speakers, furniture, and title blocks.
    """
    xmin, ymin, xmax, ymax = plan.bounds
    span = max(xmax - xmin, ymax - ymin, 1.0)
    hidden = set(hidden_layers or [])
    legend_x = _estimate_legend_x_cutoff(plan)

    # Tighter, realistic residential door width range (1.0% .. 5.8% of overall drawing span unless overridden)
    min_r = min_radius_override if min_radius_override > 0 else span * 0.010
    max_r = max_radius_override if max_radius_override > 0 else span * 0.058
    if max_r < min_r:
        max_r = min_r * 3.0

    leaf_lines = _extract_straight_segments(plan, min_r * 0.70, max_r * 1.25)

    # Candidate single-swing doors: (cx, cy, r, sa, ea, layer, conf, leaf_tip)
    raw_singles: List[Tuple[float, float, float, float, float, str, float, Tuple[float, float]]] = []
    dedup_dist = max(min_r * 0.75, span * 0.008)

    def _add_candidate(
        cx: float,
        cy: float,
        r: float,
        sa: float,
        ea: float,
        layer: str,
        conf: float,
        leaf_tip: Tuple[float, float],
    ) -> None:
        if legend_x is not None and cx >= legend_x:
            return
        if _point_in_exclusions(cx, cy, exclusions):
            return
        for existing in raw_singles:
            if math.hypot(cx - existing[0], cy - existing[1]) < dedup_dist and abs(r - existing[2]) < max(r, existing[2]) * 0.35:
                return
        raw_singles.append((cx, cy, r, sa, ea, layer, min(0.99, conf), leaf_tip))

    # 1. DXF ARC entities (primary & cleanest source for DWG/DXF door blocks)
    for seg in plan.segments:
        if seg.layer in hidden:
            continue
        if seg.kind == "arc" and seg.center is not None:
            sweep = _arc_sweep_deg(seg.start_angle, seg.end_angle)
            if 68.0 <= sweep <= 112.0 and min_r <= seg.radius <= max_r:
                cx, cy = seg.center
                leaf_tip, has_thresh = _find_attached_door_leaf(cx, cy, seg.radius, seg.start_angle, seg.end_angle, leaf_lines)
                if leaf_tip is not None:
                    conf = 0.88 + (0.06 if has_thresh else 0.0)
                    if any(k in seg.layer.lower() for k in ("door", "dr", "arch", "a-")):
                        conf += 0.05
                    _add_candidate(cx, cy, seg.radius, seg.start_angle, seg.end_angle, seg.layer, conf, leaf_tip)

    # 2. Polyline / PDF curves (must ALSO have an attached straight door leaf!)
    for seg in plan.segments:
        if seg.layer in hidden:
            continue
        if seg.kind == "polyline" and len(seg.points) >= 4:
            res = _test_polyline_as_door_arc(seg.points, min_r, max_r)
            if res:
                cx, cy, r, a1, a2 = res
                leaf_tip, has_thresh = _find_attached_door_leaf(cx, cy, r, a1, a2, leaf_lines)
                if leaf_tip is not None:
                    conf = 0.84 + (0.08 if has_thresh else 0.0)
                    _add_candidate(cx, cy, r, a1, a2, seg.layer, conf, leaf_tip)

    # 3. Tessellated short LINE chains (AutoCAD -> PDF export)
    short_max = max_r * 0.26
    short_min = max(0.2, min_r * 0.02)
    q_scale = 10.0 if span < 2000 else 1.0

    def qpt(pt: Tuple[float, float]) -> Tuple[int, int]:
        return (round(pt[0] * q_scale), round(pt[1] * q_scale))

    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    adj = defaultdict(list)
    for seg in plan.segments:
        if seg.layer in hidden:
            continue
        if seg.kind == "line" and len(seg.points) == 2:
            p0, p1 = seg.points
            d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if short_min <= d <= short_max:
                if legend_x is not None and p0[0] >= legend_x:
                    continue
                u, v = qpt(p0), qpt(p1)
                if u != v:
                    eidx = len(edges)
                    edges.append((p0, p1))
                    adj[u].append((v, eidx, p1))
                    adj[v].append((u, eidx, p0))

    visited = set()
    for u, nbrs in list(adj.items()):
        if len(nbrs) not in (1, 3):
            continue
        for v, eidx, vp in nbrs:
            if eidx in visited:
                continue
            p0, p1 = edges[eidx]
            start_pt = p0 if qpt(p0) == u else p1
            chain_pts = [start_pt, vp]
            visited.add(eidx)
            curr_k = v
            while len(adj[curr_k]) == 2 and len(chain_pts) < 40:
                progressed = False
                for nk, ne, np in adj[curr_k]:
                    if ne not in visited:
                        visited.add(ne)
                        chain_pts.append(np)
                        curr_k = nk
                        progressed = True
                        break
                if not progressed:
                    break
            if len(chain_pts) >= 4:
                res = _test_polyline_as_door_arc(chain_pts, min_r, max_r)
                if res:
                    cx, cy, r, a1, a2 = res
                    leaf_tip, has_thresh = _find_attached_door_leaf(cx, cy, r, a1, a2, leaf_lines)
                    if leaf_tip is not None:
                        _add_candidate(cx, cy, r, a1, a2, "TESSELLATED_ARC", 0.85 + (0.06 if has_thresh else 0.0), leaf_tip)

    # 4. Pair mirrored single doors into Double Swing Doors (French Doors from image_d38a57.png)
    paired = [False] * len(raw_singles)
    doors: List[DoorMarker] = []

    for i in range(len(raw_singles)):
        if paired[i]:
            continue
        cx1, cy1, r1, sa1, ea1, lyr1, conf1, tip1 = raw_singles[i]
        # The free (non-leaf) arc endpoint meets the second door's free arc endpoint in a double door
        p1_s = _angle_pt(cx1, cy1, r1, sa1)
        p1_e = _angle_pt(cx1, cy1, r1, ea1)
        free1 = p1_e if math.hypot(tip1[0] - p1_s[0], tip1[1] - p1_s[1]) < math.hypot(tip1[0] - p1_e[0], tip1[1] - p1_e[1]) else p1_s

        best_j = -1
        for j in range(i + 1, len(raw_singles)):
            if paired[j]:
                continue
            cx2, cy2, r2, sa2, ea2, lyr2, conf2, tip2 = raw_singles[j]
            avg_r = 0.5 * (r1 + r2)
            if abs(r1 - r2) > avg_r * 0.20:
                continue
            hinge_dist = math.hypot(cx2 - cx1, cy2 - cy1)
            if not (1.55 * avg_r <= hinge_dist <= 2.40 * avg_r):
                continue
            p2_s = _angle_pt(cx2, cy2, r2, sa2)
            p2_e = _angle_pt(cx2, cy2, r2, ea2)
            free2 = p2_e if math.hypot(tip2[0] - p2_s[0], tip2[1] - p2_s[1]) < math.hypot(tip2[0] - p2_e[0], tip2[1] - p2_e[1]) else p2_s
            # Meeting point: either free endpoints meet, or open tips meet
            meet_dist = min(
                math.hypot(free1[0] - free2[0], free1[1] - free2[1]),
                math.hypot(p1_s[0] - p2_s[0], p1_s[1] - p2_s[1]),
                math.hypot(p1_s[0] - p2_e[0], p1_s[1] - p2_e[1]),
                math.hypot(p1_e[0] - p2_s[0], p1_e[1] - p2_s[1]),
                math.hypot(p1_e[0] - p2_e[0], p1_e[1] - p2_e[1]),
            )
            if meet_dist <= avg_r * 0.35:
                best_j = j
                break

        if best_j >= 0:
            paired[i] = True
            paired[best_j] = True
            cx2, cy2, r2, sa2, ea2, _lyr2, conf2, _tip2 = raw_singles[best_j]
            doors.append(
                DoorMarker(
                    door_id=new_id("dr"),
                    x=cx1,
                    y=cy1,
                    radius=0.5 * (r1 + r2),
                    start_angle=sa1,
                    end_angle=ea1,
                    layer=lyr1,
                    confidence=round(min(0.99, max(conf1, conf2) + 0.04), 2),
                    source="auto",
                    door_type="double",
                    leaf_end=tip1,
                    second_hinge=(cx2, cy2),
                    second_start_angle=sa2,
                    second_end_angle=ea2,
                )
            )
        else:
            paired[i] = True
            doors.append(
                DoorMarker(
                    door_id=new_id("dr"),
                    x=cx1,
                    y=cy1,
                    radius=r1,
                    start_angle=sa1,
                    end_angle=ea1,
                    layer=lyr1,
                    confidence=round(conf1, 2),
                    source="auto",
                    door_type="single",
                    leaf_end=tip1,
                )
            )

    return doors


def find_nearest_room(x: float, y: float, rooms: List[RoomZone]) -> str:
    """Return the room containing (x, y) (preferring user-drawn polygons/rects), or the closest room centroid."""
    if not rooms:
        return ""
    # Priority 1: point strictly inside a manual highlighted polygon/rect
    for r in rooms:
        if r.source == "manual" and r.contains_point(x, y):
            return r.name
    # Priority 2: point inside any auto room bbox
    for r in rooms:
        if r.contains_point(x, y):
            return r.name
    # Fallback: closest centroid
    best = min(rooms, key=lambda r: math.hypot(r.x - x, r.y - y))
    return best.name
