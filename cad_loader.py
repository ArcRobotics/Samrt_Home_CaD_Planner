"""Unified floor plan loader supporting .dwg (via ODA File Converter), .dxf (ezdxf), and .pdf (vector + high-DPI raster fallback)."""
from __future__ import annotations
import os
import glob
import math
import shutil
import tempfile
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from models import VectorSegment


@dataclass
class LoadedPlan:
    """In-memory vector & optional raster representation of a floor plan (Y-up world coordinates)."""
    source_path: str
    source_type: str  # "dwg", "dxf", "pdf"
    segments: List[VectorSegment] = field(default_factory=list)
    layers: List[str] = field(default_factory=list)
    bounds: Tuple[float, float, float, float] = (0.0, 0.0, 1000.0, 800.0)
    raster_png_path: Optional[str] = None  # optional fallback underlay for scanned PDFs
    dxf_door_hints: List[Tuple[float, float, float, str]] = field(default_factory=list)  # (x, y, radius, layer)
    pdf_page_count: int = 1
    insunits: int = 0
    dimension_segment_count: int = 0
    warnings: List[str] = field(default_factory=list)


def find_oda_converter(custom_path: str = "") -> Optional[str]:
    """Locate ODAFileConverter executable on Windows / Linux / macOS."""
    if custom_path and os.path.isfile(custom_path):
        return custom_path

    env_path = os.environ.get("ODA_FILE_CONVERTER", "")
    if env_path and os.path.isfile(env_path):
        return env_path

    candidates = [
        shutil.which("ODAFileConverter"),
        shutil.which("ODAFileConverter.exe"),
    ]
    # Standard Windows install paths
    for root in (r"C:\Program Files\ODA", r"C:\Program Files (x86)\ODA"):
        if os.path.isdir(root):
            candidates.extend(glob.glob(os.path.join(root, "**", "ODAFileConverter.exe"), recursive=True))

    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def convert_dwg_to_dxf(dwg_path: str, oda_path: str = "", dxf_version: str = "ACAD2018") -> str:
    """Silently convert a .dwg file to a temporary .dxf file using ODA File Converter CLI."""
    exe = find_oda_converter(oda_path)
    if not exe:
        raise FileNotFoundError(
            "ODA File Converter not found. Install the free ODA File Converter or set its path in Settings, "
            "or load a .dxf / .pdf floor plan directly."
        )

    in_dir = tempfile.mkdtemp(prefix="ng_dwg_in_")
    out_dir = tempfile.mkdtemp(prefix="ng_dxf_out_")
    base_name = os.path.basename(dwg_path)
    stem = os.path.splitext(base_name)[0]
    shutil.copy2(dwg_path, os.path.join(in_dir, base_name))

    # ODA CLI syntax: ODAFileConverter <InputDir> <OutputDir> <OutVer> <OutType> <Recurse> <Audit> [Filter]
    cmd = [exe, in_dir, out_dir, dxf_version, "DXF", "0", "1", base_name]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, creationflags=creationflags)

    out_dxf = os.path.join(out_dir, f"{stem}.dxf")
    if not os.path.isfile(out_dxf):
        dxf_files = glob.glob(os.path.join(out_dir, "*.dxf"))
        if dxf_files:
            out_dxf = dxf_files[0]
        else:
            raise RuntimeError(f"ODA conversion failed (rc={proc.returncode}): {proc.stderr or proc.stdout}")
    return out_dxf


def _compute_bounds(segments: List[VectorSegment]) -> Tuple[float, float, float, float]:
    xs: List[float] = []
    ys: List[float] = []
    for s in segments:
        if s.points:
            for x, y in s.points:
                if math.isfinite(x) and math.isfinite(y):
                    xs.append(x)
                    ys.append(y)
        elif s.center is not None:
            cx, cy = s.center
            if math.isfinite(cx) and math.isfinite(cy):
                r = abs(s.radius)
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
    if not xs or not ys:
        return (0.0, 0.0, 1000.0, 800.0)
    # Trim extreme 0.2% outlier coordinates (common in messy AutoCAD drawings with stray origin points)
    if len(xs) > 200:
        xs_s = sorted(xs)
        ys_s = sorted(ys)
        lo = int(len(xs_s) * 0.002)
        hi = max(lo + 1, int(len(xs_s) * 0.998) - 1)
        xmin, xmax = xs_s[lo], xs_s[hi]
        ymin, ymax = ys_s[lo], ys_s[hi]
    else:
        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
    pad_x = max(1.0, (xmax - xmin) * 0.03)
    pad_y = max(1.0, (ymax - ymin) * 0.03)
    return (xmin - pad_x, ymin - pad_y, xmax + pad_x, ymax + pad_y)


