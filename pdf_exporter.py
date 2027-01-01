"""Crisp Vector PDF Sheet Exporter (A3 / A4 Landscape, single floor or multi-page all floors).

Matches the Arc automation drawing sheet layout:
- Left main viewport (~73%): crisp CAD vector geometry, placed vector/asset symbols, cables, bilingual callouts.
- Right engineering sidebar (~27%): Arc logo, Device Legend, Cable Legend, Arabic General Notes, Title Block.
"""
from __future__ import annotations
import os
import math
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from models import FloorSheet, ProjectMetadata, VectorSegment
from cad_loader import LoadedPlan
from symbols import (
    SYMBOL_CATALOG,
    CABLE_CATALOG,
    STANDARD_ARABIC_NOTES,
    draw_symbol_reportlab,
    hex_to_rgb01,
)

# Optional RTL Arabic shaping
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    HAS_ARABIC_LIBS = True
except ImportError:
    HAS_ARABIC_LIBS = False


_REGISTERED_ARABIC_FONT: Optional[str] = None


def _ensure_arabic_font() -> str:
    """Locate and register a Unicode TTF font supporting Arabic + Latin glyphs."""
    global _REGISTERED_ARABIC_FONT
    if _REGISTERED_ARABIC_FONT:
        return _REGISTERED_ARABIC_FONT

    candidates = [
        ("NG_Arabic", r"C:\Windows\Fonts\arial.ttf"),
        ("NG_Arabic", r"C:\Windows\Fonts\tahoma.ttf"),
        ("NG_Arabic", r"C:\Windows\Fonts\segoeui.ttf"),
        ("NG_Arabic", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("NG_Arabic", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        ("NG_Arabic", "/System/Library/Fonts/Supplemental/Arial.ttf"),
    ]
    for fname, fpath in candidates:
        if os.path.isfile(fpath):
            try:
                pdfmetrics.registerFont(TTFont(fname, fpath))
                _REGISTERED_ARABIC_FONT = fname
                return fname
            except Exception:
                continue
    _REGISTERED_ARABIC_FONT = "Helvetica"
    return "Helvetica"


def shape_text(text: str) -> str:
    """Apply Arabic shaping and BiDi reordering when text contains Arabic characters."""
    if not text:
        return ""
    has_ar = any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in text)
    if has_ar and HAS_ARABIC_LIBS:
        try:
            reshaped = arabic_reshaper.reshape(text)
            return get_display(reshaped)
        except Exception:
            return text
    return text


def compute_auto_notes(floor: FloorSheet) -> List[str]:
    """Build Arabic General Notes dynamically from placed devices (or return user overrides)."""
    if floor.general_notes_override is not None:
        return [n.strip() for n in floor.general_notes_override if n.strip()]

    keys = []
    # Always include lighting/shutter aggregation note if any HA panel or switches exist
    for dev in floor.devices:
        spec = SYMBOL_CATALOG.get(dev.symbol_key)
        if spec:
            for trig in spec.note_triggers:
                if trig not in keys:
                    keys.append(trig)
    if not keys:
        keys = ["lighting_returns", "ac_cat6", "height_140", "curtain_pocket", "intercom_cat6"]
    return [STANDARD_ARABIC_NOTES[k] for k in keys if k in STANDARD_ARABIC_NOTES]


def _wrap_text(text: str, font_name: str, font_size: float, max_width: float) -> List[str]:
    words = text.split()
    lines: List[str] = []
    curr = ""
    for w in words:
        trial = f"{curr} {w}".strip()
        if pdfmetrics.stringWidth(shape_text(trial), font_name, font_size) <= max_width or not curr:
            curr = trial
        else:
            lines.append(curr)
            curr = w
    if curr:
        lines.append(curr)
    return lines or [text]


def _point_in_masked_exclusions(px: float, py: float, masked_ex) -> bool:
    return any(ez.contains_point(px, py) for ez in masked_ex)


def _clip_segment_outside_rect(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    rect: Tuple[float, float, float, float],
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Subtract axis-aligned rectangle `rect=(rx0,ry0,rx1,ry1)` from segment p0->p1 using Liang-Barsky.
    Returns 0, 1, or 2 sub-segments that lie strictly outside `rect`.
    """
    rx0, ry0, rx1, ry1 = rect
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x0 - rx0),
        (dx, rx1 - x0),
        (-dy, y0 - ry0),
        (dy, ry1 - y0),
    ):
        if abs(p) < 1e-12:
            if q < 0.0:
                return [(p0, p1)]  # Completely outside rect
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return [(p0, p1)]
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return [(p0, p1)]
                if r < t1:
                    t1 = r

    if t0 > t1:
        return [(p0, p1)]

    # Portion [t0, t1] is INSIDE rect -> keep [0, t0] and [t1, 1]
    out: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    if t0 > 1e-5:
        out.append((p0, (x0 + dx * t0, y0 + dy * t0)))
    if t1 < 1.0 - 1e-5:
        out.append(((x0 + dx * t1, y0 + dy * t1), p1))
    return out


def _subtract_exclusions_from_segment(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    ex_rects: List[Tuple[float, float, float, float]],
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Return all visible pieces of segment p0->p1 strictly outside every exclusion rectangle."""
    if not ex_rects:
        return [(p0, p1)]
    pieces = [(p0, p1)]
    for rect in ex_rects:
        next_pieces: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
        for a, b in pieces:
            next_pieces.extend(_clip_segment_outside_rect(a, b, rect))
        pieces = next_pieces
        if not pieces:
            break
    return pieces


def _seg_in_exclusions(seg: VectorSegment, masked_ex) -> bool:
    if not masked_ex:
        return False
    if seg.center is not None:
        cx, cy = seg.center
        return any(ez.contains_point(cx, cy) for ez in masked_ex)
    if seg.points:
        if len(seg.points) == 1:
            return _point_in_masked_exclusions(seg.points[0][0], seg.points[0][1], masked_ex)
        if all(_point_in_masked_exclusions(px, py, masked_ex) for px, py in seg.points):
            return True
    return False


def compute_active_bounds(
    plan: Optional[LoadedPlan],
    floor: FloorSheet,
    hide_dimensions: bool = False,
) -> Tuple[float, float, float, float]:
    """Compute tight world bounding box of ONLY non-excluded geometry & placed devices so excluded areas
    are completely cropped out and never shrink the exported floor plan."""
    base_bounds = plan.bounds if plan else floor.bounds
    masked_ex = [ez for ez in floor.exclusions if ez.mask_in_pdf]
    if not masked_ex or not plan:
        return base_bounds

    ex_rects = [ez.normalized() for ez in masked_ex]
    hidden = set(floor.hidden_layers)
    xs: List[float] = []
    ys: List[float] = []

    for seg in plan.segments:
        if seg.layer in hidden or (hide_dimensions and seg.is_dimension) or _seg_in_exclusions(seg, masked_ex):
            continue
        if seg.kind == "line" and len(seg.points) == 2:
            for a, b in _subtract_exclusions_from_segment(seg.points[0], seg.points[1], ex_rects):
                xs.extend([a[0], b[0]])
                ys.extend([a[1], b[1]])
        elif seg.kind == "polyline" and len(seg.points) >= 2:
            for i in range(len(seg.points) - 1):
                for a, b in _subtract_exclusions_from_segment(seg.points[i], seg.points[i + 1], ex_rects):
                    xs.extend([a[0], b[0]])
                    ys.extend([a[1], b[1]])
        elif seg.kind == "text" and seg.points:
            px, py = seg.points[0]
            if not _point_in_masked_exclusions(px, py, masked_ex):
                xs.append(px)
                ys.append(py)
        elif seg.center is not None:
            cx, cy = seg.center
            if not _point_in_masked_exclusions(cx, cy, masked_ex):
                r = abs(seg.radius)
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])

    for d in floor.devices:
        if not _point_in_masked_exclusions(d.x, d.y, masked_ex):
            xs.append(d.x)
            ys.append(d.y)

    if len(xs) < 4:
        return base_bounds
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    pad_x = max(2.0, (xmax - xmin) * 0.03)
    pad_y = max(2.0, (ymax - ymin) * 0.03)
    return (xmin - pad_x, ymin - pad_y, xmax + pad_x, ymax + pad_y)


