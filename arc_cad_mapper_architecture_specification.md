# NexGen CAD Automation Mapper — System Architecture & AI Handoff Specification

**Package:** `nexgen_cad_mapper` (v1.5.0)  
**Stack:** Python 3.10+, PyQt6, `ezdxf`, `pdfplumber`, `pypdfium2`, `openpyxl`, `Pillow`, `reportlab`, `arabic-reshaper`, `python-bidi`, ODA File Converter (external CLI for `.dwg`)  
**Integration Pattern:** Standalone PyQt6 companion process launched from the main CustomTkinter app (`ui.py`) via `subprocess.Popen` to avoid GUI event-loop conflicts and keep PyInstaller builds isolated.

---

## 1. High-Level Purpose & Workflow

`nexgen_cad_mapper` automates the creation of **Smart Home / KNX Automation Shop Drawings** from architectural floor plans (`.dwg`, `.dxf`, `.pdf`) and commercial inputs (Quotation PDF and/or Site Survey Sheet PDF/XLSX), outputting publication-ready A3/A4 vector PDFs complete with Device Legends, Cable Legends, RTL Arabic General Notes (`تعليقات عامة`), and Title Blocks.

```text
Inputs                         Processing & Interactive Studio                         Outputs
──────                         ───────────────────────────────                         ───────
Floor Plan (.dwg/.dxf/.pdf) ─► cad_loader.py ─► Vector Geometry + Layers
                                    │
                                    ├─► detectors.py      (Rooms & Doors)
                                    ├─► wall_detector.py  (Walls, Outer Envelope, Wall-Snapped Rooms)
                                    ▼
Quotation PDF ──────────────► quote_parser.py ──► Multi-Floor BOM Quotas
Survey Sheet (.pdf/.xlsx) ──► survey_parser.py ─► Deterministic Per-Room Matrix
Stats Excel (.xlsx) ────────► stats_placer.py ──► Predictive Room Probabilities
                                    │
                                    ▼
                       canvas_widget.py + main_window.py
                       (Manual Room Rect/Poly, Exclude Areas,
                        Deterministic/Predictive Auto-Place,
                        Auto-Route Loops, Auto Arabic Callouts,
                        Live Drag-Follow Routing, Layer Controls)
                                    │
                    ┌───────────────┴───────────────┐
                    ▼                               ▼
           .ngmap (JSON Project)           pdf_exporter.py (A3/A4 Vector PDF)
```

---

## 2. Directory & Module Map

