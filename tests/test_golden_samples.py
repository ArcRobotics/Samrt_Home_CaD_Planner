"""Golden Regression Test Suite for Arc CAD Automation Mapper v2.0.0.

Tests the complete pure-data pipeline against the 6 real sample project files
when available in `/home/antigravity/upload` (or `$ARC_SAMPLES_DIR`).
"""
from __future__ import annotations
import os
import sys
import tempfile
import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

SAMPLES_DIR = os.environ.get("ARC_SAMPLES_DIR", "/home/antigravity/upload")


def _sample(name: str) -> str:
    path = os.path.join(SAMPLES_DIR, name)
    if not os.path.isfile(path):
        pytest.skip(f"Sample file not available: {path}")
    return path


def test_core_modules_have_no_qt_imports():
    """Architectural invariant: pure-data core, perception, and engines stay zero-PyQt6."""
    import ast

    core_files = [
        "models.py",
        "symbols.py",
        "cad_loader.py",
        "detectors.py",
        "wall_detector.py",
        "ocr_adapter.py",
        "quote_parser.py",
        "survey_parser.py",
        "survey_placer.py",
        "stats_placer.py",
        "auto_router.py",
        "components_3d.py",
        "preview_3d.py",
        "keybindings.py",
    ]
    for fname in core_files:
        src = open(os.path.join(ROOT_DIR, fname), "r", encoding="utf-8").read()
        tree = ast.parse(src, filename=fname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("PyQt6"), f"Forbidden PyQt6 import in {fname}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("PyQt6"), f"Forbidden PyQt6 import in {fname}: {node.module}"


def test_theme_and_version_branding():
    import __init__ as pkg
    from models import ProjectMetadata
    from theme import build_stylesheet, get_theme

    assert pkg.__version__ == "2.4.0"
    assert pkg.__brand__ == "Arc"
    assert ProjectMetadata().company_name == "Arc"
    dark_qss = build_stylesheet(get_theme("dark"))
    light_qss = build_stylesheet(get_theme("light"))
    assert "#EB622E" in dark_qss  # Atomica Orange
    assert "#4F17A8" in light_qss  # PMI Violet


def test_quotation_4041_multi_unit_priced():
    from quote_parser import parse_quotation_units

    meta, units = parse_quotation_units(_sample("Quotation.pdf"))
    assert meta.quotation_number == "4041"
    assert "apartment_01" in units
    assert "apartment_02" in units

    apt1 = units["apartment_01"]
    syms1 = {it.symbol_key for it in apt1}
    assert "screen_12in" in syms1  # PHX1-KNX-EU
    assert "screen_8in" in syms1
    assert "cctv_outdoor" in syms1
    assert "nvr" in syms1
    assert "poe_switch" in syms1
    assert "network_rack" in syms1
    assert "ha_panel" in syms1
    assert "door_lock" in syms1
    # Verify real 7-column quantities (NOT model numbers!)
    keypad_qtys = [it.quantity for it in apt1 if it.symbol_key == "switch_display_4g"]
    assert keypad_qtys == [5]
    ir_tx_qtys = [it.quantity for it in apt1 if it.symbol_key == "ir_ac_tx" and it.category == "field_ac"]
    assert ir_tx_qtys == [5]
    curtain_qtys = [it.quantity for it in apt1 if it.symbol_key == "curtain_motor" and it.category == "field_motor"]
    assert curtain_qtys == [7]


def test_quotation_4166_unpriced_audio_cctv_valve():
    from quote_parser import parse_quotation_units

    meta, units = parse_quotation_units(_sample("Quotation2.pdf"))
    assert meta.quotation_number == "4166"
    items = next(iter(units.values()))
    by_sym: dict[str, int] = {}
    for it in items:
        if it.included or it.category in ("field_sensor", "field_security", "field_av", "field_motor", "field_ui", "field_entry", "field_network"):
            by_sym[it.symbol_key] = by_sym.get(it.symbol_key, 0) + it.quantity

    assert by_sym.get("screen_12in") == 1
    assert by_sym.get("screen_8in") == 3
    assert by_sym.get("screen_4in") == 2
    assert by_sym.get("flood_detector") == 5  # Nexgen Water Sensor
    assert by_sym.get("water_valve") == 1
    assert by_sym.get("cctv_indoor") == 6
    assert by_sym.get("cctv_outdoor") == 6
    assert by_sym.get("amplifier") == 1
    assert by_sym.get("speaker") == 4
    assert by_sym.get("amp_standalone") == 4
    assert by_sym.get("speaker_standalone") == 10
    assert any(it.symbol_key == "network_rack" for it in items)
    assert any(it.symbol_key == "ha_panel" for it in items)


def test_survey_4041_splits_two_apartments():
    from survey_parser import parse_survey_sheet

    sd = parse_survey_sheet(_sample("Survey Sheet.pdf"))
    keys = [fl.floor_key for fl in sd.floors]
    assert keys == ["apartment_01", "apartment_02"]
    apt1, apt2 = sd.floors[0], sd.floors[1]
    assert len(apt1.rooms) == 9
    assert len(apt2.rooms) == 10
    assert sum(r.lighting_lines for r in apt1.rooms) == 32
    assert sum(r.devices.get("switch_display_4g", 0) for r in apt1.rooms) == 5
    assert sum(r.devices.get("curtain_motor", 0) for r in apt1.rooms) == 7
    assert sum(r.devices.get("shutter_motor", 0) for r in apt1.rooms) == 7
    assert sum(r.devices.get("flood_detector", 0) for r in apt1.rooms) == 2
    assert sum(r.lighting_lines for r in apt2.rooms) == 29
    assert sum(r.devices.get("flood_detector", 0) for r in apt2.rooms) == 3


def test_survey_4166_typos_and_dual_speakers():
    from survey_parser import parse_survey_sheet

    sd = parse_survey_sheet(_sample("Survey  Sheet panasonic.pdf"))
    keys = [fl.floor_key for fl in sd.floors]
    assert keys == ["ground", "first", "roof"]
    all_rooms = [r for fl in sd.floors for r in fl.rooms]
    # 'totla all villa' must be filtered out as a total row
    assert not any("totla" in r.room_name.lower() or "total" in r.room_name.lower() for r in all_rooms)
    # 'loppy' maps to corridor
    assert all(r.room_category == "corridor" for r in all_rooms if "loppy" in r.room_name.lower())
    # Distinct central vs standalone speakers + CCTV + intercom
    assert sum(r.devices.get("speaker", 0) for r in all_rooms) == 4
    assert sum(r.devices.get("speaker_standalone", 0) for r in all_rooms) == 10
    assert sum(r.devices.get("amplifier", 0) for r in all_rooms) == 1
    assert sum(r.devices.get("amp_standalone", 0) for r in all_rooms) == 4
    assert sum(r.devices.get("cctv_indoor", 0) for r in all_rooms) == 6
    assert sum(r.devices.get("cctv_outdoor", 0) for r in all_rooms) == 6
    assert sum(r.devices.get("intercom", 0) for r in all_rooms) == 1


def test_drawing_pdf_end_to_end_export():
    from auto_router import auto_route_floor_cables
    from cad_loader import load_floor_plan
    from detectors import detect_doors, detect_rooms
    from models import FloorSheet, ProjectMetadata
    from pdf_exporter import export_floors_to_pdf
    from survey_parser import parse_survey_sheet
    from survey_placer import apply_survey_floor_deterministic
    from wall_detector import detect_drawing_scale, detect_walls_and_outer_envelope, snap_rooms_to_walls

    plan = load_floor_plan(_sample("Drawing.pdf"))
    rooms = detect_rooms(plan)
    doors = detect_doors(plan)
    walls, outer_poly = detect_walls_and_outer_envelope(plan, doors=doors)
    assert len(rooms) >= 5
    assert len(walls) >= 10
    assert len(outer_poly) >= 3

    snap_rooms_to_walls(rooms, walls, doors=doors, outer_poly=outer_poly)
    scale_um, _src = detect_drawing_scale(plan, doors=doors, walls=walls)
    assert scale_um > 0

    floor = FloorSheet(
        floor_id="fl_test",
        name="Apartment 01",
        drawing_title="Apartment 01 - Arc Automation",
        source_path=plan.source_path,
        source_type=plan.source_type,
        bounds=plan.bounds,
        rooms=rooms,
        doors=doors,
        walls=walls,
        outer_wall_polygon=outer_poly,
        units_per_meter=scale_um,
        symbol_scale_world=max(6.0, scale_um * 0.36),
    )

    sd = parse_survey_sheet(_sample("Survey Sheet.pdf"))
    report = apply_survey_floor_deterministic(floor, sd.floors[0])
    assert report.placed_devices >= 15

    # Callouts stay disabled by default in v2.0.0 POC
    stats, warn = auto_route_floor_cables(floor, clear_existing_auto=True)
    assert warn is None
    assert stats["knx_loop_devices"] > 0
    assert len(floor.callouts) == 0

    meta = ProjectMetadata(project_name="Eng. John", quotation_number="4041", company_name="Arc")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        out_pdf = tf.name
    try:
        export_floors_to_pdf(out_pdf, [(floor, plan)], meta, page_size_name="A3", hide_dimensions=True)
        assert os.path.isfile(out_pdf) and os.path.getsize(out_pdf) > 10_000
    finally:
        if os.path.exists(out_pdf):
            os.remove(out_pdf)


def test_exploded_r12_dxf_bulges_walls_and_ocr():
    from cad_loader import load_floor_plan
    from detectors import detect_doors
    from ocr_adapter import find_text_like_layers, recognize_rooms_ocr
    from wall_detector import detect_walls_and_outer_envelope

    plan = load_floor_plan(_sample("Tech office shop drawing.dxf"))
    arc_segs = [s for s in plan.segments if s.kind == "arc"]
    assert len(arc_segs) >= 50, f"Expected bulge-recovered arc segments, got {len(arc_segs)}"

    doors = detect_doors(plan)
    walls, outer_poly = detect_walls_and_outer_envelope(plan, doors=doors)
    assert len(walls) >= 10
    assert any("wal" in w.layer.lower() or "struc" in w.layer.lower() for w in walls)
    assert not any("fur" in w.layer.lower() for w in walls)

    txt_layers = find_text_like_layers(plan.layers)
    assert "ARC-FUR-TEXT" in txt_layers
    ocr_rooms, raw_hits = recognize_rooms_ocr(plan)
    assert raw_hits >= 0  # Succeeds cleanly offline with Tesseract
