# Changelog — NexGen CAD Automation Mapper

All notable changes to the **NexGen CAD Automation Mapper** PyQt6 plugin are documented in this file.

## [1.8.0] - 2026-12-31
### Added
- **Dynamic Loop Re-Ordering & Uncrossing on Drag (`auto_router.py`, `canvas_widget.py`, `main_window.py`):**
  - Dragging any routed device now runs monotonic **2-opt uncrossing + Or-opt-1 node relocation** starting from the current loop sequence (with synced `knx` and `knx_aux` `device_ids`), automatically swapping visit order (e.g., routing AC before or after Shutter) whenever it eliminates a crossing or shortens total cable length—without flicker.
  - Added orthogonal crossing-minimization in `_route_pair_orthogonal()` so L-elbow orientation (`H-first` vs `V-first`) actively picks the non-crossing corner against already-routed segments.
  - Added an **Auto-Reorder Loop to Eliminate Crossings on Drag** checkbox (checked by default) under **Cable Routing**.

### Fixed
- **Strict Complex Outer-Wall Boundary Routing (`auto_router.py`):**
  - Upgraded `_route_pair_orthogonal()` so leaving `floor.outer_wall_polygon` carries a near-hard barrier (`1e6 + 500×len`, multi-sample segment verification + inward wall buffer) rather than a weak `2.8×` penalty. When an `ExclusionZone` touches an outer wall (such as a shaft beside Bathroom 1), both the green KNX Bus loop and dashed orange Auxiliary loop now cleanly branch 90° around the **interior** side of the exclusion instead of hugging or crossing outside the complex boundary.
  - Updated `_offset_polyline()` so Auxiliary Loop offset vertices also check `outer_wall_polygon` and flip/clamp inward, guaranteeing zero spillover outside the complex perimeter.

## [1.7.1] - 2026-12-31
### Fixed
- **Disconnected Device Wiring Bug (`auto_router.py`):** Fixed `_collapse_collinear()` deleting 180-degree hairpin reversal vertices when a dragged or placed device sat collinearly off to one side of its neighboring elbow (such as dragging a Shutter icon left toward an outer wall while the horizontal leg exited right). Collinear collapsing now checks forward direction strictly (`(bx-ax)*(cx-bx) > 0` / `(by-ay)*(cy-by) > 0`) and never removes pinned device coordinates.
- **Smarter Orthogonal Elbow Lookahead & Aux U-Turn Cap (`auto_router.py`):** `_manhattan_path()` now looks one device ahead to choose non-backtracking 90-degree corners directly through each device, and `_offset_polyline()` emits a clean squared U-turn cap on unavoidable 180-degree spurs so the Parallel Auxiliary Loop stays connected cleanly around every device.
- **Auto-Heal Loop on Device Delete (`canvas_widget.py`):** Deleting a routed device while `Follow Routing` is enabled immediately strips its ID and heals the KNX and Auxiliary loops cleanly across the remaining devices.

## [1.7.0] - 2026-12-31
### Added
- **Exclusion-Aware Orthogonal Cable Routing (`auto_router.py`):** Replaced naive 1-elbow L-routing with a fast Hanan-grid Dijkstra orthogonal obstacle router (`_route_pair_orthogonal`). The Main KNX Bus Loop, Parallel Auxiliary Loop (`knx_aux`), Direct Screen Home-Runs (`knx_direct`), and live drag-follow updates strictly detour around every `ExclusionZone` (preferring interior paths inside `outer_wall_polygon`) so neither main bus wires nor parallel auxiliary wires ever cross excluded regions.
- **Instant Live Re-Routing on Exclusion Changes (`canvas_widget.py`, `main_window.py`):** Drawing or deleting an `ExclusionZone` immediately re-routes all topology-linked cables around the updated exclusion boundaries and clears trapped auto callouts.
- **Auto-Placement & Auto-Callout Exclusion Guard (`stats_placer.py`, `auto_router.py`):** Auto-placed devices and Arabic callouts strictly avoid every `ExclusionZone`.

### Fixed
- **Airtight Excluded-Area Stripping on PDF Export (`pdf_exporter.py`):**
  - Fixed a `NameError` in `compute_active_bounds()` when `floor.exclusions` was non-empty (missing `hide_dimensions` argument).
  - Geometrically clips every CAD line, polyline, and cable segment against masked `ExclusionZone` rectangles (Liang-Barsky segment subtraction), paints opaque white knockout masks over excluded zones (removing partial arcs, circles, and raster pixels), excludes devices/callouts inside excluded zones from both drawing and Device Legend, and never exports the UI-only red hatched `EXCLUDED` overlay.