def _strip_mtext_codes(raw: str) -> str:
    import re
    txt = raw.replace(r"\P", "\n").replace(r"\~", " ")
    txt = re.sub(r"\\[A-Za-z][^;]*;", "", txt)
    txt = txt.replace("{", "").replace("}", "")
    return txt.strip()


def load_dxf_plan(dxf_path: str, original_path: Optional[str] = None, source_type: str = "dxf") -> LoadedPlan:
    """Parse a DXF file via ezdxf into crisp vector primitives, expanding block INSERTs."""
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError("ezdxf is required for DXF/DWG loading. Install via: pip install ezdxf") from exc

    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    segments: List[VectorSegment] = []
    layers_set = set()
    door_hints: List[Tuple[float, float, float, str]] = []

    insunits = int(doc.header.get("$INSUNITS", 0) or 0)

    def _collect_entity(e, depth: int = 0, parent_is_dim: bool = False) -> None:
        if depth > 4:
            return
        etype = e.dxftype()
        layer = str(getattr(e.dxf, "layer", "0") or "0")
        layers_set.add(layer)
        is_dim = parent_is_dim or (etype == "DIMENSION") or ("dim" in layer.lower())

        if etype == "DIMENSION":
            try:
                for ve in e.virtual_entities():
                    _collect_entity(ve, depth + 1, parent_is_dim=True)
            except Exception:
                pass
            return

        if etype == "INSERT":
            bname_raw = str(getattr(e.dxf, "name", "") or "")
            bname = bname_raw.lower()
            block_is_dim = is_dim or bname_raw.startswith("*D") or bname_raw.startswith("*d") or ("dim" in bname)
            is_door_block = (not block_is_dim) and any(k in bname for k in ("door", "dr-", "_dr", "swing", "باب")) and not any(
                ex in bname for ex in ("lock", "legend", "title", "symbol", "sensor", "frame_tag")
            )
            seg_start = len(segments)
            try:
                for ve in e.virtual_entities():
                    _collect_entity(ve, depth + 1, parent_is_dim=block_is_dim)
            except Exception:
                pass
            # Only record a block-level door hint if the expanded block actually contains an ARC/polyline swing
            if is_door_block:
                sub = segments[seg_start:]
                arcs = [s for s in sub if s.kind == "arc" and s.center is not None and s.radius > 0]
                for a in arcs:
                    sweep = (a.end_angle - a.start_angle) % 360.0
                    if 60.0 <= sweep <= 125.0:
                        door_hints.append((a.center[0], a.center[1], a.radius, layer))
            return

        raw_lw = float(getattr(e.dxf, "lineweight", 0) or 0)
        dxf_lw = max(0.0, raw_lw / 100.0) if raw_lw > 0 else 0.0

        def _bulge_to_arc(
            p1: Tuple[float, float],
            p2: Tuple[float, float],
            bulge: float,
        ) -> Optional[Tuple[Tuple[float, float], float, float, float]]:
            """Convert DXF polyline vertex bulge (code 42) into (center, radius, start_deg, end_deg)."""
            if abs(bulge) < 1e-6:
                return None
            x1, y1 = p1
            x2, y2 = p2
            dx, dy = x2 - x1, y2 - y1
            chord = math.hypot(dx, dy)
            if chord < 1e-6:
                return None
            theta = 4.0 * math.atan(abs(bulge))  # sweep angle in (0, 2*pi)
            if theta < 1e-4 or theta >= math.pi * 1.999:
                return None
            sin_half = math.sin(theta * 0.5)
            if abs(sin_half) < 1e-6:
                return None
            radius = chord / (2.0 * sin_half)
            # Distance from chord midpoint to arc center along perpendicular
            cot_half = (1.0 - bulge * bulge) / (2.0 * bulge)
            mx, my = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
            cx = mx - 0.5 * dy * cot_half
            cy = my + 0.5 * dx * cot_half
            a1 = math.degrees(math.atan2(y1 - cy, x1 - cx)) % 360.0
            a2 = math.degrees(math.atan2(y2 - cy, x2 - cx)) % 360.0
            if bulge > 0:
                return ((cx, cy), radius, a1, a2)
            return ((cx, cy), radius, a2, a1)

        if etype == "LINE":
            s, t = e.dxf.start, e.dxf.end
            segments.append(VectorSegment(kind="line", layer=layer, points=[(float(s.x), float(s.y)), (float(t.x), float(t.y))], lineweight=dxf_lw, is_dimension=is_dim))
        elif etype == "LWPOLYLINE":
            raw_v = list(e.get_points("xyb"))
            if getattr(e, "closed", False) and len(raw_v) > 2:
                raw_v.append(raw_v[0])
            has_bulge = any(abs(float(p[2] or 0.0)) > 1e-5 for p in raw_v[:-1]) if len(raw_v) >= 2 else False
            if not has_bulge:
                pts = [(float(p[0]), float(p[1])) for p in raw_v]
                if len(pts) >= 2:
                    segments.append(VectorSegment(kind="polyline", layer=layer, points=pts, lineweight=dxf_lw, is_dimension=is_dim))
            else:
                run: List[Tuple[float, float]] = []
                for i in range(len(raw_v) - 1):
                    p1 = (float(raw_v[i][0]), float(raw_v[i][1]))
                    p2 = (float(raw_v[i + 1][0]), float(raw_v[i + 1][1]))
                    b = float(raw_v[i][2] or 0.0)
                    arc = _bulge_to_arc(p1, p2, b) if abs(b) > 1e-5 else None
                    if arc is not None:
                        if len(run) >= 2:
                            segments.append(VectorSegment(kind="polyline", layer=layer, points=run, lineweight=dxf_lw, is_dimension=is_dim))
                        run = []
                        ac, ar, sa, ea = arc
                        segments.append(VectorSegment(kind="arc", layer=layer, center=ac, radius=ar, start_angle=sa, end_angle=ea, lineweight=dxf_lw, is_dimension=is_dim))
                    else:
                        if not run:
                            run.append(p1)
                        run.append(p2)
                if len(run) >= 2:
                    segments.append(VectorSegment(kind="polyline", layer=layer, points=run, lineweight=dxf_lw, is_dimension=is_dim))
        elif etype == "POLYLINE":
            verts = list(e.vertices)
            raw_v = [
                (float(v.dxf.location.x), float(v.dxf.location.y), float(getattr(v.dxf, "bulge", 0.0) or 0.0))
                for v in verts
            ]
            if getattr(e, "is_closed", False) and len(raw_v) > 2:
                raw_v.append(raw_v[0])
            has_bulge = any(abs(v[2]) > 1e-5 for v in raw_v[:-1]) if len(raw_v) >= 2 else False
            if not has_bulge:
                pts = [(v[0], v[1]) for v in raw_v]
                if len(pts) >= 2:
                    segments.append(VectorSegment(kind="polyline", layer=layer, points=pts, lineweight=dxf_lw, is_dimension=is_dim))
            else:
                run = []
                for i in range(len(raw_v) - 1):
                    p1 = (raw_v[i][0], raw_v[i][1])
                    p2 = (raw_v[i + 1][0], raw_v[i + 1][1])
                    b = raw_v[i][2]
                    arc = _bulge_to_arc(p1, p2, b) if abs(b) > 1e-5 else None
                    if arc is not None:
                        if len(run) >= 2:
                            segments.append(VectorSegment(kind="polyline", layer=layer, points=run, lineweight=dxf_lw, is_dimension=is_dim))
                        run = []
                        ac, ar, sa, ea = arc
                        segments.append(VectorSegment(kind="arc", layer=layer, center=ac, radius=ar, start_angle=sa, end_angle=ea, lineweight=dxf_lw, is_dimension=is_dim))
                    else:
                        if not run:
                            run.append(p1)
                        run.append(p2)
                if len(run) >= 2:
                    segments.append(VectorSegment(kind="polyline", layer=layer, points=run, lineweight=dxf_lw, is_dimension=is_dim))
        elif etype == "ARC":
            c = e.dxf.center
            segments.append(
                VectorSegment(
                    kind="arc",
                    layer=layer,
                    center=(float(c.x), float(c.y)),
                    radius=float(e.dxf.radius),
                    start_angle=float(e.dxf.start_angle),
                    end_angle=float(e.dxf.end_angle),
                    lineweight=dxf_lw,
                    is_dimension=is_dim,
                )
            )
        elif etype == "CIRCLE":
            c = e.dxf.center
            segments.append(
                VectorSegment(
                    kind="circle",
                    layer=layer,
                    center=(float(c.x), float(c.y)),
                    radius=float(e.dxf.radius),
                    lineweight=dxf_lw,
                    is_dimension=is_dim,
                )
            )
        elif etype == "SPLINE":
            try:
                pts = [(float(p.x), float(p.y)) for p in e.flattening(distance=1.0)]
                if len(pts) >= 2:
                    segments.append(VectorSegment(kind="polyline", layer=layer, points=pts))
            except Exception:
                pass
        elif etype == "TEXT":
            txt = str(getattr(e.dxf, "text", "") or "").strip()
            if txt:
                ins = e.dxf.insert
                segments.append(
                    VectorSegment(
                        kind="text",
                        layer=layer,
                        points=[(float(ins.x), float(ins.y))],
                        text=txt,
                        text_height=float(getattr(e.dxf, "height", 10.0) or 10.0),
                        rotation=float(getattr(e.dxf, "rotation", 0.0) or 0.0),
                        is_dimension=is_dim,
                    )
                )
        elif etype == "MTEXT":
            try:
                txt = e.plain_text().strip()
            except Exception:
                txt = _strip_mtext_codes(str(getattr(e, "text", "") or ""))
            if txt:
                ins = e.dxf.insert
                segments.append(
                    VectorSegment(
                        kind="text",
                        layer=layer,
                        points=[(float(ins.x), float(ins.y))],
                        text=txt,
                        text_height=float(getattr(e.dxf, "char_height", 10.0) or 10.0),
                        rotation=float(getattr(e.dxf, "rotation", 0.0) or 0.0),
                        is_dimension=is_dim,
                    )
                )

    for entity in msp:
        _collect_entity(entity, 0)

    bounds = _compute_bounds(segments)
    return LoadedPlan(
        source_path=original_path or dxf_path,
        source_type=source_type,
        segments=segments,
        layers=sorted(layers_set),
        bounds=bounds,
        dxf_door_hints=door_hints,
        insunits=insunits,
    )


