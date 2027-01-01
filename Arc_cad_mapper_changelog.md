# Changelog — NexGen CAD Automation Mapper (`nexgen_cad_mapper`)

All notable changes to the **NexGen CAD Automation Mapper** PyQt6 plugin are documented in this file.

---

## [1.4.0] — Manual Room Boundaries, Right-of-Door Placement & Live Routing Follow

### Added
- **Interactive Room Boundary Highlighting (`Room Rect` & `Room Poly`):**
  - Draw rectangular room zones via click-and-drag (`Room Rect`) or trace irregular / L-shaped room boundaries using multi-point polygons (`Room Poly`).
  - Hold `Shift` while tracing polygons for orthogonal horizontal/vertical wall snapping; press `Backspace` to undo the last vertex; close via start dot, right-click, double-click, or `Enter`.
  - Instant **Name Highlighted Room Zone** dialog pre-populated with standard room names and room names parsed from the active Survey Sheet, with automatic category mapping (`master_bedroom`, `bedroom`, `reception`, `kitchen`, `bathroom`, etc.).
  - Double-click any room boundary (or use **Rename Selected Room**) to rename it anytime; press `Del` to remove.
  - Manually highlighted rooms (emerald overlay) are preserved across **Detect** re-runs and suppress overlapping auto-detected boxes.
- **Direct Numeric Size Text Boxes:**
  - Added an inline `Size:` numeric text box on the top toolbar between `-` and `+` for exact CAD unit entry.
  - Replaced right-panel spinboxes with direct numeric text boxes for **Item Size (Units)** and **Selected Scale** (`0.20x – 6.00x`), synced bidirectionally with quick-scale buttons.
- **Live Routing Follow When Dragging Devices:**
  - Added a **`Follow Routing`** checkbox on the top toolbar (synced with the left Cable Routing panel, enabled by default).
  - Auto-routed cables (`knx`, `knx_aux`, `knx_direct`) store live device topology (`device_ids`) so dragging any routed device or the **HA Panel** updates orthogonal `QPainterPath` geometry in real time without scene flicker.
  - Manually drawn cables snapped to devices and auto-placed Arabic callout leader lines also follow devices when `Follow Routing` is enabled.

### Improved
- **Right-Side-of-Door Auto-Placement (`stats_placer.py`):**
  - Updated `_choose_device_position` (used by both Deterministic Survey and Predictive Statistics modes) to detect each room's boundary door, compute inward entry direction, and place **Keypads**, **Touch Screens**, and **Push Buttons** on the right-hand interior wall beside the doorway.
  - Auto-placed devices strictly respect manually highlighted polygon/rectangle room boundaries.
- **Room Label Recognition (`detectors.py`):**
  - Added `\brec\.?\b` pattern matching so abbreviated CAD labels like `Rec` auto-detect as `reception`.

---

## [1.3.0] — Exclusion Areas & Deterministic Survey Sheet Engine

### Added
- **Interactive `Exclude Area` Tool (`canvas_widget.py`, `pdf_exporter.py`):**
  - Drag red hatched exclusion rectangles over unwanted CAD clutter (window schedules, elevations, extra floor plans, or legends).
  - Immediately purges detected rooms and doors inside excluded regions and skips them on future **Detect** runs.
  - Masks excluded CAD vectors on **Fit** and **PDF Export**, auto-cropping the viewport tightly to the active floor plan.
  - Persists exclusion rectangles inside `.ngmap` project files.
- **Deterministic Survey Sheet Mode (`survey_parser.py`, `survey_placer.py`):**
  - Added **Load Survey** (`.pdf` and `.xlsx`) and a dedicated **Survey Sheet** tab displaying parsed floors, rooms, lighting-line counts, and exact device quantities.
  - Supports Single-Floor Matrix, Multi-Floor Matrix, Stacked-Floor Matrix, and Spatial Survey Sheet formats (including fragmented vertical floor labels).
  - One-click **Create Floor Tabs** to generate matching floor tabs automatically.
  - Deterministically maps survey rooms to detected CAD rooms (exact match → category + number → token overlap → category fallback), places exact per-room device quantities, syncs with quotation BOM counters, and stages any unmatched rooms neatly at the bottom-left edge.
- **New Component Symbols:**
  - Added `door_sensor`, `siren`, `piano_stairs`, and `outdoor_speaker` icons in both Qt `QPainter` and ReportLab PDF export.

### Fixed
- **Non-Room Schedule Filtering (`detectors.py`):**
  - Automatically rejects architectural schedule/detail labels (`window`, `door`, `detail`, `elevation`, `section`, `schedule`, `curtain`, `shutter`, `frame`, `شباك`, `باب`, `قطاع`, `واجهة`) so labels such as `MASTER BEDROOM WINDOW` are never falsely detected as rooms.

---

## [1.2.0] — Statistical Auto-Placement, Auto-Routing & Arabic Callouts

### Added
- **Statistical Auto-Component Placement (`stats_placer.py`):**
  - Integrated `Smart home statistics.xlsx` (bundled in `assets/`) with support for loading custom `.xlsx` probability tables.
  - **Pre-Quotation Mode:** Places room devices exceeding a configurable probability threshold (`10%–100%`, Upper Bound or Midpoint scoring) immediately after room detection.
  - **Post-Quotation Mode:** Distributes remaining quoted BOM quantities across detected rooms in descending probability order while updating live **Floor / Left** counters.
  - Automatic duplicate room numbering (`BEDROOM 1..4`, `BATHROOM 1..3`) and spiral collision avoidance.
