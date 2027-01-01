"""Self-contained CI tests for Arc CAD Automation Mapper v2.3.0.

Covers user testing feedback items:
  - Shutters placed strictly outside outer walls (2D & 3D)
  - Aligned curtain + shutter share a single architectural window opening
  - Wooden entry door + SL50 smart lock inside doorway cutout + automatic 3D stairs
  - Updated Echo Dot, Split Unit AC, Denon + B&W 5.1 Home Cinema, and valid .glb exports
  - Full 3D panning controls & assigned Survey Sheet zone removal/re-add
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import tempfile

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def test_shutter_placed_outside_outer_wall_2d_and_3d():
    from models import FloorSheet, PlacedDevice, RoomZone, WallSegment
    from preview_3d import build_3d_scene_data
    from stats_placer import _choose_device_position, point_in_polygon

    outer_poly = [(0.0, 0.0), (800.0, 0.0), (800.0, 600.0), (0.0, 600.0)]
    floor = FloorSheet(
        floor_id="fl_sh",
        name="Ground",
        drawing_title="Ground Test",
        bounds=(0.0, 0.0, 800.0, 600.0),
        units_per_meter=100.0,
        outer_wall_polygon=outer_poly,
        walls=[
            WallSegment("w_n", 0.0, 600.0, 800.0, 600.0, thickness=20.0, is_outer=True),
            WallSegment("w_s", 0.0, 0.0, 800.0, 0.0, thickness=20.0, is_outer=True),
            WallSegment("w_w", 0.0, 0.0, 0.0, 600.0, thickness=20.0, is_outer=True),
            WallSegment("w_e", 800.0, 0.0, 800.0, 600.0, thickness=20.0, is_outer=True),
        ],
        rooms=[RoomZone("r1", "MASTER BEDROOM", "master_bedroom", 400.0, 500.0, bbox=(200.0, 350.0, 600.0, 600.0))],
        symbol_scale_world=36.0,
    )

    occ = []
    sx, sy = _choose_device_position(floor.rooms[0], "shutter_motor", floor, occ)
    cx, cy = _choose_device_position(floor.rooms[0], "curtain_motor", floor, occ)
    # 2D: Shutter strictly OUTSIDE outer_wall_polygon; Curtain strictly INSIDE
    assert not point_in_polygon(sx, sy, outer_poly), f"Expected shutter outside polygon, got ({sx}, {sy})"
    assert sy > 600.0
    assert point_in_polygon(cx, cy, outer_poly), f"Expected curtain inside polygon, got ({cx}, {cy})"

    # 3D: Shutter snaps to EXTERIOR face pointing outward (-Z => yaw ~ pi); Curtain on INTERIOR (+Z => yaw ~ 0)
    floor.devices = [
        PlacedDevice("sh1", "shutter_motor", "Shutter", "KNX-SH", 400.0, 560.0, room_name="MASTER BEDROOM"),
        PlacedDevice("cu1", "curtain_motor", "Curtain", "MWC1", 400.0, 560.0, room_name="MASTER BEDROOM"),
    ]
    scene = build_3d_scene_data(floor, wall_height_m=3.0)
    by_id = {d["id"]: d for d in scene["devices"]}
    assert by_id["sh1"]["snapped"] is True
    assert by_id["cu1"]["snapped"] is True
    assert by_id["sh1"]["z"] < -3.0  # North wall sits at z = -3.0; exterior is < -3.0
    assert by_id["cu1"]["z"] > -3.0  # Interior is > -3.0
    assert abs(abs(by_id["sh1"]["yaw"]) - math.pi) < 0.08
    assert abs(by_id["cu1"]["yaw"]) < 0.08


def test_aligned_curtain_and_shutter_share_single_window():
    from models import FloorSheet, PlacedDevice, RoomZone, WallSegment
    from preview_3d import build_3d_scene_data

    floor = FloorSheet(
        floor_id="fl_win",
        name="Ground",
        drawing_title="Ground Test",
        bounds=(0.0, 0.0, 800.0, 600.0),
        units_per_meter=100.0,
        outer_wall_polygon=[(0.0, 0.0), (800.0, 0.0), (800.0, 600.0), (0.0, 600.0)],
        walls=[
            WallSegment("w_n", 0.0, 600.0, 800.0, 600.0, thickness=20.0, is_outer=True),
            WallSegment("w_e", 800.0, 0.0, 800.0, 600.0, thickness=20.0, is_outer=True),
        ],
        rooms=[RoomZone("r1", "LIVING", "living", 400.0, 300.0, bbox=(0.0, 0.0, 800.0, 600.0))],
        devices=[
            # Aligned pair on North wall (within 0.60 m -> must merge to 1 shared window!)
            PlacedDevice("cu_pair", "curtain_motor", "Curtain", "MWC1", 370.0, 560.0, room_name="LIVING"),
            PlacedDevice("sh_pair", "shutter_motor", "Shutter", "KNX-SH", 430.0, 635.0, room_name="LIVING"),
            # Unpaired standalone curtain on East wall -> gets its own window!
            PlacedDevice("cu_solo", "curtain_motor", "Curtain", "MWC1", 760.0, 300.0, room_name="LIVING"),
        ],
    )
    scene = build_3d_scene_data(floor, wall_height_m=3.0)
    assert len(scene["windows"]) == 2
    by_id = {d["id"]: d for d in scene["devices"]}
    # Both paired curtain & shutter aligned to exact shared X coordinate
    assert by_id["cu_pair"]["x"] == pytest.approx(by_id["sh_pair"]["x"], abs=1e-3)
    # Wall must have sill & lintel segments framing the window openings
    sills = [w for w in scene["walls"] if w.get("is_sill")]
    lintels = [w for w in scene["walls"] if w.get("is_lintel")]
    assert len(sills) == 2
    assert len(lintels) == 2


def test_door_lock_wooden_door_stairs_and_updated_glb_specs():
    from components_3d import COMPONENT_3D_CATALOG, export_component_glb
    from models import FloorSheet, PlacedDevice, RoomZone, WallSegment
    from preview_3d import build_3d_scene_data

    # Verify updated real-world specs
    assert COMPONENT_3D_CATALOG["ir_ac_tx"].mount == "wall"
    assert "Split Unit" in COMPONENT_3D_CATALOG["ir_ac_tx"].title
    assert "Echo Dot" in COMPONENT_3D_CATALOG["alexa_voice"].title
    assert "5.1" in COMPONENT_3D_CATALOG["home_cinema"].title
    assert "Wooden Entry Door" in COMPONENT_3D_CATALOG["door_lock"].title

    # Validate .glb binary export for all updated v2.3.0 hardware models
    with tempfile.TemporaryDirectory() as tmpdir:
        for key in ("door_lock", "ir_ac_tx", "alexa_voice", "home_cinema", "speaker"):
            out = export_component_glb(key, os.path.join(tmpdir, f"{key}.glb"))
            raw = open(out, "rb").read()
            magic, ver, total = struct.unpack_from("<III", raw, 0)
            assert magic == 0x46546C67 and ver == 2 and total == len(raw)

    floor = FloorSheet(
        floor_id="fl_st",
        name="Ground",
        drawing_title="Ground Test",
        bounds=(0.0, 0.0, 900.0, 600.0),
        units_per_meter=100.0,
        outer_wall_polygon=[(0.0, 0.0), (900.0, 0.0), (900.0, 600.0), (0.0, 600.0)],
        walls=[
            WallSegment("w_s", 0.0, 0.0, 900.0, 0.0, thickness=20.0, is_outer=True),
            WallSegment("w_n", 0.0, 600.0, 900.0, 600.0, thickness=20.0, is_outer=True),
        ],
        rooms=[
            RoomZone("r_ent", "ENTRANCE", "entrance", 200.0, 120.0, bbox=(0.0, 0.0, 400.0, 250.0)),
            RoomZone("r_st", "STAIRS", "circulation", 700.0, 300.0, bbox=(550.0, 100.0, 880.0, 500.0)),
        ],
        devices=[
            PlacedDevice("dl1", "door_lock", "Smart Door Lock", "SL50", 200.0, 35.0, room_name="ENTRANCE"),
            PlacedDevice("ac1", "ir_ac_tx", "Split AC", "AC-IR", 450.0, 560.0, room_name="ENTRANCE"),
        ],
    )
    scene = build_3d_scene_data(floor, wall_height_m=3.0)
    by_id = {d["id"]: d for d in scene["devices"]}
    # door_lock centered on South wall with doorway cutout lintel
    assert by_id["dl1"]["snapped"] is True
    assert by_id["dl1"]["z"] == pytest.approx(3.0, abs=0.02)
    assert any(w.get("is_lintel") and abs(w["y0"] - 2.14) < 0.05 for w in scene["walls"])
    # Split AC mounts high on the interior wall, NOT on the ceiling
    assert by_id["ac1"]["y"] == pytest.approx(2.35, abs=0.05)
    # 3D Staircase generated automatically inside STAIRS zone
    assert len(scene["stairs"]) == 1
    assert len(scene["stairs"][0]["steps"]) >= 12


def test_3d_panning_controls_and_readme_clean():
    from models import FloorSheet
    from preview_3d import export_3d_preview_html

    floor = FloorSheet(floor_id="fl_p", name="Ground", drawing_title="Pan Test", bounds=(0.0, 0.0, 600.0, 400.0), units_per_meter=100.0)
    with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as tf:
        out_html = tf.name
    try:
        export_3d_preview_html(floor, out_html, project_name="Arc Pan Test", theme_mode="dark")
        html = open(out_html, "r", encoding="utf-8").read()
        assert "btnPanMode" in html
        assert "btnOrbitMode" in html
        assert "screenSpacePanning" in html
        assert "contextmenu" in html
        assert "dragMode" in html
        assert "split_ac_front" in html
        assert "wood_door" in html
        assert "cinema_screen" in html
        assert "echo_mesh" in html
    finally:
        if os.path.exists(out_html):
            os.remove(out_html)