def load_pdf_plan(pdf_path: str, page_index: int = 0, render_raster_fallback: bool = True) -> LoadedPlan:
    """Extract crisp vector lines, curves, and text from a PDF floor plan (Y-up PDF points),
    with optional high-DPI raster fallback via pypdfium2 if the PDF is scanned/rasterized."""
    import pdfplumber

    segments: List[VectorSegment] = []
    warnings: List[str] = []
    raster_png: Optional[str] = None

    with pdfplumber.open(pdf_path) as pdf:
        page_count = len(pdf.pages)
        idx = max(0, min(page_index, page_count - 1))
        page = pdf.pages[idx]
        w = float(page.width)
        h = float(page.height)

        def _pdf_col(obj) -> Tuple[int, int, int]:
            sc = obj.get("stroking_color")
            if isinstance(sc, (tuple, list)):
                if len(sc) == 3:
                    return (int(sc[0] * 255), int(sc[1] * 255), int(sc[2] * 255))
                if len(sc) == 1:
                    v = int(sc[0] * 255)
                    return (v, v, v)
            return (140, 148, 160)

        # Lines (pdfplumber y0/y1 are already Y-up from bottom-left!)
        for ln in page.lines:
            x0, y0, x1, y1 = float(ln["x0"]), float(ln["y0"]), float(ln["x1"]), float(ln["y1"])
            lw = float(ln.get("linewidth") or 0.0)
            segments.append(VectorSegment(kind="line", layer="PDF_LINES", points=[(x0, y0), (x1, y1)], color=_pdf_col(ln), lineweight=lw))

        # Rects -> 4-segment closed polylines
        for rc in page.rects:
            x0, y0, x1, y1 = float(rc["x0"]), float(rc["y0"]), float(rc["x1"]), float(rc["y1"])
            lw = float(rc.get("linewidth") or 0.0)
            segments.append(
                VectorSegment(
                    kind="polyline",
                    layer="PDF_RECTS",
                    points=[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)],
                    color=_pdf_col(rc),
                    lineweight=lw,
                )
            )

        # Curves -> polylines (preserving Y-up via h - y_top)
        for cv in page.curves:
            raw_pts = cv.get("pts") or []
            if len(raw_pts) >= 2:
                pts = [(float(px), h - float(py)) for px, py in raw_pts]
                lw = float(cv.get("linewidth") or 0.0)
                segments.append(VectorSegment(kind="polyline", layer="PDF_CURVES", points=pts, color=_pdf_col(cv), lineweight=lw))

        # Words -> text segments (Y-up)
        words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
        for wd in words:
            txt = (wd.get("text") or "").strip()
            if not txt:
                continue
            cx = (float(wd["x0"]) + float(wd["x1"])) * 0.5
            cy = h - (float(wd["top"]) + float(wd["bottom"])) * 0.5
            th = max(4.0, float(wd["bottom"]) - float(wd["top"]))
            segments.append(VectorSegment(kind="text", layer="PDF_TEXT", points=[(cx, cy)], text=txt, text_height=th))

        bounds = (0.0, 0.0, w, h)

        # If vector content is sparse (scanned PDF), render high-DPI PNG underlay
        vector_count = sum(1 for s in segments if s.kind != "text")
        if render_raster_fallback and vector_count < 40:
            try:
                import pypdfium2 as pdfium
                pdoc = pdfium.PdfDocument(pdf_path)
                bmp = pdoc[idx].render(scale=2.5)
                pil_img = bmp.to_pil()
                tmp_png = os.path.join(tempfile.gettempdir(), f"ng_pdf_underlay_{os.getpid()}_{idx}.png")
                pil_img.save(tmp_png)
                raster_png = tmp_png
                warnings.append("PDF has sparse vector geometry; high-DPI raster underlay enabled.")
            except Exception as exc:
                warnings.append(f"Raster underlay skipped: {exc}")

    layers = sorted({s.layer for s in segments}) or ["PDF_UNDERLAY"]
    return LoadedPlan(
        source_path=pdf_path,
        source_type="pdf",
        segments=segments,
        layers=layers,
        bounds=bounds,
        raster_png_path=raster_png,
        pdf_page_count=page_count,
        warnings=warnings,
    )




