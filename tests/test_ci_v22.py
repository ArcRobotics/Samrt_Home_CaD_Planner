"""Self-contained CI tests for Arc CAD Automation Mapper v2.2.0.

Validates:
  - Complete 41/41 3D component catalog parity with `SYMBOL_CATALOG`
  - Pure-Python glTF 2.0 binary (`.glb`) exporter structural validity
  - Wall-snapped 3D device placement, outward normals, Device Scale HUD, and Gallery mode
  - `README.md` Shields.io badges and strict zero-emoji / zero-AI-icon rule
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


def test_component_3d_catalog_covers_all_symbols():
    from components_3d import (
        CATEGORY_GROUPS,
        COMPONENT_3D_CATALOG,
        VALID_MOUNTS,
        VALID_PART_KINDS,
        serialize_component_catalog,
    )
    from symbols import SYMBOL_CATALOG

    assert set(COMPONENT_3D_CATALOG.keys()) == set(SYMBOL_CATALOG.keys())
    assert len(COMPONENT_3D_CATALOG) == 41

    for key, spec in COMPONENT_3D_CATALOG.items():
        assert spec.symbol_key == key
        assert spec.title.strip()
        assert spec.category_group in CATEGORY_GROUPS
        assert spec.mount in VALID_MOUNTS
        assert len(spec.dimensions_m) == 3
        assert all(d > 0 for d in spec.dimensions_m), f"Non-positive dims for {key}"
        assert len(spec.parts) >= 1, f"Empty parts for {key}"
        for part in spec.parts:
            assert part.kind in VALID_PART_KINDS, f"Invalid part kind {part.kind} in {key}"
            assert all(s >= 0 for s in part.size), f"Negative size in {key}"
            assert 0.0 < part.opacity <= 1.0

    # Full JSON round-trip sanity
    payload = serialize_component_catalog()
    encoded = json.dumps(payload)
    assert len(encoded) > 10_000


def test_glb_binary_export_valid_gltf2():
    from components_3d import export_component_glb

    sample_keys = [
        "screen_4in",
        "screen_12in",
        "switch_display_4g",
        "shutter_motor",
        "curtain_motor",
        "smoke_sensor",
        "presence_sensor",
        "cctv_indoor",
        "cctv_outdoor",
        "water_valve",
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        for key in sample_keys:
            out_path = os.path.join(tmpdir, f"{key}.glb")
            returned = export_component_glb(key, out_path)
            assert os.path.isfile(returned)
            raw = open(returned, "rb").read()
            assert len(raw) >= 28

            # glTF 2.0 binary header
            magic, version, total_len = struct.unpack_from("<III", raw, 0)
            assert magic == 0x46546C67, f"Bad glTF magic in {key}"
            assert version == 2
            assert total_len == len(raw)

            # JSON chunk (4-byte aligned)
            j_len, j_type = struct.unpack_from("<II", raw, 12)
            assert j_type == 0x4E4F534A  # 'JSON'
            assert j_len % 4 == 0
            gltf = json.loads(raw[20 : 20 + j_len].decode("utf-8").strip())
            assert gltf["asset"]["version"] == "2.0"
            assert len(gltf["meshes"]) >= 1
            assert len(gltf["materials"]) >= 1
            prims = gltf["meshes"][0]["primitives"]
            assert len(prims) >= 1
            for pr in prims:
                pos_acc = gltf["accessors"][pr["attributes"]["POSITION"]]
                assert pos_acc["type"] == "VEC3"
                assert "min" in pos_acc and "max" in pos_acc
                assert len(pos_acc["min"]) == 3 and len(pos_acc["max"]) == 3

            # BIN chunk (4-byte aligned)
            b_hdr_off = 20 + j_len
            b_len, b_type = struct.unpack_from("<II", raw, b_hdr_off)
            assert b_type == 0x004E4942  # 'BIN\0'
            assert b_len % 4 == 0
            assert b_hdr_off + 8 + b_len == len(raw)
            assert gltf["buffers"][0]["byteLength"] == b_len


def test_preview_3d_wall_snapping_scale_and_gallery():
    from models import FloorSheet, PlacedDevice, RoomZone, WallSegment
    from preview_3d import build_3d_scene_data, export_3d_gallery_html, export_3d_preview_html

    floor = FloorSheet(
        floor_id="fl_snap",
        name="Living Floor",
        drawing_title="Wall Snap Test",
        bounds=(0.0, 0.0, 800.0, 600.0),
        units_per_meter=100.0,
        outer_wall_polygon=[(0.0, 0.0), (800.0, 0.0), (800.0, 600.0), (0.0, 600.0)],
        walls=[
            WallSegment("w_n", 0.0, 600.0, 800.0, 600.0, thickness=20.0, is_outer=True),
            WallSegment("w_s", 0.0, 0.0, 800.0, 0.0, thickness=20.0, is_outer=True),
            WallSegment("w_w", 0.0, 0.0, 0.0, 600.0, thickness=20.0, is_outer=True),
            WallSegment("w_e", 800.0, 0.0, 800.0, 600.0, thickness=20.0, is_outer=True),
        ],
        rooms=[
            RoomZone("r1", "LIVING", "living", 400.0, 300.0, bbox=(0.0, 0.0, 800.0, 600.0)),
        ],
        devices=[
            # Slightly inside north wall -> should snap onto inner face facing +Z (yaw ~ 0)
            PlacedDevice("d_scr", "screen_12in", "12in Screen", "PG12-KNX-EU", 400.0, 560.0, room_name="LIVING"),
            # Slightly inside west wall -> should snap onto inner face facing +X (yaw ~ +pi/2)
            PlacedDevice("d_kp", "switch_display_4g", "Keypad", "WRKT62045FA", 45.0, 300.0, room_name="LIVING"),
            # Ceiling sensor -> not wall-snapped
            PlacedDevice("d_smk", "smoke_sensor", "Smoke", "SMK-01", 400.0, 300.0, room_name="LIVING"),
        ],
    )

    scene = build_3d_scene_data(floor, wall_height_m=3.0)
    assert len(scene["components"]) == 41
    by_id = {d["id"]: d for d in scene["devices"]}

    assert by_id["d_scr"]["snapped"] is True
    assert by_id["d_scr"]["yaw"] == pytest.approx(0.0, abs=0.05)

    assert by_id["d_kp"]["snapped"] is True
    assert by_id["d_kp"]["yaw"] == pytest.approx(math.pi * 0.5, abs=0.05)

    assert by_id["d_smk"]["snapped"] is False
    assert by_id["d_smk"]["mount"] == "ceiling"

    with tempfile.TemporaryDirectory() as tmpdir:
        floor_html = os.path.join(tmpdir, "floor.html")
        gal_html = os.path.join(tmpdir, "gallery.html")

        export_3d_preview_html(floor, floor_html, project_name="Arc Test", theme_mode="dark")
        fc = open(floor_html, "r", encoding="utf-8").read()
        assert "Arc 3D White-Wall Preview" in fc
        assert "rngScale" in fc
        assert "inspectorCard" in fc
        assert "3D Component Gallery" in fc
        assert "akubela_pro" in fc
        assert "multis_lcd" in fc
        assert "Offline Canvas 3D" in fc
        assert "three.module.js" in fc

        export_3d_gallery_html(gal_html, project_name="Arc Test", theme_mode="dark", initial_symbol="shutter_motor")
        gc = open(gal_html, "r", encoding="utf-8").read()
        assert "3D Component Gallery" in gc
        assert '"gallery"' in gc
        assert '"shutter_motor"' in gc
        assert "smoke_sensor" in gc
        assert "presence_sensor" in gc


def test_readme_badges_and_zero_emojis():
    readme_path = os.path.join(ROOT_DIR, "README.md")
    assert os.path.isfile(readme_path), "README.md must exist"
    text = open(readme_path, "r", encoding="utf-8").read()

    # Shields.io badges present
    assert "img.shields.io/github/v/release/ArcRobotics/Samrt_Home_CaD_Planner" in text
    assert "img.shields.io/github/actions/workflow/status/ArcRobotics/Samrt_Home_CaD_Planner" in text
    assert "img.shields.io/badge/python-" in text

    # Strictly zero emojis / pictographs / variation selectors / ZWJ
    forbidden = []
    for idx, ch in enumerate(text):
        cp = ord(ch)
        if (
            (0x1F000 <= cp <= 0x1FAFF)
            or (0x2600 <= cp <= 0x27BF)
            or cp in (0xFE0F, 0x200D)
        ):
            forbidden.append((idx, ch, hex(cp)))
    assert not forbidden, f"Found forbidden emoji/icon codepoints in README.md: {forbidden}"
