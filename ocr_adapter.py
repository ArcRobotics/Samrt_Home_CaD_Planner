"""Hybrid OCR / Vision Room Label Adapter (v2.0.0 — Pure Data, Zero PyQt6).

Handles drawings where room labels are exploded into vector stroke polylines (e.g., `ARC-FUR-TEXT`
in R12 DXFs) or scanned raster PDFs:
  1. If dedicated text-like layers exist (`*text*`, `*anno*`, `*label*`), rasterizes ONLY those
     layers into high-contrast black-on-white images/tiles with exact world-coordinate transforms.
  2. Otherwise falls back to full-plan rasterization or the PDF raster underlay.
  3. Runs a pluggable `RoomOCRProvider` (default offline `TesseractOCRProvider`, optional
     `RapidOCRProvider`), projects word bounding boxes back to Y-up CAD world coordinates,
     and feeds hits through the standard `detectors._classify_room_text()` classifier.
"""
from __future__ import annotations
import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import List, Optional, Protocol, Sequence, Tuple

from PIL import Image, ImageDraw

from cad_loader import LoadedPlan
from models import ExclusionZone, RoomZone, new_id


@dataclass(frozen=True)
class OCRTextHit:
    text: str
    world_x: float
    world_y: float
    confidence: float = 0.8


class RoomOCRProvider(Protocol):
    """Pluggable interface for local OCR or future Vision/LLM room-label providers."""

    def is_available(self) -> bool: ...

    def recognize_image(self, image: Image.Image) -> List[Tuple[str, float, float, float, float, float]]:
        """Return list of (text, x0_px, y0_px, x1_px, y1_px, confidence_0_to_1)."""
        ...


class TesseractOCRProvider:
    """Offline local OCR provider using the `tesseract` CLI (zero API keys, standalone friendly)."""

    def __init__(self, lang: str = "eng", psm: int = 11):
        self.lang = lang
        self.psm = psm
        self._exe = shutil.which("tesseract")

    def is_available(self) -> bool:
        return bool(self._exe)

    def recognize_image(self, image: Image.Image) -> List[Tuple[str, float, float, float, float, float]]:
        if not self._exe:
            return []
        fd, tmp_png = tempfile.mkstemp(prefix="arc_ocr_", suffix=".png")
        os.close(fd)
        try:
            image.save(tmp_png)
            cmd = [
                self._exe,
                tmp_png,
                "stdout",
                "--psm",
                str(self.psm),
                "-l",
                self.lang,
                "tsv",
            ]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, creationflags=creationflags)
            if proc.returncode != 0 or not proc.stdout:
                return []
            hits: List[Tuple[str, float, float, float, float, float]] = []
            lines = proc.stdout.splitlines()
            for line in lines[1:]:
                parts = line.split("\t")
                if len(parts) < 12:
                    continue
                txt = parts[11].strip()
                if not txt or len(txt) < 2:
                    continue
                try:
                    conf_raw = float(parts[10])
                    if conf_raw < 35.0:
                        continue
                    left = float(parts[6])
                    top = float(parts[7])
                    w = float(parts[8])
                    h = float(parts[9])
                except ValueError:
                    continue
                hits.append((txt, left, top, left + w, top + h, max(0.0, min(1.0, conf_raw / 100.0))))
            return hits
        except Exception:
            return []
        finally:
            try:
                os.remove(tmp_png)
            except OSError:
                pass


class RapidOCRProvider:
    """Optional offline ONNX OCR provider if `rapidocr-onnxruntime` is installed."""

    def __init__(self):
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore
            self._engine = RapidOCR()
        except Exception:
            self._engine = None

    def is_available(self) -> bool:
        return self._engine is not None

    def recognize_image(self, image: Image.Image) -> List[Tuple[str, float, float, float, float, float]]:
        if self._engine is None:
            return []
        try:
            import numpy as np  # type: ignore
            res, _ = self._engine(np.array(image))
            hits: List[Tuple[str, float, float, float, float, float]] = []
            for box, text, score in (res or []):
                xs = [pt[0] for pt in box]
                ys = [pt[1] for pt in box]
                hits.append((str(text).strip(), min(xs), min(ys), max(xs), max(ys), float(score)))
            return hits
        except Exception:
            return []


def default_ocr_provider() -> RoomOCRProvider:
    """Return best available offline OCR provider (RapidOCR -> Tesseract)."""
    rapid = RapidOCRProvider()
    if rapid.is_available():
        return rapid
    return TesseractOCRProvider()