def tag_dimension_segments(plan: LoadedPlan) -> int:
    """Geometrically identify & flag dimension text, dimension lines, 45-deg tick marks, and extension lines.

    Works on BOTH exploded DXFs and CAD-exported PDFs so:
      1) wall_detector skips 100% of dimension lines cleanly, and
      2) the canvas 'Hide Dimensions' toggle can hide dimensions visually without affecting walls.
    """
    import re
    xmin, ymin, xmax, ymax = plan.bounds
    span = max(xmax - xmin, ymax - ymin, 1.0)

    # 1. Collect numeric dimension text anchors (e.g. '2.13', '3.83', '06.0', '50.3', '140', '2500')
    dim_texts: List[Tuple[float, float, float, float, float]] = []
    for seg in plan.segments:
        if seg.kind != "text" or not seg.points or not seg.text:
            continue
        t = seg.text.strip()
        if re.match(r"^\d+\.\d{1,2}\s*(m|cm|mm)?$", t, re.I) or re.match(r"^\d{3,4}\s*(cm|mm)?$", t, re.I):
            seg.is_dimension = True
            num_s = re.sub(r"[^\d.]", "", t)
            try:
                val = float(num_s)
            except ValueError:
                continue
            rev_s = num_s[::-1]
            try:
                rev_val = float(rev_s) if re.match(r"^\d+\.\d{1,2}$", rev_s) else val
            except ValueError:
                rev_val = val
            tx, ty = seg.points[0]
            dim_texts.append((tx, ty, max(3.5, seg.text_height), val, rev_val))

    if not dim_texts:
        plan.dimension_segment_count = sum(1 for s in plan.segments if s.is_dimension)
        return plan.dimension_segment_count

    # 2. Identify main dimension lines carrying a numeric dimension text near their interior
    #    (Guard: never flag thick structural wall strokes >= 0.65 pt when drawing has heavy wall lineweights!)
    has_heavy_lw = sum(1 for s in plan.segments if s.kind == "line" and s.lineweight >= 0.65) >= 80
    dim_line_endpoints: List[Tuple[float, float, float, float]] = []  # (epx, epy, ux, uy)
    min_dim_len = span * 0.004
    max_dim_len = span * 0.65

    for seg in plan.segments:
        if seg.is_dimension:
            continue
        if seg.kind != "line" or len(seg.points) != 2:
            continue
        if has_heavy_lw and seg.lineweight >= 0.65:
            continue
        (x0, y0), (x1, y1) = seg.points
        L = math.hypot(x1 - x0, y1 - y0)
        if not (min_dim_len <= L <= max_dim_len):
            continue
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        nx, ny = -uy, ux

        # Check if any dimension text sits right alongside this segment
        matched_dim = False
        for tx, ty, th, _val, _rval in dim_texts:
            vx, vy = tx - x0, ty - y0
            along = vx * ux + vy * uy
            if -max(th * 0.8, 4.0) <= along <= L + max(th * 0.8, 4.0):
                perp = abs(vx * nx + vy * ny)
                if perp <= max(th * 1.45, span * 0.0085):
                    matched_dim = True
                    break

        if matched_dim:
            seg.is_dimension = True
            dim_line_endpoints.append((x0, y0, ux, uy))
            dim_line_endpoints.append((x1, y1, ux, uy))

    # 3. Also flag tiny 45-deg tick marks and short perpendicular extension lines touching flagged dimension endpoints
    if dim_line_endpoints:
        # Spatial hash of dimension endpoints for O(1) lookup
        cell = max(6.0, span * 0.010)
        grid: Dict[Tuple[int, int], List[Tuple[float, float, float, float]]] = {}
        for epx, epy, ux, uy in dim_line_endpoints:
            gx, gy = int(math.floor(epx / cell)), int(math.floor(epy / cell))
            grid.setdefault((gx, gy), []).append((epx, epy, ux, uy))

        tick_max_len = span * 0.014
        ext_max_len = span * 0.055
        touch_tol = max(3.5, span * 0.0045)

        for seg in plan.segments:
            if seg.is_dimension or seg.kind != "line" or len(seg.points) != 2:
                continue
            if has_heavy_lw and seg.lineweight >= 0.65:
                continue
            (x0, y0), (x1, y1) = seg.points
            L = math.hypot(x1 - x0, y1 - y0)
            if L > ext_max_len or L < 0.5:
                continue
            mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
            ux2, uy2 = (x1 - x0) / L, (y1 - y0) / L

            # Check nearby dimension endpoints around midpoint & endpoints
            check_pts = [(mx, my), (x0, y0), (x1, y1)]
            flagged = False
            for cpx, cpy in check_pts:
                gx, gy = int(math.floor(cpx / cell)), int(math.floor(cpy / cell))
                for dx_c in (-1, 0, 1):
                    for dy_c in (-1, 0, 1):
                        for epx, epy, dux, duy in grid.get((gx + dx_c, gy + dy_c), ()):
                            if math.hypot(cpx - epx, cpy - epy) <= touch_tol:
                                dot = abs(ux2 * dux + uy2 * duy)
                                # Case A: ~45-deg tick slash crossing endpoint (dot ~ 0.707)
                                if L <= tick_max_len and 0.45 <= dot <= 0.88:
                                    flagged = True
                                    break
                                # Case B: perpendicular extension line (dot < 0.15)
                                if dot <= 0.15:
                                    flagged = True
                                    break
                        if flagged:
                            break
                    if flagged:
                        break
                if flagged:
                    break
            if flagged:
                seg.is_dimension = True

    plan.dimension_segment_count = sum(1 for s in plan.segments if s.is_dimension)
    return plan.dimension_segment_count


def load_floor_plan(path: str, oda_path: str = "", pdf_page_index: int = 0) -> LoadedPlan:
    """Dispatch loader for .dwg, .dxf, or .pdf floor plans."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".dwg":
        dxf_path = convert_dwg_to_dxf(path, oda_path=oda_path)
        plan = load_dxf_plan(dxf_path, original_path=path, source_type="dwg")
    elif ext == ".dxf":
        plan = load_dxf_plan(path, original_path=path, source_type="dxf")
    elif ext == ".pdf":
        plan = load_pdf_plan(path, page_index=pdf_page_index)
    else:
        raise ValueError(f"Unsupported floor plan format '{ext}'. Supported: .dwg, .dxf, .pdf")
    tag_dimension_segments(plan)
    return plan
