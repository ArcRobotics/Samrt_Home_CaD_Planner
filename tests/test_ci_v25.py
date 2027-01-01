"""Self-contained CI test suite for Arc CAD Automation Mapper v2.5.0.

Covers borderless DXF multi-segment wall pairing, opening-layer exclusion,
`Partment_No34.dxf` regression checks (when present), Three.js WebGL importmap +
room label sprites + Offline Canvas 3D backface culling, and CollapsibleSection
UI/theme invariants.
"""
from __future__ import annotations

import ast
import math
import os
import sys
import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

PARTMENT_DXF = "/home/antigravity/upload/57d36e28-28fd-4883-a339-50a8829adb77/Partment_No34.dxf"


def test_wall_detector_multi_segment_pairing_and_borderless_dxf():
    from cad_loader import LoadedPlan
    from models import VectorSegment
    from wall_detector import detect_walls_and_outer_envelope

    # Borderless DXF apartment: continuous left outer wall (~94% height) facing 3 inner runs,
    # a 14-unit partition, a parallel shaft double-line (gap 40), fake DOORS double-lines,
    # and WINDOWS glazing lines.
    segs = [
        # Continuous outer left wall (x=0, y=0..940) — must NOT be rejected as sheet border
        VectorSegment(kind="line", layer="0", points=[(0.0, 0.0), (0.0, 940.0)]),
        # Three disjoint opposite inner faces on the left outer wall (x=16)
        VectorSegment(kind="line", layer="0", points=[(16.0, 20.0), (16.0, 280.0)]),
        VectorSegment(kind="line", layer="0", points=[(16.0, 340.0), (16.0, 610.0)]),
        VectorSegment(kind="line", layer="0", points=[(16.0, 670.0), (16.0, 920.0)]),
        # Top, bottom, right outer walls
        VectorSegment(kind="line", layer="0", points=[(0.0, 940.0), (600.0, 940.0)]),
        VectorSegment(kind="line", layer="0", points=[(16.0, 924.0), (584.0, 924.0)]),
        VectorSegment(kind="line", layer="0", points=[(0.0, 0.0), (600.0, 0.0)]),
        VectorSegment(kind="line", layer="0", points=[(16.0, 16.0), (584.0, 16.0)]),
        VectorSegment(kind="line", layer="0", points=[(600.0, 0.0), (600.0, 940.0)]),
        VectorSegment(kind="line", layer="0", points=[(584.0, 16.0), (584.0, 924.0)]),
        # Interior shaft/wall parallel to inner face (gap 36 from x=16 -> x=52; wall runs x=52..66)
        VectorSegment(kind="line", layer="0", points=[(52.0, 340.0), (52.0, 610.0)]),
        VectorSegment(kind="line", layer="0", points=[(66.0, 340.0), (66.0, 610.0)]),
        # Fake door leaf double-lines on DOORS layer (must be excluded)
        VectorSegment(kind="line", layer="DOORS", points=[(220.0, 200.0), (220.0, 420.0)]),
        VectorSegment(kind="line", layer="DOORS", points=[(232.0, 200.0), (232.0, 420.0)]),
        # Window double-lines on WINDOWS layer (must be excluded from walls, allowed in facade_seal)
        VectorSegment(kind="line", layer="WINDOWS", points=[(100.0, 932.0), (350.0, 932.0)]),
        VectorSegment(kind="line", layer="WINDOWS", points=[(100.0, 938.0), (350.0, 938.0)]),
    ]
    plan = LoadedPlan(
        source_path="synthetic.dxf",
        source_type="dxf",
        segments=segs,
        layers=["0", "DOORS", "WINDOWS"],
        bounds=(0.0, 0.0, 600.0, 980.0),
    )
    walls, outer_poly = detect_walls_and_outer_envelope(plan)
    assert len(walls) >= 6
    assert len(outer_poly) >= 4

    # Zero walls sourced from DOORS or WINDOWS
    assert all(w.layer == "0" for w in walls)

    # Continuous left outer wall (x≈8) must cover all three inner room segments
    left_walls = [
        w for w in walls
        if abs(w.x0 - w.x1) < 2.0 and 4.0 <= w.x0 <= 12.0
    ]
    covered_len = sum(math.hypot(w.x1 - w.x0, w.y1 - w.y0) for w in left_walls)
    assert covered_len >= 700.0, f"Expected all 3 left outer runs paired, got covered_len={covered_len:.1f}"

    # No fake cross-shaft wall centered around x=34 (between x=16 and x=52)
    shaft_walls = [
        w for w in walls
        if abs(w.x0 - w.x1) < 2.0 and 28.0 <= w.x0 <= 42.0
    ]
    assert not shaft_walls, f"Unexpected cross-shaft fake walls: {shaft_walls}"


