# Changelog — Arc CAD Automation Mapper

All notable changes to the **Arc CAD Automation Mapper** (formerly NexGen CAD Automation Mapper) PyQt6 plugin are documented in this file.

## [2.5.0] - 2027-01-01
### Fixed
- **Borderless DXF & Multi-Segment Wall Detection (`wall_detector.py`):**
  - Restricted geometric sheet-rim / full-sheet border line rejection strictly to PDF sources (and raised the full-sheet divider threshold from `84%` to `95%`), preventing continuous outer walls on borderless DXF floor plans from being deleted.
  - Replaced single-partner `best_j` pairing with **interval-covering multi-partner pairing** (`_subtract_intervals()`), prioritizing tightest true wall thicknesses first so one continuous wall line can pair with multiple disjoint opposite room segments without creating cross-shaft double walls.
  - Excluded `DOORS` / `WINDOWS` opening layers from wall pairing (preventing door leaves and glazing hairlines from becoming fake walls or inflating `active_bounds` with off-plan window details) while still adding nearby `WINDOWS` segments to `facade_seal` for accurate `outer_wall_polygon` extraction.
  - Removed the `16`-vertex `LWPOLYLINE` cap and expanded default `t_max` to `0.032 * active_span` so longer multi-vertex wall polylines and compact structural columns detect cleanly.
- **3D WebGL Loading & Offline Canvas 3D Wall Geometry (`preview_3d.py`):**
  - Added `<script type="importmap">` mapping `three` and `three/addons/` so `OrbitControls.js` resolves properly in browsers and **Three.js WebGL** activates reliably instead of falling back silently.
  - Fixed CCW outward winding on all 5 faces of `wallBoxFaces()`, added exact screen-space backface culling (`signedArea >= 0`) and slight top-cap depth bias in `renderFallback()`, and stroked outer perimeter edges of sliced wall top caps to eliminate gray slice stripes and inverted walls.
- **Mnemonic Underscore Titles (`main_window.py`):** Escaped `&` as `&&` in `CollapsibleSection` headers and `QGroupBox` titles (`Standard, Survey && Statistics Icons`, `Cable Routing && Automatic Callouts`, `Component Sizing && Symbol Engine`).

### Added
- **3D WebGL Room Labels (`preview_3d.py`):** Added floating 2D `CanvasTexture` `THREE.Sprite` room labels inside `zoneGroup` so room names display in WebGL mode when `Zones & Labels` is enabled.
- **Collapsible & Scrollable Left Panel (`main_window.py`, `theme.py`):** Added reusable `CollapsibleSection` widget styled in both Dark and Light themes (`QToolButton#CollapsibleHeader`, `QFrame#CollapsibleBody`, `QScrollArea`) and wrapped the `Rooms, Layers & Detection` tab in a vertical `QScrollArea` with 4 collapsible sections (`Exclusion Areas` collapsed by default), usable minimum heights for `self.lst_layers` (`130px`) and Door/Wall spinboxes (`24px`), and bottom packing stretch.
- **Self-Contained v2.5.0 Test Suite (`tests/test_ci_v25.py`):** Covers borderless multi-segment wall pairing with opening-layer filtering, `Partment_No34.dxf` regression checks, 3D importmap + `THREE.Sprite` + backface culling checks, and `CollapsibleSection` / `QScrollArea` AST & theme QSS checks.

## [2.4.0] - 2027-01-01
### Added
- **Pure-Data Key Mapping Engine (`keybindings.py`):** Added zero-PyQt6 configurable shortcut catalog (`ACTION_SPECS`, 19 conflict-free actions across 4 categories), canonical sequence normalization (`normalize_key_sequence()`), conflict detection (`find_conflicts()`), alias matching (`match_action()`), and per-user JSON persistence (`~/.arc_cad_mapper_keys.json`).
- **Keyboard Shortcuts / Key Mapping Dialog (`main_window.py`):** Added interactive `KeyMappingDialog` (`Edit -> Keyboard Shortcuts / Key Mapping...`) with a 4-column table, `QKeySequenceEdit` capture controls, per-row `Clear`, live red conflict highlighting that disables `Save Shortcuts`, `Reset to Defaults`, and `Cancel`.
- **Native 6-Menu `QMenuBar` (`main_window.py`):** Added `File`, `Edit`, `Floor`, `Automation`, `View`, and `Help` menus, including `Export All 3D Components (.glb)...` (`on_export_all_glb()`), `About` (`on_about_dialog()`), and `aboutToShow` synchronization for checkable actions (`Follow Routing`, `Rooms`, `Doors`, `Walls`, `Outer Wall`, `Hide Dimensions`). Shortcut hints render as tab-aligned text without `QAction.setShortcut()` so single-key shortcuts never intercept typing inside text inputs.
- **Menu & Key-Capture Theme Rules (`theme.py`):** Styled `QMenuBar`, `QMenu`, `QMenu::separator`, and `QKeySequenceEdit` for both Dark and Light themes.
- **Self-Contained v2.4.0 Test Suite (`tests/test_ci_v24.py`):** Validates conflict-free defaults (`R`/`Shift+R` rotate, `B` room rect), normalization/conflict detection/JSON persistence, custom remapping and alias matching, Dark/Light menu theme rules, and `main_window.py` AST symbols.