def _draw_plan_vectors(
    c: rl_canvas.Canvas,
    plan: Optional[LoadedPlan],
    floor: FloorSheet,
    vx: float,
    vy: float,
    vw: float,
    vh: float,
    hide_dimensions: bool = False,
) -> Tuple[float, float, float]:
    """Render floor plan crisp vectors (or raster underlay) inside viewport (vx, vy, vw, vh).
    Returns (scale, off_x, off_y) mapping world (wx, wy) -> pdf (off_x + wx*scale, off_y + wy*scale).
    """
    xmin, ymin, xmax, ymax = compute_active_bounds(plan, floor, hide_dimensions=hide_dimensions)
    bw = max(1.0, xmax - xmin)
    bh = max(1.0, ymax - ymin)
    margin = 10.0
    scale = min((vw - 2 * margin) / bw, (vh - 2 * margin) / bh)
    off_x = vx + (vw - bw * scale) * 0.5 - xmin * scale
    off_y = vy + (vh - bh * scale) * 0.5 - ymin * scale

    masked_ex = [ez for ez in floor.exclusions if ez.mask_in_pdf]
    ex_rects = [ez.normalized() for ez in masked_ex]

    c.saveState()
    # Clip to viewport rectangle
    clip = c.beginPath()
    clip.rect(vx + 1, vy + 1, vw - 2, vh - 2)
    c.clipPath(clip, stroke=0, fill=0)

    if plan and plan.raster_png_path and os.path.isfile(plan.raster_png_path):
        rxmin, rymin, rxmax, rymax = plan.bounds
        c.drawImage(
            plan.raster_png_path,
            off_x + rxmin * scale,
            off_y + rymin * scale,
            width=max(1.0, rxmax - rxmin) * scale,
            height=max(1.0, rymax - rymin) * scale,
            preserveAspectRatio=True,
        )

    hidden = set(floor.hidden_layers)
    ar_font = _ensure_arabic_font()

    if plan:
        c.setLineWidth(0.45)
        c.setStrokeColorRGB(0.28, 0.32, 0.38)
        for seg in plan.segments:
            if seg.layer in hidden or (hide_dimensions and seg.is_dimension) or _seg_in_exclusions(seg, masked_ex):
                continue
            if seg.kind == "line" and len(seg.points) == 2:
                for (ax, ay), (bx, by) in _subtract_exclusions_from_segment(seg.points[0], seg.points[1], ex_rects):
                    c.line(off_x + ax * scale, off_y + ay * scale, off_x + bx * scale, off_y + by * scale)
            elif seg.kind == "polyline" and len(seg.points) >= 2:
                if not ex_rects:
                    p = c.beginPath()
                    p.moveTo(off_x + seg.points[0][0] * scale, off_y + seg.points[0][1] * scale)
                    for px, py in seg.points[1:]:
                        p.lineTo(off_x + px * scale, off_y + py * scale)
                    c.drawPath(p, stroke=1, fill=0)
                else:
                    for i in range(len(seg.points) - 1):
                        for (ax, ay), (bx, by) in _subtract_exclusions_from_segment(seg.points[i], seg.points[i + 1], ex_rects):
                            c.line(off_x + ax * scale, off_y + ay * scale, off_x + bx * scale, off_y + by * scale)
            elif seg.kind == "circle" and seg.center is not None:
                cx, cy = seg.center
                c.circle(off_x + cx * scale, off_y + cy * scale, seg.radius * scale, stroke=1, fill=0)
            elif seg.kind == "arc" and seg.center is not None:
                cx, cy = seg.center
                r = seg.radius * scale
                px, py = off_x + cx * scale, off_y + cy * scale
                extent = (seg.end_angle - seg.start_angle) % 360.0
                c.arc(px - r, py - r, px + r, py + r, seg.start_angle, extent)
            elif seg.kind == "text" and seg.points and seg.text:
                tx, ty = seg.points[0]
                if _point_in_masked_exclusions(tx, ty, masked_ex):
                    continue
                fsize = max(4.5, min(11.0, seg.text_height * scale * 0.85))
                c.setFillColorRGB(0.22, 0.26, 0.32)
                c.setFont(ar_font, fsize)
                c.drawString(off_x + tx * scale, off_y + ty * scale, shape_text(seg.text))

    # Opaque white knockout over every excluded area (erases partial arcs/circles/raster inside excluded zones; never draws red hatch!)
    if ex_rects:
        c.saveState()
        c.setFillColorRGB(1, 1, 1)
        for ex0, ey0, ex1, ey1 in ex_rects:
            c.rect(off_x + ex0 * scale, off_y + ey0 * scale, (ex1 - ex0) * scale, (ey1 - ey0) * scale, stroke=0, fill=1)
        c.restoreState()

    # Draw cable polylines (clipped strictly outside masked exclusions)
    for cab in floor.cables:
        if len(cab.points) < 2:
            continue
        cspec = CABLE_CATALOG.get(cab.cable_type, CABLE_CATALOG["knx"])
        r, g, b = hex_to_rgb01(cspec.color_hex)
        c.saveState()
        c.setStrokeColorRGB(r, g, b)
        c.setLineWidth(1.75 if cab.cable_type == 'knx_direct' else 1.35)
        if cspec.dash_pattern:
            c.setDash(list(cspec.dash_pattern))
        if not ex_rects:
            p = c.beginPath()
            p.moveTo(off_x + cab.points[0][0] * scale, off_y + cab.points[0][1] * scale)
            for px, py in cab.points[1:]:
                p.lineTo(off_x + px * scale, off_y + py * scale)
            c.drawPath(p, stroke=1, fill=0)
        else:
            for i in range(len(cab.points) - 1):
                for (ax, ay), (bx, by) in _subtract_exclusions_from_segment(cab.points[i], cab.points[i + 1], ex_rects):
                    c.line(off_x + ax * scale, off_y + ay * scale, off_x + bx * scale, off_y + by * scale)
        c.restoreState()

    # Draw placed devices (skip any device inside a masked ExclusionZone)
    base_sym_pt = max(3.0, min(140.0, floor.symbol_scale_world * scale))
    for dev in floor.devices:
        if _point_in_masked_exclusions(dev.x, dev.y, masked_ex):
            continue
        dx = off_x + dev.x * scale
        dy = off_y + dev.y * scale
        sz = base_sym_pt * dev.scale
        draw_symbol_reportlab(
            c,
            dev.symbol_key,
            dx,
            dy,
            sz,
            rotation_deg=dev.rotation,
            assets_dir=floor_assets_dir_holder.get("dir", ""),
            prefer_assets=floor_assets_dir_holder.get("prefer", True),
        )
        if dev.tag_note:
            c.setFillColorRGB(0.1, 0.1, 0.15)
            c.setFont(ar_font, 5.5)
            c.drawCentredString(dx, dy + sz * 0.65, shape_text(dev.tag_note))

    # Draw bilingual callouts (skip any callout inside a masked ExclusionZone)
    for note in floor.callouts:
        if _point_in_masked_exclusions(note.x, note.y, masked_ex):
            continue
        nx = off_x + note.x * scale
        ny = off_y + note.y * scale
        nr, ng, nb = hex_to_rgb01(note.color_hex)
        c.saveState()
        c.setStrokeColorRGB(nr, ng, nb)
        c.setFillColorRGB(nr, ng, nb)
        if note.target_x is not None and note.target_y is not None and not _point_in_masked_exclusions(note.target_x, note.target_y, masked_ex):
            tx = off_x + note.target_x * scale
            ty = off_y + note.target_y * scale
            c.setLineWidth(0.8)
            c.line(nx, ny, tx, ty)
            c.circle(tx, ty, 1.8, stroke=0, fill=1)
        f_pt = max(4.0, min(28.0, note.font_size * scale))
        c.setFont(ar_font, f_pt)
        c.translate(nx, ny)
        if note.rotation:
            c.rotate(note.rotation)
        c.drawString(2, 2, shape_text(note.text))
        c.restoreState()

    c.restoreState()
    return scale, off_x, off_y