- **11 New Component Icons:**
  - Added `12" Screen`, `Access Point (AP)`, `Shutter Motor`, `Roll-Up Motor`, `Dry Contact`, `Heating / Thermostat`, `Gas Valve`, `Smoke Sensor`, `AV Amplifier`, `Home Cinema`, and `Voice Hub (Alexa)`.
- **Automatic Orthogonal Cable Routing (`auto_router.py`):**
  - **Main KNX Bus Loop (`knx`):** 2-opt optimized closed 90° Manhattan loop visiting KNX devices and returning to the **HA Panel**.
  - **Parallel Auxiliary Loop (`knx_aux`):** Dashed parallel loop offset alongside the KNX Bus Loop.
  - **Direct Screen Home-Runs (`knx_direct`):** Dedicated orthogonal KNX wire from each Touch Screen (`4"`, `8"`, `10"`, `12"`) straight to the **HA Panel**.
  - Auto-populates routed cable types in the exported PDF **Cable Legend**.
- **Automatic Arabic Callout Placement (`auto_router.py`):**
  - Generates collision-avoided draggable callouts with leader lines:
    - **Touch Screens & Intercom:** `كابل كات 6 من الراك` and `ارتفاع 140 سم من الأرض`.
    - **Keypads & Push Buttons:** `ارتفاع 140 سم من الأرض`.
    - **Access Points:** `كابل كات 6 من الراك`.
  - Tracks auto-generated items separately so **Clear Auto** resets them without affecting manual placements.

---

## [1.1.0] — Door Detection Overhaul, Bulk Layer Controls & Component Scaling

### Fixed
- **False-Positive Door Overlays (`cad_loader.py`, `detectors.py`, `canvas_widget.py`):**
  - Excluded legend/lock/symbol/title blocks (such as `Door Lock`) from door block detection and stopped synthesizing arc radii from block scale.
  - Auto-excluded right-side Legend / Title-Block tables from door scanning.
  - Replaced oversized world-scaled orange circles with fixed-pixel cosmetic hinge pins and thin dashed arcs (amber for single doors, green for double doors).

### Added
- **Geometry-Verified Door Detection (`detectors.py`):**
  - Enforces `68°–112°` circular arc + attached straight/rectangular door leaf for **Single Swing Doors**, and automatically pairs opposing swings into **Double Swing Doors**.
  - Added toolbar toggles for **Doors** / **Rooms**, individual `Del` removal, **Clear Doors / Clear Rooms**, and **Door R Min / Max** controls.
- **Bulk Layer Management (`main_window.py`):**
  - Added **Show All**, **Hide All**, **Invert**, **Hide Clutter (Hatch / Dim / Furniture)**, and a live **Filter Layers** search bar.
- **Component Scaling (`main_window.py`, `canvas_widget.py`, `pdf_exporter.py`):**
  - Added floor-wide resizing (`Size -` / `Size +`, `-20%` / `+20%`) and per-component scaling (`[` / `]` or `-` / `+` on selected items), carried over to exported vector PDFs.

---

## [1.0.0] — Initial Release (`nexgen_cad_mapper`)

### Added
- **Core PyQt6 Plugin Architecture:**
  - Standalone companion app (`main.py`, `main_window.py`) with Dark Navy/Electric Yellow & Light themes, `.ngmap` project save/load, and drop-in `subprocess.Popen` integration snippet (`ui_plugin_snippet.py`) plus PyInstaller build script (`build_exe.bat`).
- **Multi-Format Floor Plan Loader (`cad_loader.py`):**
  - `.dwg` (headless **ODA File Converter** → `.dxf`), `.dxf` (`ezdxf` with `INSERT` block expansion), and `.pdf` (vector extraction via `pdfplumber` with `pypdfium2` high-DPI raster fallback).
- **Quotation PDF Parser (`quote_parser.py`):**
  - Parses Panasonic KNX quotation tables, flags optional rows, maps S/N and model numbers to symbols, groups DIN-rail gear into the floor **HA Panel**, and tracks multi-floor **Quoted / Floor / Left** quotas.
- **Interactive CAD Canvas & Dual-Mode Symbols (`canvas_widget.py`, `symbols.py`):**
  - Zoomable/pannable `QGraphicsView` with click-to-place, rotate (`R`), drag, cable polylines, and bilingual callouts.
  - Loads custom `.svg`/`.png` assets from `assets/symbols/` with crisp programmatic vector fallback.
- **Auto Room & Door Detection (`detectors.py`):**
  - English & Arabic room label detection and initial CAD door swing detection with Snap-to-Door assist.
- **Vector PDF Exporter (`pdf_exporter.py`):**
  - Exports A3/A4 Landscape vector sheets (single floor or multi-page all-floors) with dynamic **Device Legend**, **Cable Legend**, RTL Arabic **General Notes (`تعليقات عامة`)** via `arabic_reshaper` + `python-bidi`, and **Title Block**.