### Changed
- **Default Shortcut Layout (`keybindings.py`, `canvas_widget.py`, `main_window.py`):** Restored `R` (`rotate_selected`, 45 deg) and `Shift+R` (`rotate_selected_fine`, 15 deg) and moved `draw_room_rect` to `B`. Extracted `FloorCanvasView.rotate_selected_items()` and routed canvas key handling through `key_event_handler` (`ArcCadMapperWindow._dispatch_key_event()`) with dynamic toolbar tooltip updates via `_refresh_shortcut_labels()`.
- **Zero-PyQt6 Invariant (`tests/test_golden_samples.py`):** Added `keybindings.py` to the AST zero-PyQt6 core isolation check and bumped expected version to `2.4.0`.

## [2.3.0] - 2027-01-01
### Added
- **3D Panning (`preview_3d.py`):** Added full panning in both **Three.js WebGL** (`screenSpacePanning = true`, Right-click pan always active, `Orbit`/`Pan` HUD toggle, Arrow/WASD keys) and the **Offline Canvas 3D** fallback (Right/Middle/Shift-drag, HUD `Pan` mode, Arrow/WASD keys), with context menus suppressed cleanly.
- **Architectural Windows with Same-Window Curtain/Shutter Alignment (`preview_3d.py`):** Every `curtain_motor`, `shutter_motor`, and `rollup_motor` now punches a clean framed window aperture (`0.90m–2.25m`, aluminum frame, mullion, sill ledge, translucent sky-blue glass). When an interior curtain and exterior shutter sit within `1.15m` along the same outer wall, they align automatically to one shared window center.
- **Wooden Entry Doors & Smart Locks (`components_3d.py`, `preview_3d.py`):** `door_lock` now renders an architectural grooved natural walnut door + framed jamb + dual-sided matte-black SL50 Smart Mortise Lock seated directly inside a punched `0.98m × 2.14m` doorway cutout.
- **Automatic 3D Staircases (`preview_3d.py`):** Highlighted stair zones (`stair` / `سلم` / `category="stairs"`) automatically generate 3D staircases (U-turn half-landing when wide enough, otherwise 14-riser straight run) with warm oak treads and side handrails.
- **Updated Real-World 3D Hardware Shapes (`components_3d.py`, `preview_3d.py`):**
  - `alexa_voice`: Upgraded to **Amazon Echo Dot (5th Gen)** with woven charcoal fabric texture (`echo_mesh`) and vibrant glowing cyan/blue LED base ring.
  - `ir_ac_tx`: Upgraded from ceiling IR pod to a **Wall-Mounted Split Unit Air Conditioner** (`split_ac_front` with glowing `26` LED digits, chrome trim bar, recessed outlet, and angled deflector flap).
  - `home_cinema`: Upgraded to a **Denon + B&W 5.1 Home Cinema Setup** (65" alpine sunset TV, walnut console with warm under-glow, Denon AVR, white center channel speaker, white subwoofer, and twin floorstanding tower speakers).
  - `speaker` / `speaker_standalone`: Upgraded with wide matte-white beveled trim rings, dense micro-perforated acoustic grilles, central brushed silver emblems, and rear mounting baskets.
- **Dual-Row Toolbar (`main_window.py`):** Split the single overflowing toolbar into two clean rows (`Project & CAD Tools` and `Automation, Export & 3D`) with `addToolBarBreak()`, eliminating the `...` overflow button so `3D View` and `3D Gallery` are always immediately visible.
- **Window-Wide CAD Keyboard Shortcuts (`canvas_widget.py`, `main_window.py`):** Added `R` (Room Rect), `L` (Room Polyline), `E` (Exclude), `V`/`Esc` (Select), `F` (Fit), `T`/`Shift+R` (Rotate selected), `+`/`-` (Scale selected or ALL floor symbols when none selected), `H` (Hide Dims), `D` (Detect), `3` (3D View), `Ctrl+S`, `Ctrl+O`, and `Ctrl+E`, safely guarded against active text inputs.
- **Self-Contained v2.3.0 Test Suite (`tests/test_ci_v23.py`):** Covers exterior shutter placement (2D & 3D), shared curtain+shutter window alignment, wooden door cutout & 3D stairs generation, updated `.glb` exports, 3D panning controls, and assigned-zone removal/re-add.

### Fixed
- **Exterior Shutter Placement (`stats_placer.py`, `preview_3d.py`):** `shutter_motor` now always places strictly **outside** the outer wall perimeter in both 2D placement (skipping interior clamping, stepping tangentially along the exterior for collisions) and 3D rendering (snapping flush to exterior wall face oriented outward).
- **Assigned Survey Zone Removal (`survey_placer.py`, `canvas_widget.py`):** Assigned Survey Sheet zone names are now completely removed from the `RoomNameDialog` dropdown (preserving multiplicity for duplicates) and automatically reappear only when that room zone is deleted from the floor plan.

## [2.2.0] - 2027-01-01
### Added
- **Pure-Data 3D Component Shape Library & glTF 2.0 Exporter (`components_3d.py`):**
  - Added multi-part real-scale 3D hardware specifications (`Part3D`, `Component3DSpec`, `COMPONENT_3D_CATALOG`) covering all **41 symbols** in `SYMBOL_CATALOG`, matching provided client reference photos and researched manufacturer dimensions (Akubela HyPanel 4"/Pro/Ultra touch screens with amber chin under-glow, Panasonic MultiS LCD & 2G/4G keypads, exterior anthracite roller shutter, motorized curtain track with side motor/socket & pleated sheer, smoke detector with red LED pill, recessed ceiling presence/PIR sensors with Fresnel dome, Hikvision dome & bullet cameras, Akuvox E12S-2 intercom, Q Acoustics Qi65CB ceiling speakers, 2W160-15 brass solenoid valves, HA panel, 19" network rack, smart mortise lock, and more).
  - Added pure-Python standard **glTF 2.0 binary (`.glb`)** exporter (`export_component_glb()`, `export_all_components_glb()`) with baked Euler XYZ transforms, PBR metallic/roughness/emissive materials, exact `min`/`max` accessor bounds, and 4-byte aligned chunks — zero extra dependencies.
  - Added `find_custom_glb_overrides()` to discover optional custom `.glb` overrides under `assets/models_3d/<symbol_key>.glb`.
- **Upgraded 3D Viewer & Standalone 3D Component Gallery (`preview_3d.py`, `main_window.py`):**
  - Added wall-snapping & outward-room-normal `yaw` orientation (`_compute_device_placement()`) so wall, window, and panel devices mount flush onto detected walls facing into the room.
  - Added shared procedural `CanvasTexture` generator for crisp Three.js screen, keypad, LCD (`24.0 C`), smoke/speaker grille, intercom, rack, HA panel, and smart lock front faces.
  - Added **Device Scale** slider (`1.0x–3.0x` anchored at mount origin), click-to-select Raycaster with Arc Orange highlight halo, and bottom-right **Inspector Card** (model, symbol, mount, `W × H × D mm`, room, height, **Focus Close-Up**, **Open in Gallery**).
  - Added top-center Dual Mode Switcher (**`Floor Plan 3D`** | **`3D Component Gallery`**) with category filter pills, turntable plinth, millimeter dimension readouts, and auto-rotate toggle.
  - Upgraded the zero-dependency **Offline Canvas 3D** fallback to render oriented multi-part 3D hardware shapes on both the floor plan and the gallery turntable.
  - Added **`3D Gallery`** toolbar button (`on_open_3d_gallery()`) and `export_3d_gallery_html()`.
- **Clean Repository Documentation (`README.md`):**
  - Added `README.md` with flat Shields.io badges (release version, CI build status, Python versions, PyQt6, Three.js / glTF 2.0, last commit) and plain technical documentation with zero emojis or AI icons.
- **Self-Contained v2.2.0 Test Suite (`tests/test_ci_v22.py`):**
  - Validates 41/41 symbol coverage, glTF 2.0 `.glb` binary structural integrity across 10 representative components, wall-snapping + outward normals + dual-mode HTML export, and `README.md` badge presence with zero Unicode emojis.

### Changed
- **Zero-PyQt6 Invariant (`tests/test_golden_samples.py`):**
  - Added `components_3d.py` to AST zero-PyQt6 core isolation check and bumped expected version to `2.2.0`.
- **Template Hardening (`preview_3d.py`):**
  - Replaced fragile f-string brace escaping with explicit placeholder substitution in `_render_viewer_html()`.

## [2.1.0] - 2027-01-01
### Added
- **3D White-Wall Extrusion Preview (`preview_3d.py`, `main_window.py`):**
  - Added pure-data (zero PyQt6) `build_3d_scene_data()` and `export_3d_preview_html()` converting detected walls, `outer_wall_polygon` floor slab, tinted `RoomZone` floor plates, doorway openings with header lintels, and placed smart-home devices at real-world mounting heights (`1.40m` UI, `0.35m` flood/valves, ceiling sensors/CCTV/APs/speakers, `1.50m` panels/racks).
  - Self-contained interactive HTML viewer with **Three.js WebGL** (soft shadows + OrbitControls) plus an **automatic zero-dependency HTML5 Canvas 3D fallback** (orbit/zoom offline without WebGL), wall-height slider (`2.2m–4.5m`), and visibility toggles (Interior Walls, Zones & Labels, Smart Devices, Crisp Edges).
  - Added **`3D View`** toolbar button right next to `Export PDF` (`on_open_3d_preview()`), auto-running wall detection if walls haven't been detected yet.
- **GitHub Actions CI/CD Pipeline (`.github/workflows/ci.yml`):**
  - Runs on every push/PR (`master`/`main`) and version tags (`v*`): installs `tesseract-ocr` and core dependencies, runs `python3 -m py_compile *.py`, and executes `pytest -v tests/`.
  - On `v*` tags, extracts the matching section from `CHANGELOG.md` and automatically publishes/updates the GitHub Release.
- **Self-Contained CI Test Suite (`tests/test_ci_v21.py`):**
  - Tests finite Survey Sheet zone logic (`build_zone_choices`), 3D wall extrusion & doorway lintel cutouts, synthetic DXF bulge recovery + ELV routing + vector PDF export, and smoke-tests non-empty quotation PDFs in `tests/Collection/`.

### Changed
- **Finite Survey-Sheet Zone List (`survey_placer.py`, `canvas_widget.py`, `main_window.py`):**
  - Added pure-data `build_zone_choices()` helper and updated `RoomNameDialog` so when a Survey Sheet is loaded, the **Room Name** dropdown is strictly locked (`setEditable(False)`) to the finite list of zones from the selected Survey Sheet floor — with NO generic presets mixed in.
  - Marks already-assigned zones with `  [assigned]` (preserving multiplicity for duplicate names like two `toilet` rows), displays an assigned counter header (`X/Y assigned`), auto-selects the next unassigned zone, and stores clean raw room names in item data.
  - Updated `_survey_room_suggestions()` to prioritize the currently selected Survey Floor in the Survey tab dropdown (`cmb_survey_tab_floor`), falling back to tab-name matching.
- **Zero-PyQt6 Invariant (`tests/test_golden_samples.py`):**
  - Added `preview_3d.py` to AST zero-PyQt6 core isolation test.

## [2.0.0] - 2027-01-01
### Architectural Choices (POC Iteration 1)
- **Q1 — Rack Aggregation:** NVR, Storage HDD, and PoE Switch aggregate into a single `network_rack` symbol on the floor plan (mirroring `ha_panel`), while `nvr` and `poe_switch` remain individually available in `SYMBOL_CATALOG`.
- **Q2 — Full Auto-Routing:** Auto-route covers KNX Bus Loop (`knx`), Parallel Aux Loop (`knx_aux`), Direct Screen Home-Runs (`knx_direct`), Cat 6 Star Runs (`cat6` → `network_rack` or `ha_panel` fallback), and Speaker Runs (`speaker` → `amplifier` / `amp_standalone`).
- **Q3 — Offline Local OCR:** Implemented pluggable `RoomOCRProvider` in `ocr_adapter.py` defaulting to offline `TesseractOCRProvider` (plus optional `RapidOCRProvider`).
- **Callouts Disabled by Default:** Auto-callout placement is bypassed by default during POC Auto-Place & Auto-Route (still available manually).
- **3D White-Wall Preview:** Deferred cleanly to the next iteration (v2.1.0) as a downstream consumer of `FloorSheet` JSON.

### Added
- **Arc Branding & Dual Brand Theme (`theme.py`, `__init__.py`, `models.py`, `main.py`, `main_window.py`, `pdf_exporter.py`, `ui_plugin_snippet.py`):**
  - Integrated `Theme.py` (`THEME_DARK` Atomica Orange/Graphite & `THEME_LIGHT` PMI Violet/Aqua) into PyQt6 stylesheets and switched PDF brand banner accent to Atomica Orange (`#EB622E`).
  - Renamed main window to `ArcCadMapperWindow` (with `NexGenCadMapperWindow` alias), bumped version to `2.0.0`, and switched project saves to `.arcmap` (preserving `.ngmap` open compatibility).
- **Expanded Symbol Catalog (`symbols.py`, `canvas_widget.py`):**
  - Added 8 symbols (`cctv_indoor`, `cctv_outdoor`, `nvr`, `poe_switch`, `network_rack`, `water_valve`, `amp_standalone`, `speaker_standalone`) and updated `amplifier` & `speaker` for Central Sound System.
  - Added 1:1 vector rendering parity in both `canvas_widget.py` (Qt) and `symbols.py` (ReportLab), plus routing sets (`CCTV_KEYS`, `CAT6_STAR_KEYS`, `CENTRAL_SPEAKER_KEYS`, `STANDALONE_SPEAKER_KEYS`).
- **Hybrid OCR / Vision Room Label Adapter (`ocr_adapter.py`, `detectors.py`):**
  - Pure-data adapter that rasterizes text-like layers (e.g., `ARC-FUR-TEXT`) into high-contrast black-on-white tiles, runs offline OCR, projects word boxes back to world coordinates, and feeds hits through `_classify_room_text()`.
- **Multi-Unit Quotation Splitting (`quote_parser.py`, `main_window.py`):**
  - Added `parse_quotation_units()` and single-unit selection prompt in `load_quotation_file()` so multi-apartment quotations (e.g., #4041 Apt 01 / Apt 02) bind one unit at a time.
- **Full ELV Star Auto-Routing (`auto_router.py`):**
  - Extended `recompute_cable_geometry()` and `auto_route_floor_cables()` with `include_cat6_star=True` and `include_speaker_runs=True` with live drag-follow support.
- **Golden Regression Test Suite (`tests/test_golden_samples.py`):**
  - Added 8 pytest assertions validating zero-PyQt6 core isolation (via AST), theme/branding, all 6 real sample files (`Quotation.pdf`, `Quotation2.pdf`, `Survey Sheet.pdf`, `Survey  Sheet panasonic.pdf`, `Drawing.pdf`, `Tech office shop drawing.dxf`), offline OCR, and vector PDF export (**8/8 passing**).
- **Architecture Blueprint (`Arc_CAD_Planner_Architecture_Plan.pdf`):**
  - Added 7-page branded architecture and future Rust migration plan PDF.

### Fixed
- **Quotation Parser (`quote_parser.py`):** Fixed 7-column priced table quantity extraction (previously read model numbers like `62045` and `400` as quantities), centered section banners, swapped CCTV Picture/Model columns, `PHX1` (12.35"), `Nexgen Water Sensor`, Smart Door Locks (SL50/SL60 no longer misclassified as intercoms), `"on-board storage"` substring false-positive on cameras, `"Compatible with ... speakers"` substring false-positive on amplifiers, and Arabic supply notes (`qty=1`).
- **Survey Sheet Parser (`survey_parser.py`):** Fixed `Apartment 01` and `Apartment 02` collapsing to `"ground"` (now distinct `apartment_01` / `apartment_02` keys), filtered typo'd total rows (`totla all villa`), mapped `loppy` → `corridor`, `intrcom` → `intercom`, `cctv indoor` / `cctv out door`, and separated central vs. standalone `speaker` columns independently.
- **Exploded R12 DXF Loader & Layer Tokens (`cad_loader.py`, `wall_detector.py`):** Recovered circular arcs from DXF `POLYLINE` / `LWPOLYLINE` vertex bulges (group code `42`), propagated `lineweight` & `is_dimension` flags, and added abbreviated architectural layer tokens (`wal`, `struc`, `clmn`, `fur`, `move`).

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