# Small module-level carrier for current export's asset preferences
floor_assets_dir_holder: Dict[str, object] = {"dir": "", "prefer": True}


def _draw_sidebar(
    c: rl_canvas.Canvas,
    floor: FloorSheet,
    meta: ProjectMetadata,
    sx: float,
    sy: float,
    sw: float,
    sh: float,
) -> None:
    """Draw right engineering sidebar: Logo, Device Legend, Cable Legend, Arabic General Notes, Title Block."""
    ar_font = _ensure_arabic_font()

    # Outer border
    c.setStrokeColorRGB(0.15, 0.18, 0.24)
    c.setLineWidth(1.0)
    c.rect(sx, sy, sw, sh, stroke=1, fill=0)

    cursor_y = sy + sh

    # 1. Header / Brand Logo Banner
    logo_h = 46.0
    cursor_y -= logo_h
    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.rect(sx, cursor_y, sw, logo_h, stroke=1, fill=1)
    if meta.logo_path and os.path.isfile(meta.logo_path):
        try:
            c.drawImage(
                meta.logo_path,
                sx + 8,
                cursor_y + 5,
                width=sw - 16,
                height=logo_h - 10,
                preserveAspectRatio=True,
                mask="auto",
            )
        except Exception:
            _draw_brand_text(c, meta.company_name, sx, cursor_y, sw, logo_h)
    else:
        _draw_brand_text(c, meta.company_name, sx, cursor_y, sw, logo_h)

    # 2. Title Block (anchored at bottom)
    tb_h = 112.0
    tb_y = sy
    _draw_title_block(c, floor, meta, sx, tb_y, sw, tb_h, ar_font)

    # 3. General Notes (anchored above title block)
    notes = compute_auto_notes(floor)
    notes_h = max(86.0, min(145.0, 22.0 + len(notes) * 19.0))
    notes_y = tb_y + tb_h
    c.setStrokeColorRGB(0.15, 0.18, 0.24)
    c.setFillColorRGB(0.95, 0.96, 0.98)
    c.rect(sx, notes_y + notes_h - 18, sw, 18, stroke=1, fill=1)
    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.setFont(ar_font, 8.5)
    c.drawCentredString(sx + sw * 0.5, notes_y + notes_h - 12.5, shape_text("تعليقات عامة / General Notes"))
    c.rect(sx, notes_y, sw, notes_h - 18, stroke=1, fill=0)

    ny = notes_y + notes_h - 28
    c.setFont(ar_font, 6.8)
    c.setFillColorRGB(0.1, 0.12, 0.18)
    for idx, note_line in enumerate(notes, 1):
        wrapped = _wrap_text(f"{idx}- {note_line}", ar_font, 6.8, sw - 12)
        for wl in wrapped:
            if ny < notes_y + 5:
                break
            c.drawRightString(sx + sw - 6, ny, shape_text(wl))
            ny -= 9.5
        ny -= 2.0

    # 4. Cable Legend (anchored above General Notes)
    used_cables = []
    for cab in floor.cables:
        if cab.cable_type not in used_cables:
            used_cables.append(cab.cable_type)
    if not used_cables:
        used_cables = ["knx", "knx_aux", "knx_direct", "cat6", "speaker", "power"]
    cable_h = 20.0 + len(used_cables) * 16.0
    cable_y = notes_y + notes_h
    c.setFillColorRGB(0.95, 0.96, 0.98)
    c.rect(sx, cable_y + cable_h - 18, sw, 18, stroke=1, fill=1)
    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.setFont("Helvetica-Bold", 8.0)
    c.drawString(sx + 6, cable_y + cable_h - 12.5, "Cable")
    c.drawString(sx + 56, cable_y + cable_h - 12.5, "Description")
    c.rect(sx, cable_y, sw, cable_h - 18, stroke=1, fill=0)

    cy = cable_y + cable_h - 28
    for ckey in used_cables:
        cspec = CABLE_CATALOG[ckey]
        r, g, b = hex_to_rgb01(cspec.color_hex)
        c.saveState()
        c.setStrokeColorRGB(r, g, b)
        c.setLineWidth(1.8)
        if cspec.dash_pattern:
            c.setDash(list(cspec.dash_pattern))
        c.line(sx + 8, cy + 2, sx + 48, cy + 2)
        c.restoreState()
        c.setFillColorRGB(0.1, 0.12, 0.18)
        c.setFont(ar_font, 7.2)
        c.drawString(sx + 56, cy - 1, shape_text(cspec.label_ar))
        cy -= 15.5

    # 5. Device Legend (fills remaining middle space between Logo and Cable Legend)
    dev_y = cable_y + cable_h
    dev_h = max(40.0, cursor_y - dev_y)
    c.setFillColorRGB(0.95, 0.96, 0.98)
    c.rect(sx, dev_y + dev_h - 18, sw, 18, stroke=1, fill=1)
    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.setFont("Helvetica-Bold", 8.0)
    c.drawString(sx + 6, dev_y + dev_h - 12.5, "Device")
    c.drawString(sx + 48, dev_y + dev_h - 12.5, "Description & Qty")
    c.rect(sx, dev_y, sw, dev_h - 18, stroke=1, fill=0)

    # Count placed devices by symbol_key on this floor (ignoring any inside masked ExclusionZones)
    masked_ex_sb = [ez for ez in floor.exclusions if ez.mask_in_pdf]
    counts: Dict[str, Tuple[int, str, str]] = {}
    for d in floor.devices:
        if _point_in_masked_exclusions(d.x, d.y, masked_ex_sb):
            continue
        prev = counts.get(d.symbol_key)
        if prev:
            counts[d.symbol_key] = (prev[0] + 1, prev[1], prev[2])
        else:
            spec = SYMBOL_CATALOG.get(d.symbol_key, SYMBOL_CATALOG["generic_device"])
            counts[d.symbol_key] = (1, d.label or spec.display_name, d.model_number or spec.default_model)

    if not counts:
        # Show standard legend preview if floor has no devices yet
        for key in ("screen_8in", "screen_4in", "pushbutton_4g", "curtain_motor", "ir_ac_tx", "intercom", "ha_panel"):
            spec = SYMBOL_CATALOG[key]
            counts[key] = (0, spec.display_name, spec.default_model)

    row_h = min(24.0, max(15.0, (dev_h - 24.0) / max(1, len(counts))))
    ry = dev_y + dev_h - 18.0 - row_h * 0.5
    sym_sz = min(14.0, row_h * 0.65)
    for skey, (qty, label, model) in counts.items():
        if ry - row_h * 0.4 < dev_y + 2:
            break
        draw_symbol_reportlab(
            c,
            skey,
            sx + 24,
            ry,
            sym_sz,
            assets_dir=meta.assets_dir,
            prefer_assets=meta.prefer_asset_icons,
        )
        c.setFillColorRGB(0.08, 0.10, 0.15)
        c.setFont("Helvetica-Bold", 6.8)
        qty_suffix = f"  [x{qty}]" if qty > 0 else ""
        c.drawString(sx + 48, ry + 2.0, f"{label[:34]}{qty_suffix}")
        c.setFillColorRGB(0.35, 0.40, 0.48)
        c.setFont("Helvetica", 6.0)
        c.drawString(sx + 48, ry - 6.0, f"({model})")
        # Subtle divider
        c.setStrokeColorRGB(0.86, 0.88, 0.92)
        c.setLineWidth(0.35)
        c.line(sx + 2, ry - row_h * 0.5, sx + sw - 2, ry - row_h * 0.5)
        ry -= row_h