| File | Role | Key Classes / Functions |
| :--- | :--- | :--- |
| `main.py` | CLI & standalone entry point | Parses `--theme dark\|light`, `--quote`, `--plan`; launches `QApplication` + `MainWindow`. |
| `main_window.py` | Main PyQt6 window & state controller | `MainWindow`: toolbar, multi-floor `QTabWidget`, BOM quota table, Survey Sheet tab, Layers/Detection tab, Title Block/Notes panel, `.ngmap` save/load, dialogs (`AutoPlaceDialog`, `RoomNameDialog`). |
| `canvas_widget.py` | Interactive CAD `QGraphicsView` studio | `FloorCanvasView`, `DeviceItem`, `CableItem`, `CalloutItem`, `RoomZoneItem`, `DoorMarkerItem`, `ExclusionZoneItem`, `WallSegmentItem`, `OuterWallItem`. |
| `models.py` | Core dataclasses & JSON serialization | `QuoteItem`, `VectorSegment`, `RoomZone`, `DoorMarker`, `WallSegment`, `ExclusionZone`, `PlacedDevice`, `CableRun`, `CalloutNote`, `FloorSheet`, `ProjectMetadata`. |
| `symbols.py` | Dual-mode symbol & cable catalog | `SYMBOL_CATALOG`, `CABLE_CATALOG`, `draw_symbol_qt()`, `draw_symbol_reportlab()`. Loads `.svg`/`.png` from `assets/symbols/` with 1-to-1 programmatic vector fallback. |
| `cad_loader.py` | Multi-format geometry ingestion | `load_floor_plan()`: `.dwg` → headless ODA File Converter → `.dxf` (`ezdxf` with recursive `INSERT` expansion); `.pdf` via `pdfplumber` vectors + `pypdfium2` raster fallback if `<40` vectors. Extracts `lineweight`. |
| `detectors.py` | Room label & door swing detection | `detect_rooms()`, `detect_doors()`, `detect_title_block_x()`. Enforces `68°–112°` arc + door leaf geometry for single/double doors; filters schedule/window labels and decimal dimension leakage. |
| `wall_detector.py` | Structural wall & building envelope engine | `detect_walls_and_envelope()`, `snap_rooms_to_walls()`. Multi-angle parallel wall pairing, lineweight filtering, morphological outer-envelope extraction (`Pillow`), and bounded room flood-fill. |
| `quote_parser.py` | Panasonic KNX Quotation PDF parser | `parse_quotation_pdf()`: extracts metadata, line items, optional flags, maps S/N & models to `symbol_key`, groups DIN-rail gear into `HA Panel`. |
| `survey_parser.py` | Multi-format Survey Sheet parser | `parse_survey_sheet()`: handles Single-Floor Matrix, Multi-Floor Matrix, Stacked-Floor Matrix, and Spatial Survey Sheet PDFs/XLSXs. |
| `survey_placer.py` | Deterministic per-room placement | `place_from_survey()`: matches survey floors/rooms to CAD rooms (exact → category+num → token overlap → category), places exact quantities, stages unmatched rooms. |
| `stats_placer.py` | Predictive placement & spatial positioning | `load_statistics_excel()`, `auto_place_devices()`, `_choose_device_position()`: Pre-Quotation (threshold) & Post-Quotation (BOM quota) modes; right-side-of-door UI placement & outer-wall snapping for curtains/shutters/AC. |
| `auto_router.py` | Orthogonal cable routing & Arabic callouts | `auto_route_floor()`, `auto_place_callouts()`, `recompute_cable_geometry()`: 2-opt Manhattan KNX Bus Loop, parallel offset Aux Loop, direct screen home-runs, collision-avoided Arabic callouts. |
| `pdf_exporter.py` | Vector PDF sheet generator | `export_floor_pdf()`, `export_all_floors_pdf()`: A3/A4 Landscape layout with cropped CAD viewport (masking Exclusion Zones), dynamic Device/Cable Legends, RTL Arabic General Notes, Title Block. |
| `ui_plugin_snippet.py` | Host app integration helper | Drop-in `subprocess.Popen` launcher for `ui.py` (supports both source `.py` and frozen `.exe`). |
| `build_exe.bat` | Packaging script | PyInstaller `--onedir` / `--onefile` build targeting `NexGen_CAD_Mapper.exe`. |
| `assets/` | Bundled data & icon overrides | `Smart home statistics.xlsx` and `symbols/README.txt` (drop-in `.svg`/`.png` icon overrides). |

---

## 3. Core Data Model (`models.py`)

All spatial coordinates use **world CAD units** (Y-up in DXF/PDF normalized consistently in `FloorCanvasView` via Y-flip transform).

* **`ProjectMetadata`**: Project name, quotation #, PM, drawn by, date, company branding, ODA path, assets path, `prefer_asset_icons`.
* **`FloorSheet`** (one per floor tab in `MainWindow`):
  * `source_path`, `source_type` (`dwg` | `dxf` | `pdf`), `bounds`, `hidden_layers`.
  * **Detected/Manual Geometry**: `rooms: List[RoomZone]` (supports `bbox` and arbitrary `polygon` vertices, `source="auto"|"manual"`), `doors: List[DoorMarker]`, `walls: List[WallSegment]` (`is_outer` flag), `outer_wall_polygon: List[Tuple[float, float]]`, `exclusions: List[ExclusionZone]`.
  * **Placed Automation Layer**: `devices: List[PlacedDevice]` (tracks `symbol_key`, `quote_item_id`, `scale`, `rotation`, `room_name`, `auto_placed`), `cables: List[CableRun]` (tracks `cable_type`, `points`, `device_ids` for live drag-follow, `auto_routed`), `callouts: List[CalloutNote]` (tracks `target_device_id`, `auto_placed`).
  * `symbol_scale_world`: floor-wide base size in world units.

---

## 4. Key Engineering Pipelines & Invariants

### A. Coordinate & Layer Rendering (`canvas_widget.py`)
* CAD base geometry is batched into per-layer `QGraphicsPathItem`s for smooth zooming/panning on 20k+ segment drawings.
* Overlays use strict Z-ordering: CAD Base → Exclusion Zones → Walls & Outer Envelope → Room Zones → Door Markers → Cables → Devices → Callouts.
* **Live Drag-Follow Routing**: When `follow_routing` is enabled, `DeviceItem.itemChange(ItemPositionHasChanged)` notifies `FloorCanvasView`, which calls `recompute_cable_geometry()` in place on any `CableRun` referencing `device.instance_id` in `device_ids` (plus snapped manual cable vertices and attached `CalloutNote` leader lines).