def find_text_like_layers(layers: Sequence[str]) -> List[str]:
    """Identify CAD layers likely holding exploded stroke-rendered room labels (e.g. `ARC-FUR-TEXT`)."""
    tokens = ("text", "txt", "anno", "label", "room", "name")
    return [lyr for lyr in layers if any(tok in (lyr or "").lower() for tok in tokens)]


def render_plan_tiles(
    plan: LoadedPlan,
    layers_subset: Optional[Sequence[str]] = None,
    max_dim_px: int = 2400,
    stroke_width_px: int = 2,
) -> List[Tuple[Image.Image, float, float, float, float]]:
    """Render selected CAD layers (or full plan) into high-contrast black-on-white image(s).

    Returns list of `(pil_image, world_x0, world_y0, world_x1, world_y1)` in Y-up world coords.
    """
    layer_filter = set(layers_subset) if layers_subset else None
    segs = [
        s for s in plan.segments
        if (not s.is_dimension)
        and s.kind in ("line", "polyline", "arc", "circle")
        and (layer_filter is None or s.layer in layer_filter)
    ]
    if not segs:
        return []

    xs: List[float] = []
    ys: List[float] = []
    for s in segs:
        for px, py in (s.points or ()):
            xs.append(px)
            ys.append(py)
        if s.center is not None:
            cx, cy = s.center
            r = abs(s.radius)
            xs.extend([cx - r, cx + r])
            ys.extend([cy - r, cy + r])
    if not xs or not ys:
        return []

    wx0, wx1 = min(xs), max(xs)
    wy0, wy1 = min(ys), max(ys)
    ww = max(1e-3, wx1 - wx0)
    wh = max(1e-3, wy1 - wy0)

    # Pad slightly so edge strokes aren't clipped
    pad_x = ww * 0.03
    pad_y = wh * 0.03
    wx0 -= pad_x
    wx1 += pad_x
    wy0 -= pad_y
    wy1 += pad_y
    ww = wx1 - wx0
    wh = wy1 - wy0

    scale = max_dim_px / max(ww, wh)
    img_w = max(256, int(round(ww * scale)))
    img_h = max(256, int(round(wh * scale)))

    # Tile large wide drawings horizontally/vertically if very sparse text would be tiny
    tile_specs: List[Tuple[float, float, float, float]] = [(wx0, wy0, wx1, wy1)]
    if img_w >= 2000 and ww / max(wh, 1.0) >= 1.5:
        mid_x = 0.5 * (wx0 + wx1)
        overlap = ww * 0.08
        tile_specs.append((wx0, wy0, mid_x + overlap, wy1))
        tile_specs.append((mid_x - overlap, wy0, wx1, wy1))

    out: List[Tuple[Image.Image, float, float, float, float]] = []
    for tx0, ty0, tx1, ty1 in tile_specs:
        tw = max(1e-3, tx1 - tx0)
        th = max(1e-3, ty1 - ty0)
        tsc = max_dim_px / max(tw, th)
        pw = max(256, min(max_dim_px, int(round(tw * tsc))))
        ph = max(256, min(max_dim_px, int(round(th * tsc))))
        img = Image.new("L", (pw, ph), 255)
        draw = ImageDraw.Draw(img)

        def _to_px(x: float, y: float) -> Tuple[float, float]:
            return ((x - tx0) * tsc, (ty1 - y) * tsc)

        for s in segs:
            if s.kind == "line" and len(s.points) == 2:
                draw.line([_to_px(*s.points[0]), _to_px(*s.points[1])], fill=0, width=stroke_width_px)
            elif s.kind == "polyline" and len(s.points) >= 2:
                px_pts = [_to_px(px, py) for px, py in s.points]
                draw.line(px_pts, fill=0, width=stroke_width_px)
            elif s.kind == "circle" and s.center is not None and s.radius > 0:
                cx, cy = _to_px(*s.center)
                rp = s.radius * tsc
                if rp >= 1.0:
                    draw.ellipse((cx - rp, cy - rp, cx + rp, cy + rp), outline=0, width=stroke_width_px)
            elif s.kind == "arc" and s.center is not None and s.radius > 0:
                cx, cy = s.center
                r = s.radius
                sweep = (s.end_angle - s.start_angle) % 360.0
                steps = max(6, int(sweep / 12.0))
                arc_pts = []
                for k in range(steps + 1):
                    ang = math.radians(s.start_angle + sweep * (k / steps))
                    arc_pts.append(_to_px(cx + r * math.cos(ang), cy + r * math.sin(ang)))
                if len(arc_pts) >= 2:
                    draw.line(arc_pts, fill=0, width=stroke_width_px)

        out.append((img, tx0, ty0, tx1, ty1))
    return out