def _draw_brand_text(c, company_name: str, sx: float, y: float, sw: float, h: float) -> None:
    c.setFillColorRGB(0.922, 0.384, 0.180)  # Arc Atomica Orange (#EB622E)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(sx + sw * 0.5, y + h * 0.46, company_name or "Arc")
    c.setFillColorRGB(0.973, 0.969, 0.957)  # Warm White (#F8F7F4)
    c.setFont("Helvetica", 7.0)
    c.drawCentredString(sx + sw * 0.5, y + h * 0.18, "SMART AUTOMATION ENGINEERING")


def _draw_title_block(c, floor: FloorSheet, meta: ProjectMetadata, sx: float, sy: float, sw: float, sh: float, ar_font: str) -> None:
    c.setStrokeColorRGB(0.15, 0.18, 0.24)
    c.setLineWidth(0.8)
    c.rect(sx, sy, sw, sh, stroke=1, fill=0)

    row_h = sh / 4.0
    for i in range(1, 4):
        c.line(sx, sy + i * row_h, sx + sw, sy + i * row_h)

    # Row 4 (top): PROJECT
    y4 = sy + 3 * row_h
    c.setFont("Helvetica-Bold", 6.5)
    c.setFillColorRGB(0.35, 0.40, 0.48)
    c.drawString(sx + 5, y4 + row_h - 9, "PROJECT:")
    c.setFont(ar_font, 8.8)
    c.setFillColorRGB(0.05, 0.08, 0.14)
    c.drawString(sx + 5, y4 + 6, shape_text(meta.project_name or "Smart Villa Automation"))

    # Row 3: DRG. TITLE
    y3 = sy + 2 * row_h
    c.setFont("Helvetica-Bold", 6.5)
    c.setFillColorRGB(0.35, 0.40, 0.48)
    c.drawString(sx + 5, y3 + row_h - 9, "DRG. TITLE:")
    c.setFont(ar_font, 8.2)
    c.setFillColorRGB(0.05, 0.08, 0.14)
    c.drawString(sx + 5, y3 + 6, shape_text(floor.drawing_title or f"{floor.name} - Automation System"))

    # Row 2: Project Manager | DATE
    y2 = sy + row_h
    mid_x = sx + sw * 0.62
    c.line(mid_x, y2, mid_x, y2 + row_h)
    c.setFont("Helvetica-Bold", 6.2)
    c.setFillColorRGB(0.35, 0.40, 0.48)
    c.drawString(sx + 5, y2 + row_h - 9, "PROJECT MANAGER:")
    c.drawString(mid_x + 5, y2 + row_h - 9, "DATE:")
    c.setFont(ar_font, 7.6)
    c.setFillColorRGB(0.05, 0.08, 0.14)
    c.drawString(sx + 5, y2 + 6, shape_text(meta.project_manager))
    date_val = meta.date_str or datetime.now().strftime("%d-%m-%Y")
    c.drawString(mid_x + 5, y2 + 6, date_val)

    # Row 1 (bottom): DRAWN BY | QUOTATION #
    y1 = sy
    c.line(mid_x, y1, mid_x, y1 + row_h)
    c.setFont("Helvetica-Bold", 6.2)
    c.setFillColorRGB(0.35, 0.40, 0.48)
    c.drawString(sx + 5, y1 + row_h - 9, "DRAWN BY:")
    c.drawString(mid_x + 5, y1 + row_h - 9, "QUOTATION #:")
    c.setFont(ar_font, 7.6)
    c.setFillColorRGB(0.05, 0.08, 0.14)
    c.drawString(sx + 5, y1 + 6, shape_text(meta.drawn_by))
    c.drawString(mid_x + 5, y1 + 6, meta.quotation_number or "-")