### B. Detection Pipeline (`detectors.py` + `wall_detector.py`)
1. **Exclusions & Title Block Stripping**: Removes hidden layers, user `ExclusionZone`s, right-side title blocks/legends (`detect_title_block_x`), and nested outer sheet-frame curves (`>=86%` rim span).
2. **Room Detection**: Merges nearby same-line text tokens (excluding decimal dimension values and schedule words like `window`, `detail`, `elevation`), classifies room categories (English + Arabic), and disambiguates duplicates (`BEDROOM 1..N`).
3. **Door Detection**: Requires a `68°–112°` circular arc paired with an attached straight/rectangular leaf; pairs opposing swings into double doors.
4. **Wall & Outer-Envelope Detection**:
   * Filters structural wall weights (if multi-tier lineweights exist) or pairs parallel double-line segments within `3°` orientation buckets and auto-calibrated thickness bounds (`Wall T Min/Max`), rejecting dense hatch bars.
   * Rasterizes walls + bridged openings (`Pillow`), morphologically closes facade gaps, flood-fills exterior air, extracts the largest connected building footprint (`outer_wall_polygon`), and votes `is_outer` on every `WallSegment`.
   * Snaps `source="auto"` rooms to enclosing walls via bounded interior flood-fill (fallback: N/S/E/W wall ray-casting), never modifying `source="manual"` rooms.

### C. Placement, Routing & Callout Rules
* **Deterministic Mode (`survey_placer.py`)** vs. **Predictive Mode (`stats_placer.py`)** share `_choose_device_position()`:
  * **Wall UI (`screen_*`, `keypad_*`, `push_button_*`)**: Placed on the **right-hand interior wall** beside the room's detected boundary door.
  * **Facade/HVAC (`curtain_motor`, `shutter_motor`, `rollup_motor`, `ac_ir`)**: Snapped to the room's nearest detected **Complex Outer Wall**.
  * **Safety/Ceiling**: Corners or room centers with spiral collision avoidance, clamped inside manual room polygons when present.
* **Auto-Routing (`auto_router.py`)**:
  * `knx`: Closed 2-opt Manhattan loop from `ha_panel` through KNX loop devices and back.
  * `knx_aux`: Parallel dashed loop offset perpendicularly from `knx`.
  * `knx_direct`: Direct orthogonal home-run from every Touch Screen to `ha_panel`.
* **Auto-Callouts (`auto_router.py`)**:
  * Touch Screens & Intercom → `كابل كات 6 من الراك` + `ارتفاع 140 سم من الأرض`.
  * Keypads & Push Buttons → `ارتفاع 140 سم من الأرض`.
  * Access Points → `كابل كات 6 من الراك`.

### D. Vector PDF Export (`pdf_exporter.py`)
* Renders crisp ReportLab vector paths (no raster screenshot blur for CAD/PDF vectors).
* Masks out `ExclusionZone`s and auto-crops the viewport to active floor geometry.
* Shapes all Arabic text via `arabic_reshaper` + `python-bidi` (`get_display`) using an embedded/system Arabic-capable TTF font.
* Dynamically builds the **Device Legend** and **Cable Legend** to list *only* items present on the exported sheet.

---

## 5. Host App Integration & Dependencies

* **Dependencies (`requirements.txt`)**: `PyQt6`, `ezdxf`, `pdfplumber`, `pypdfium2`, `openpyxl`, `Pillow`, `reportlab`, `arabic-reshaper`, `python-bidi`.
* **External Optional Tool**: **ODA File Converter** (auto-detected in `Program Files\ODA` or user-configured via UI) for headless `.dwg` → `.dxf` conversion.
* **Host Launch (`ui_plugin_snippet.py`)**:
  ```python
  subprocess.Popen([sys.executable, "nexgen_cad_mapper/main.py", "--theme", theme])
  ```
  (or `NexGen_CAD_Mapper.exe --theme <dark|light>` when frozen via `build_exe.bat`).

---

## 6. Recommended Guidelines for Future AI / Developer Iterations

1. **Preserve Dual-Mode Rendering Parity**: Any new symbol added to `symbols.py` must be implemented in both `draw_symbol_qt()` and `draw_symbol_reportlab()` so canvas previews and exported vector PDFs remain 1-to-1.
2. **Never Overwrite Manual User Work**: Auto-detectors and auto-placers must always preserve `source="manual"` rooms, `auto_placed=False` devices/callouts, and `auto_routed=False` cables.
3. **Keep `.ngmap` Backwards-Compatible**: Always use `.get(key, default)` in `models.py` `from_dict()` methods when adding new fields.
4. **Keep PyQt6 Isolated**: Never import `customtkinter` inside `nexgen_cad_mapper`—all communication with the host app happens via CLI arguments and shared files.