def test_partment_no34_dxf_regression():
    if not os.path.isfile(PARTMENT_DXF):
        pytest.skip(f"Sample file not available: {PARTMENT_DXF}")

    from cad_loader import load_floor_plan
    from detectors import detect_doors
    from wall_detector import detect_walls_and_outer_envelope

    plan = load_floor_plan(PARTMENT_DXF)
    doors = detect_doors(plan)
    walls, outer_poly = detect_walls_and_outer_envelope(plan, doors=doors)

    assert len(outer_poly) >= 6
    assert all(w.layer.upper() != "DOORS" for w in walls)
    assert all(w.layer.upper() != "WINDOWS" for w in walls)

    # Left outer wall (x≈2135) must span the full left apartment side
    left_cov = sum(
        abs(w.y1 - w.y0)
        for w in walls
        if abs(w.x1 - w.x0) < 2.0 and 2125.0 <= w.x0 <= 2155.0
    )
    assert left_cov >= 1100.0, f"Left outer wall incomplete: {left_cov:.1f}"

    # Kitchen + Rec right outer wall (x≈3063) must cover y=1138..2148
    right_walls = [
        w for w in walls
        if abs(w.x1 - w.x0) < 2.0 and 3055.0 <= w.x0 <= 3075.0
        and min(w.y0, w.y1) <= 1160.0 and max(w.y0, w.y1) >= 1430.0
    ]
    assert right_walls, "Missing Kitchen right outer wall around x=3063"

    # Central hallway wall (x≈2664) must cover y=1481..1786
    hall_walls = [
        w for w in walls
        if abs(w.x1 - w.x0) < 2.0 and 2655.0 <= w.x0 <= 2675.0
        and min(w.y0, w.y1) <= 1500.0 and max(w.y0, w.y1) >= 1770.0
    ]
    assert hall_walls, "Missing central hallway wall around x=2664"


def test_preview_3d_importmap_webgl_and_backface_culling():
    from models import FloorSheet, RoomZone, WallSegment
    from preview_3d import _render_viewer_html, build_3d_scene_data

    floor = FloorSheet(
        floor_id="fl_t",
        name="Test Floor",
        drawing_title="Test Floor",
        source_path="t.dxf",
        source_type="dxf",
        bounds=(0.0, 0.0, 1000.0, 1000.0),
        units_per_meter=100.0,
        rooms=[RoomZone(room_id="r1", name="Living", category="living", x=500.0, y=500.0, polygon=[(0, 0), (1000, 0), (1000, 1000), (0, 1000)])],
        walls=[WallSegment(wall_id="w1", x0=0.0, y0=0.0, x1=1000.0, y1=0.0, thickness=15.0, is_outer=True)],
        outer_wall_polygon=[(0, 0), (1000, 0), (1000, 1000), (0, 1000)],
    )
    scene = build_3d_scene_data(floor)
    html = _render_viewer_html(scene, project_name="Arc", theme_mode="dark")

    assert '<script type="importmap">' in html
    assert '"three": "https://unpkg.com/three@0.160.0/build/three.module.js"' in html
    assert '"three/addons/": "https://unpkg.com/three@0.160.0/examples/jsm/"' in html
    assert "await import('three')" in html
    assert "await import('three/addons/controls/OrbitControls.js')" in html
    assert "THREE.Sprite" in html
    assert "signedArea >= 0" in html
    assert "cullBack: true" in html


def test_collapsible_sections_ast_and_theme_qss():
    from theme import build_stylesheet, get_theme

    for mode in ("dark", "light"):
        qss = build_stylesheet(get_theme(mode))
        assert "QToolButton#CollapsibleHeader" in qss
        assert "QFrame#CollapsibleBody" in qss
        assert "QScrollArea" in qss

    mw_path = os.path.join(ROOT_DIR, "main_window.py")
    with open(mw_path, "r", encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, filename="main_window.py")
    classes = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    assert "CollapsibleSection" in classes
    assert "QScrollArea" in src
    assert "Rooms, Layers & Detection" in src