def export_floors_to_pdf(
    output_pdf_path: str,
    floors_and_plans: List[Tuple[FloorSheet, Optional[LoadedPlan]]],
    meta: ProjectMetadata,
    page_size_name: str = "A3",
    hide_dimensions: bool = False,
) -> str:
    """Export one or multiple FloorSheets into a crisp vector PDF."""
    pagesize = landscape(A3) if page_size_name.upper() == "A3" else landscape(A4)
    pw, ph = pagesize
    margin = 16.0
    gap = 8.0
    sidebar_w = max(195.0, pw * 0.255)
    vp_w = pw - 2 * margin - sidebar_w - gap
    vp_h = ph - 2 * margin

    floor_assets_dir_holder["dir"] = meta.assets_dir
    floor_assets_dir_holder["prefer"] = meta.prefer_asset_icons

    c = rl_canvas.Canvas(output_pdf_path, pagesize=pagesize)
    c.setTitle(f"{meta.project_name or 'Arc'} - Automation Drawings")

    for idx, (floor, plan) in enumerate(floors_and_plans):
        if idx > 0:
            c.showPage()

        # Outer sheet border & viewport box
        c.setStrokeColorRGB(0.15, 0.18, 0.24)
        c.setLineWidth(1.2)
        c.rect(margin, margin, vp_w, vp_h, stroke=1, fill=0)

        # Render floor plan + devices + cables + callouts
        _draw_plan_vectors(c, plan, floor, margin, margin, vp_w, vp_h, hide_dimensions=hide_dimensions)

        # Render right sidebar
        _draw_sidebar(c, floor, meta, margin + vp_w + gap, margin, sidebar_w, vp_h)

    c.save()
    return output_pdf_path