def recognize_rooms_ocr(
    plan: LoadedPlan,
    exclusions: Optional[List[ExclusionZone]] = None,
    provider: Optional[RoomOCRProvider] = None,
) -> Tuple[List[RoomZone], int]:
    """Run targeted OCR over stroke-rendered text layers (or raster fallback) to recover room labels.

    Returns `(detected_rooms, total_raw_ocr_hits)`.
    """
    from detectors import _classify_room_text, _point_in_exclusions

    prov = provider or default_ocr_provider()
    if not prov.is_available():
        return ([], 0)

    text_layers = find_text_like_layers(plan.layers)
    tiles: List[Tuple[Image.Image, float, float, float, float]] = []
    if text_layers:
        tiles = render_plan_tiles(plan, layers_subset=text_layers, max_dim_px=2400, stroke_width_px=2)
    if not tiles and plan.raster_png_path and os.path.isfile(plan.raster_png_path):
        try:
            img = Image.open(plan.raster_png_path).convert("L")
            tiles = [(img, *plan.bounds)]
        except Exception:
            tiles = []
    if not tiles:
        return ([], 0)

    raw_hits: List[OCRTextHit] = []
    for img, wx0, wy0, wx1, wy1 in tiles:
        iw, ih = max(1, img.width), max(1, img.height)
        ww, wh = wx1 - wx0, wy1 - wy0
        for txt, x0_px, y0_px, x1_px, y1_px, conf in prov.recognize_image(img):
            cx_px = 0.5 * (x0_px + x1_px)
            cy_px = 0.5 * (y0_px + y1_px)
            wx = wx0 + (cx_px / iw) * ww
            wy = wy1 - (cy_px / ih) * wh
            if _point_in_exclusions(wx, wy, exclusions):
                continue
            raw_hits.append(OCRTextHit(text=txt, world_x=wx, world_y=wy, confidence=conf))

    # Merge horizontally adjacent OCR words on the same baseline
    xmin, ymin, xmax, ymax = plan.bounds
    span = max(xmax - xmin, ymax - ymin, 1.0)
    used = [False] * len(raw_hits)
    rooms: List[RoomZone] = []
    dedup_r = span * 0.025
    box_half = span * 0.04

    for i, h0 in enumerate(raw_hits):
        if used[i]:
            continue
        if re.fullmatch(r"[\d.,\-+/xX×]+", h0.text.strip()):
            used[i] = True
            continue
        grp = [h0]
        used[i] = True
        for j in range(i + 1, len(raw_hits)):
            if used[j]:
                continue
            hj = raw_hits[j]
            if abs(hj.world_y - h0.world_y) <= span * 0.012 and abs(hj.world_x - h0.world_x) <= span * 0.045:
                grp.append(hj)
                used[j] = True
        grp.sort(key=lambda g: g.world_x)
        combined = re.sub(r"\s+", " ", " ".join(g.text for g in grp)).strip()
        cat = _classify_room_text(combined)
        if not cat:
            continue
        ax = sum(g.world_x for g in grp) / len(grp)
        ay = sum(g.world_y for g in grp) / len(grp)
        avg_conf = sum(g.confidence for g in grp) / len(grp)
        if any(math.hypot(ax - r.x, ay - r.y) < dedup_r and r.category == cat for r in rooms):
            continue
        rooms.append(
            RoomZone(
                room_id=new_id("rm"),
                name=combined.upper() if combined.isascii() else combined,
                category=cat,
                x=ax,
                y=ay,
                bbox=(ax - box_half, ay - box_half * 0.6, ax + box_half, ay + box_half * 0.6),
                confidence=round(avg_conf, 2),
                source="auto",
            )
        )

    # Disambiguate duplicate names
    counts: dict[str, int] = {}
    for r in rooms:
        counts[r.name] = counts.get(r.name, 0) + 1
    seen: dict[str, int] = {}
    for r in rooms:
        if counts[r.name] > 1:
            seen[r.name] = seen.get(r.name, 0) + 1
            r.name = f"{r.name} {seen[r.name]}"

    return (rooms, len(raw_hits))
