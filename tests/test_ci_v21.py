"""Self-contained CI tests for Arc CAD Automation Mapper v2.1.0.

Runs everywhere (including GitHub Actions) without requiring `/home/antigravity/upload`:
  - Finite Survey Sheet zone list helper (`build_zone_choices`)
  - 3D white-wall extrusion engine (`build_3d_scene_data`, `export_3d_preview_html`)
  - Synthetic DXF bulge recovery + orthogonal routing + vector PDF export
  - Smoke test against non-empty quotation PDFs in `tests/Collection/`
"""
from __future__ import annotations
import glob
import math
import os
import sys
import tempfile

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def test_build_zone_choices_finite_survey_list():
    from survey_placer import STANDARD_ROOM_PRESETS, build_zone_choices

    survey_rooms = ["Entrance", "Lobby", "Toilet", "Toilet", "Master Bedroom", "Kitchen"]
    choices, def_idx = build_zone_choices(survey_rooms, assigned_names=["Entrance", "Toilet"])

    # Strictly finite & unassigned only: assigned 'Entrance' and one 'Toilet' removed!
    raws = [raw for _lbl, raw, _asg in choices]
    assert raws == ["Lobby", "Toilet", "Master Bedroom", "Kitchen"]
    assert "Entrance" not in raws
    assert "Reception" not in raws
    assert "Living Room" not in raws
    assert def_idx == 0

    # Deleting 'Entrance' removes it from assigned_names -> automatically reappears!
    choices_readded, _ = build_zone_choices(survey_rooms, assigned_names=["Toilet"])
    assert [raw for _lbl, raw, _asg in choices_readded] == ["Entrance", "Lobby", "Toilet", "Master Bedroom", "Kitchen"]

    # When renaming an existing room, caller excludes it so its name stays selectable as default
    choices2, def_idx2 = build_zone_choices(survey_rooms, assigned_names=["Entrance"], current_name="Kitchen")
    assert choices2[def_idx2][1] == "Kitchen"

    # When all Survey Sheet zones are assigned, returns empty list and -1
    empty_choices, empty_idx = build_zone_choices(survey_rooms, assigned_names=list(survey_rooms))
    assert empty_choices == [] and empty_idx == -1

    # Without a Survey Sheet, falls back to standard presets
    fb, fb_idx = build_zone_choices([], assigned_names=[], current_name="Reception")
    assert len(fb) == len(STANDARD_ROOM_PRESETS)
    assert fb[fb_idx][1] == "Reception"


def test_preview_3d_extrusion_and_door_cutouts():
    from models import DoorMarker, FloorSheet, PlacedDevice, RoomZone, WallSegment
    from preview_3d import build_3d_scene_data, export_3d_preview_html

    floor = FloorSheet(
        floor_id="fl_3d",
        name="Ground Floor",
        drawing_title="Ground Floor 3D Test",
        bounds=(0.0, 0.0, 1000.0, 600.0),
        units_per_meter=100.0,
        outer_wall_polygon=[(0.0, 0.0), (1000.0, 0.0), (1000.0, 600.0), (0.0, 600.0)],
        walls=[
            WallSegment("w_n", 0.0, 600.0, 1000.0, 600.0, thickness=20.0, is_outer=True),
            WallSegment("w_s", 0.0, 0.0, 1000.0, 0.0, thickness=20.0, is_outer=True),
            WallSegment("w_p", 500.0, 0.0, 500.0, 600.0, thickness=15.0, is_outer=False),
        ],
        doors=[
            DoorMarker("d1", 500.0, 200.0, radius=90.0, door_type="single", leaf_end=(500.0, 290.0)),
        ],
        rooms=[
            RoomZone("r1", "RECEPTION", "reception", 250.0, 300.0, bbox=(0.0, 0.0, 500.0, 600.0)),
            RoomZone("r2", "KITCHEN", "kitchen", 750.0, 300.0, bbox=(500.0, 0.0, 1000.0, 600.0)),
        ],
        devices=[
            PlacedDevice("dev1", "switch_display_4g", "Keypad", "WRKT62045FA", 480.0, 180.0, room_name="RECEPTION"),
            PlacedDevice("dev2", "flood_detector", "Water Sensor", "LD-81", 700.0, 120.0, room_name="KITCHEN"),
            PlacedDevice("dev3", "cctv_indoor", "Indoor CCTV", "DS-2CD1163G2", 200.0, 500.0, room_name="RECEPTION"),
            PlacedDevice("dev4", "ha_panel", "HA Panel", "KNX-DB", 60.0, 50.0, room_name="RECEPTION"),
        ],
    )

    scene = build_3d_scene_data(floor, wall_height_m=3.0, door_height_m=2.1)
    assert len(scene["slab_polygon"]) == 4
    assert len(scene["zones"]) == 2
    # Partition wall w_p should be split into [stub] + [lintel] + [stub] -> total 2 + 3 = 5 prisms!
    assert len(scene["walls"]) == 5
    lintels = [w for w in scene["walls"] if w["is_lintel"]]
    assert len(lintels) == 1
    assert lintels[0]["y0"] == pytest.approx(2.1, abs=1e-3)
    assert lintels[0]["y1"] == pytest.approx(3.0, abs=1e-3)

    heights = {d["symbol_key"]: d["y"] for d in scene["devices"]}
    assert heights["switch_display_4g"] == pytest.approx(1.40, abs=1e-2)
    assert heights["flood_detector"] == pytest.approx(0.35, abs=1e-2)
    assert heights["cctv_indoor"] == pytest.approx(2.88, abs=1e-2)
    assert heights["ha_panel"] == pytest.approx(1.50, abs=1e-2)

    with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as tf:
        out_html = tf.name
    try:
        export_3d_preview_html(floor, out_html, project_name="Arc Test", wall_height_m=3.0, theme_mode="dark")
        content = open(out_html, "r", encoding="utf-8").read()
        assert "Arc 3D White-Wall Preview" in content
        assert "three.module.js" in content
        assert "Offline Canvas 3D" in content
        assert "RECEPTION" in content
    finally:
        if os.path.exists(out_html):
            os.remove(out_html)