## [1.6.0] - 2026-12-31
### Added
- **Dimension Tagging & Removal (`cad_loader.py`, `wall_detector.py`, `canvas_widget.py`, `pdf_exporter.py`):** Automatically tags DXF `DIMENSION` / `*D*` blocks and geometrically detects PDF/exploded-DXF dimension text, dimension lines, 45° tick slashes, and extension lines (`VectorSegment.is_dimension`). Dimension lines and diagonal furniture hatches are skipped 100% during wall detection, and a new **`Hide Dims`** toolbar toggle + checkbox hides dimensions on both the CAD canvas and exported vector PDFs.
- **Two-Pass Facade-Sealed Outer Wall Detection (`wall_detector.py`):** Interior wall extraction stays strictly on structural walls (eliminating furniture & dimension lines inside rooms like Bedroom 1 & Dressing), while facade window/railing segments seal the exterior envelope and full-sheet title-block vertical dividers are stripped cleanly.
- **Strict Property-Boundary Containment (`stats_placer.py`, `survey_placer.py`, `auto_router.py`):** Every auto-placed device (Pre-Quotation, Post-Quotation, Deterministic Survey Sheet, HA Panel, and staged unmatched survey rooms) is clamped strictly inside `floor.outer_wall_polygon` so zero components ever place outside the villa/apartment perimeter.
- **Automatic Drawing Scale Detection & Manual Scale Presets (`wall_detector.py`, `main_window.py`):** Auto-computes `units_per_meter` from dimension-line consensus (e.g., `43.55 u/m` on `F-INAL1 ENG JHON2.pdf`), DXF `$INSUNITS`, door radii, or outer-wall thickness, sizing icons (`0.36 m` default) and Arabic callouts proportionally. Includes Right Panel presets (`Auto`, `DXF m/cm/mm`, `PDF 1:25/1:50/1:100`) and direct `u/m` + `Icon (m)` inputs.
- **Ask for HA Panel Placement Before Auto-Place & Auto-Route (`canvas_widget.py`, `main_window.py`):** Prompts to click directly on the floor plan to place the Main HA Panel (auto-resuming Auto-Place & Auto-Route immediately on click) or auto-place inside the building.
- **Rotatable & Resizable Callouts (`canvas_widget.py`, `models.py`, `pdf_exporter.py`):** Upgraded callouts to `CalloutGraphicsItem` with `CalloutNote.rotation` and world-unit `font_size`; select any callout and press **`R`** (or `Shift+R` for 15°) to rotate and **`+` / `-`** (or `[` / `]`) to resize, with full `.ngmap` persistence and 1-to-1 vector PDF export.

## [1.5.0] - 2026-12-30
### Added
- **Architectural Wall Detection (`wall_detector.py`):** Multi-angle parallel double-line wall detector (0°, 90°, 45°, angled bay walls) with automatic CAD/PDF lineweight tiering (prioritizing structural wall strokes over furniture/dimension/plant hairlines), explicit wall-layer support, dense hatch-stripe rejection, and sheet-frame/title-block exclusion.
- **Complex (Villa / Apartment) Outer-Wall Envelope:** Padded occupancy-grid morphological gap closing + exterior flood-fill isolates the main building footprint, traces a simplified perimeter polygon (`outer_wall_polygon`), and classifies every wall as **Complex Outer Wall** (`is_outer=True`) vs. **Interior Partition Wall** (`is_outer=False`).
- **Wall-Snapped Auto Room Polygons:** Expands auto-detected room zones to their enclosing walls via doorway-bridged flood-fill (with building-clamped ray-cast fallback and full protection for manual rooms).
- **Outer-Wall-Aware Auto-Placement:** Curtain, Shutter, Roll-Up, and AC IR devices snap to the room's nearest detected Complex Outer Wall.
- **Toolbar & Layer Controls:** Added **`Walls`** and **`Outer Wall`** toolbar toggles, **Wall T Min / Max** override spinboxes, **Snap Auto-Detected Rooms to Detected Walls** checkbox, **Clear Walls** button, and individual wall/envelope selection + `Del` removal.
- **Project Persistence:** `walls` and `outer_wall_polygon` serialize cleanly in `.ngmap` files.

### Fixed
- **Room Name Cleanup (`detectors.py`):** Excluded decimal dimension tokens (e.g., `2.39`, `06.2`, `1.60`, `53.0`) from merging into room names, improved `MASTER BEDROOM` baseline merging, added `lundry` room alias, and refined right-side engineering title-block cutoff detection.

## [1.4.0]
### Added
- Interactive Room Highlighting (`Room Rect` & `Room Poly` with `Shift` orthogonal snap, `Backspace` undo, double-click rename, Survey Sheet name suggestions).
- Right-Side-of-Door auto-placement for Keypads, Touch Screens, and Push Buttons.
- Direct numeric `Size:` text boxes (toolbar + right panel) and `Selected Scale` text box.
- Live `Follow Routing` checkbox on drag for linked KNX Bus Loop, Parallel Auxiliary Loop, Direct Screen Home-Runs, snapped manual cables, and callout leader lines.

## [1.3.0]
### Added
- Deterministic Survey Sheet Mode (`survey_parser.py`, `survey_placer.py`) alongside Predictive Statistics Mode, supporting all NexGen PDF matrix/spatial survey formats and `.xlsx`.
- Interactive `Exclude Area` tool (purges rooms/doors/walls inside zone and crops/masks exported PDFs) plus automatic non-room schedule filtering (`... WINDOW`, `... DETAIL`).

## [1.2.0]
### Added
- Statistical Auto-Placement (`stats_placer.py`) using bundled `Smart home statistics.xlsx` (Pre-Quotation & Post-Quotation modes) + 11 new component icons.
- Automatic Cable Routing (`auto_router.py`): 2-opt orthogonal KNX Bus Loop, Parallel Auxiliary Loop, and Direct Screen Home-Runs, displayed in PDF Cable Legend.
- Automatic Arabic Callouts (`ارتفاع 140 سم من الأرض` & `كابل كات 6 من الراك`) with draggable leader lines.

## [1.1.0]
### Fixed & Added
- Strict CAD single & double swing door detection (arc + attached leaf) with fixed-pixel cosmetic hinge pins.
- Hide All / Show All / Invert / Hide Clutter / Search Filter layer controls.
- Floor-wide and per-selected-component resizing (`[` / `]`).

## [1.0.0]
### Added
- Initial PyQt6 companion plugin for `.dwg` (ODA File Converter), `.dxf` (`ezdxf`), and `.pdf` floor plans, Panasonic KNX quotation PDF parsing, multi-floor tabs, dual-mode SVG/PNG assets + crisp programmatic vector symbols, and A3/A4 vector PDF export with RTL Arabic notes and Title Block.
