# Arc CAD Automation Mapper

[![Release](https://img.shields.io/github/v/release/ArcRobotics/Samrt_Home_CaD_Planner?display_name=tag&style=flat)](https://github.com/ArcRobotics/Samrt_Home_CaD_Planner/releases)
[![Build](https://img.shields.io/github/actions/workflow/status/ArcRobotics/Samrt_Home_CaD_Planner/ci.yml?branch=master&label=build&style=flat)](https://github.com/ArcRobotics/Samrt_Home_CaD_Planner/actions)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-3776AB?style=flat)](https://www.python.org/)
[![GUI](https://img.shields.io/badge/GUI-PyQt6-41CD52?style=flat)](https://www.riverbankcomputing.com/software/pyqt/)
[![3D](https://img.shields.io/badge/3D-Three.js%20%7C%20glTF%202.0-EB622E?style=flat)](https://threejs.org/)
[![Last Commit](https://img.shields.io/github/last-commit/ArcRobotics/Samrt_Home_CaD_Planner?style=flat)](https://github.com/ArcRobotics/Samrt_Home_CaD_Planner/commits/master)

PyQt6 desktop application and pure-data automation pipeline by **Arc (ArcRobotics)** for converting smart-home quotations, survey sheets, and architectural floor plans (`.pdf`, `.dxf`, `.dwg`) into vector shop drawings (A3/A4 PDF) and interactive 3D white-wall previews.

---

## Overview

Arc CAD Automation Mapper ingests:

- **Quotation PDFs** (priced 7-column and unpriced 5-column formats, including multi-unit splitting per apartment or floor).
- **Survey Sheets** (PDF/XLSX) for deterministic room-by-room device placement, with a finite zone selector locked to the active survey floor when loaded.
- **Architectural Floor Plans** (`.pdf`, `.dxf`, `.dwg`) with bulge-to-arc recovery, dimension filtering, structural wall extraction, outer envelope detection, and offline OCR fallback for stroke-rendered room labels.
- **Residential Statistics Workbook** (`Smart home statistics.xlsx`) for probabilistic placement when no survey sheet is provided.

Outputs include:

- Vector **A3 / A4 shop drawings (PDF)** with 1:1 CAD symbol parity, orthogonal exclusion-aware cable routing (`knx`, `knx_aux`, `knx_direct`, `cat6`, `speaker`), title blocks, and device legends.
- **Interactive 3D White-Wall Preview** (`preview_3d.py`) featuring real-world extruded walls with doorway lintels, wall-snapped 3D hardware shapes for all 41 catalog devices, a click-to-focus inspector, and a component scale slider.
- **3D Component Gallery** turntable showroom inspecting all 41 real-scale component shapes across 8 categories, plus a pure-Python **glTF 2.0 (`.glb`)** binary exporter.

---

## Key Features

- **41-Symbol Catalog (`symbols.py`, `canvas_widget.py`):** Touch screens (4", 8", 10.36", 12"), KNX keypads, curtain/shutter/blind motors, HVAC/IR controls, presence/PIR/smoke/gas/flood sensors, motorized water and gas valves, indoor/outdoor CCTV, NVR, PoE switch, aggregated network rack, intercom, smart door lock, central and standalone audio systems.
- **Auto-Routing (`auto_router.py`):** Hanan-grid orthogonal routing avoiding exclusion zones and respecting the outer-wall boundary, with dynamic 2-opt/Or-opt-1 crossing elimination on device drag.
- **Deterministic Survey Placement (`survey_parser.py`, `survey_placer.py`):** Multi-apartment/multi-floor parsing, duplicate zone tracking, and finite locked room dropdowns.
- **Offline OCR Fallback (`ocr_adapter.py`):** Pluggable `RoomOCRProvider` defaulting to local Tesseract OCR (`tesseract-ocr`) for stroke-rendered DXF text layers.
- **Dual Brand Theme (`theme.py`):** Dark (Atomica Orange `#EB622E` / Graphite `#1F2329`) and Light (PMI Violet `#4F17A8` / Aqua `#05BFE0`) stylesheets.
- **Project Persistence:** Saves `.arcmap` files while keeping `.ngmap` backwards compatibility.

---

## Architecture

The codebase maintains a strict zero-PyQt6 boundary across all core, perception, and engine modules (enforced automatically by AST inspection in `tests/test_golden_samples.py`) to keep the core portable for future Rust/PyO3 (`arc-cad-core`) migration.

| Layer | Modules | Role |
| :--- | :--- | :--- |
| Data & Catalog | `models.py`, `symbols.py`, `components_3d.py`, `keybindings.py` | Pure-data schemas, 41 2D symbols, 41 3D shapes, glTF 2.0 `.glb` exporter, configurable keymap |
| Ingestion & Perception | `cad_loader.py`, `detectors.py`, `wall_detector.py`, `ocr_adapter.py` | PDF/DXF vector parsing, bulge arc recovery, doors, walls, envelope, scale, OCR |
| Parsers | `quote_parser.py`, `survey_parser.py` | Multi-unit quotation and survey sheet extraction |
| Engines | `survey_placer.py`, `stats_placer.py`, `auto_router.py`, `preview_3d.py` | Placement, orthogonal routing, 3D white-wall and gallery HTML generation |
| Export & Desktop UI | `pdf_exporter.py`, `canvas_widget.py`, `main_window.py`, `theme.py`, `main.py` | ReportLab PDF export and PyQt6 interactive CAD shell |

---

## Quick Start

### 1. Install Dependencies

Requires Python 3.10+. For offline stroke-text OCR, install `tesseract-ocr` on your system PATH.

```bash
git clone https://github.com/ArcRobotics/Samrt_Home_CaD_Planner.git
cd Samrt_Home_CaD_Planner
pip install -r requirements.txt
```

Optional for running the automated test suite:

```bash
pip install pytest
```

### 2. Run the Desktop Application

```bash
python main.py
```

Inside the toolbar:

- **`Export PDF` / `All PDF`** generates vector shop drawings.
- **`3D View`** exports and opens the interactive 3D white-wall preview for the active floor (auto-runs wall detection if walls are not yet extracted).
- **`3D Gallery`** opens the standalone turntable showroom for all 41 3D component shapes.

### 3. Run Syntax Checks and Tests

```bash
python3 -m py_compile *.py
pytest -v tests/
```

### 4. Export Standalone `.glb` 3D Component Assets

All 41 procedural 3D hardware shapes can be exported as standard glTF 2.0 binary (`.glb`) files compatible with Blender, Three.js, Windows 3D Viewer, and Bevy/Rust:

```bash
python3 -c "from components_3d import export_all_components_glb; print(len(export_all_components_glb('assets/models_3d')))"
```

Custom artist-made `.glb` overrides placed at `assets/models_3d/<symbol_key>.glb` are automatically discoverable via `find_custom_glb_overrides()`.

---

## 3D Viewer & Component Gallery

The exported HTML viewer (`preview_3d.py`) provides two modes from a top-center switcher:

1. **Floor Plan 3D:** Extruded matte-white walls with doorway cutouts, framed architectural windows (pairing aligned interior curtains and exterior shutters onto one shared window), exterior-mounted shutters facing outward, framed walnut entry doors with smart mortise locks, automatic 3D staircases inside highlighted stair zones, and wall-snapped 3D devices (including Split Unit AC, Amazon Echo Dot, Denon + B&W 5.1 Home Cinema, and micro-perforated ceiling speakers). Includes **Orbit / Pan** toggle (plus Right-click, Middle-click, Shift-drag, and Arrow/WASD panning), **Wall Height** (`2.2m` to `4.5m`), and **Device Scale** (`1.0x` to `3.0x`) sliders.
2. **3D Component Gallery:** Category-filtered catalog (`Touch Screens`, `KNX Keypads`, `Motors & Shading`, `Sensors & Safety`, `CCTV & Security`, `Audio & AV`, `Panels & Network`, `Entry & Power`) on an interactive turntable plinth with millimeter dimension readouts and panning support.

Rendering uses **Three.js WebGL** (loaded via ES module `<script type="importmap">` with PBR materials, soft shadows, floating room-label sprites, and procedural `CanvasTexture` screen/keypad/grille/wood/AC faces) when available, and automatically falls back to a built-in zero-dependency **Offline Canvas 3D** multi-part renderer with backface culling when offline or without WebGL.

In the desktop UI, the **Rooms, Layers & Detection** sidebar tab is wrapped in a scrollable area with individually collapsible sections (`Highlight & Name Room Boundaries`, `Exclusion Areas`, `Auto-Detection`, and `CAD Layers`) so controls remain readable at any window height.

---

## Keyboard Shortcuts

Shortcuts are fully customizable via **`Edit -> Keyboard Shortcuts / Key Mapping...`** and saved automatically to `~/.arc_cad_mapper_keys.json` with live conflict detection.

| Default Shortcut | Action |
| :--- | :--- |
| `B` | Draw Room Rectangle |
| `L` | Draw Room Polyline |
| `E` | Draw Exclusion Area |
| `V` or `Esc` | Select Mode |
| `R` | Rotate Selected (45 deg) |
| `Shift+R` | Rotate Selected Fine (15 deg) |
| `+` / `=` / `]` | Enlarge Selected Symbols (or All Symbols if none selected) |
| `-` / `_` / `[` | Shrink Selected Symbols (or All Symbols if none selected) |
| `Del` / `Backspace` | Delete Selected |
| `F` | Fit Floor Plan to View |
| `H` | Toggle Dimension Visibility |
| `D` | Run Room / Door / Wall Detection |
| `3` | Open 3D White-Wall Preview |
| `4` | Open 3D Component Gallery |
| `Ctrl+P` | Auto-Place Devices |
| `Ctrl+R` | Auto-Route Cables |
| `Ctrl+S` | Save Project |
| `Ctrl+O` | Open Project |
| `Ctrl+E` | Export Active Floor PDF |

---

## CI/CD & Releases

The GitHub Actions workflow in `.github/workflows/ci.yml` runs on every push and pull request targeting `master` or `main`:

- Installs `tesseract-ocr` and core Python dependencies on Ubuntu (Python 3.12).
- Runs `python3 -m py_compile *.py` and `pytest -v tests/`.
- On pushed version tags matching `v*`, extracts the corresponding section from `CHANGELOG.md` and creates or updates the GitHub Release automatically.

---

## Documentation

- [CHANGELOG.md](CHANGELOG.md) -- Release history and iteration notes
- [Arc_CAD_Planner_Architecture_Plan.pdf](Arc_CAD_Planner_Architecture_Plan.pdf) -- Architecture blueprint and future Rust migration plan
- [arc_cad_mapper_architecture_specification.md](arc_cad_mapper_architecture_specification.md) -- Technical specification