def test_synthetic_dxf_bulge_routing_and_pdf_export():
    import ezdxf
    from auto_router import auto_route_floor_cables
    from cad_loader import load_floor_plan
    from models import FloorSheet, PlacedDevice, ProjectMetadata, RoomZone
    from pdf_exporter import export_floors_to_pdf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (1000, 0), (1000, 800), (0, 800)], close=True, dxfattribs={"layer": "A-WALL"})
    # Quarter-circle bulge (tan(90/4) = sqrt(2) - 1) simulating a door swing arc
    b = math.sqrt(2.0) - 1.0
    msp.add_lwpolyline([(400, 0, b), (490, 90, 0)], format="xyb", dxfattribs={"layer": "A-DOOR"})

    with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as tf:
        dxf_path = tf.name
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf_pdf:
        pdf_path = tf_pdf.name

    try:
        doc.saveas(dxf_path)
        plan = load_floor_plan(dxf_path)
        arcs = [s for s in plan.segments if s.kind == "arc"]
        assert len(arcs) >= 1
        assert arcs[0].radius == pytest.approx(90.0, abs=1.0)

        floor = FloorSheet(
            floor_id="fl_ci",
            name="Unit 01",
            drawing_title="CI Synthetic Floor",
            bounds=plan.bounds,
            outer_wall_polygon=[(0, 0), (1000, 0), (1000, 800), (0, 800)],
            rooms=[RoomZone("r1", "RECEPTION", "reception", 500, 400, bbox=(0, 0, 1000, 800))],
            devices=[
                PlacedDevice("ha1", "ha_panel", "HA Panel", "KNX-DB", 100, 100),
                PlacedDevice("rk1", "network_rack", "Network Rack", "NET-RACK", 100, 220),
                PlacedDevice("kp1", "switch_display_4g", "Keypad", "WRKT62045FA", 450, 200),
                PlacedDevice("cam1", "cctv_indoor", "Indoor CCTV", "DS-2CD1163G2", 850, 650),
                PlacedDevice("amp1", "amp_standalone", "Standalone Amp", "AMP-86", 700, 200),
                PlacedDevice("spk1", "speaker_standalone", "Standalone Spk", "SPK-6W", 750, 500),
            ],
            units_per_meter=100.0,
            symbol_scale_world=36.0,
        )
        stats, warn = auto_route_floor_cables(floor, clear_existing_auto=True)
        assert warn is None
        assert stats["knx_loop_devices"] == 1
        assert stats["cat6_star_runs"] == 1
        assert stats["speaker_runs"] == 1

        meta = ProjectMetadata(project_name="CI Synthetic", quotation_number="9999", company_name="Arc")
        export_floors_to_pdf(pdf_path, [(floor, plan)], meta, page_size_name="A3", hide_dimensions=True)
        assert os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 4_000
    finally:
        for p in (dxf_path, pdf_path):
            if os.path.exists(p):
                os.remove(p)


def test_collection_quotations_smoke():
    """Verify parse_quotation_units() handles every non-empty quotation PDF in tests/Collection/ without crashing."""
    from quote_parser import parse_quotation_units

    coll_dir = os.path.join(ROOT_DIR, "tests", "Collection")
    if not os.path.isdir(coll_dir):
        pytest.skip("tests/Collection/ not present")

    pdfs = sorted(glob.glob(os.path.join(coll_dir, "**", "*.pdf"), recursive=True))
    quote_pdfs = [
        p for p in pdfs
        if os.path.getsize(p) > 0
        and any(k in os.path.basename(p).lower() for k in ("qty", "knx", "hdl", "quotation", "option"))
    ]
    assert quote_pdfs, "Expected quotation PDFs in tests/Collection/"

    parsed_ok = 0
    for qp in quote_pdfs:
        meta, units = parse_quotation_units(qp)
        assert isinstance(units, dict) and len(units) >= 1
        parsed_ok += 1
    assert parsed_ok == len(quote_pdfs)
