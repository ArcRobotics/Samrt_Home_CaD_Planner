"""Deterministic Auto-Component Placement Engine from NexGen Survey Sheets (v1.3).

When a Survey Sheet PDF/Excel is loaded, this eliminates statistical guesswork:
- Maps each SurveyFloor to the matching CAD FloorSheet tab (or user-selected floor).
- Matches each SurveyRoomEntry deterministically to detected RoomZones on the floor plan
  (exact name -> normalized token overlap -> same-category round-robin).
- Places the EXACT quantity of each device listed in the survey sheet for each room,
  using door-hinge/exterior-wall/corner positioning and collision avoidance.
- Preserves unmatched rooms in a clear report (and optionally places them in a staging strip).
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from models import (
    FloorSheet,
    PlacedDevice,
    QuoteItem,
    RoomZone,
    SurveyFloor,
    SurveyRoomEntry,
    SurveySheetData,
    new_id,
)
from survey_parser import normalize_floor_identity
from stats_placer import _choose_device_position, _create_auto_ha_panel, _polygon_interior_centroid, clamp_inside_outer_wall
from symbols import SYMBOL_CATALOG


@dataclass
class SurveyPlacementReport:
    floor_name: str
    survey_floor_label: str
    placed_devices: int = 0
    matched_rooms: List[Tuple[str, str]] = field(default_factory=list)   # (survey_room, cad_room)
    unmatched_rooms: List[str] = field(default_factory=list)


def _norm_room_tokens(name: str) -> Tuple[str, List[str], Optional[int]]:
    """Return (cleaned_str, word_tokens, trailing_or_embedded_number)."""
    low = re.sub(r"[^a-z0-9\u0600-\u06FF]+", " ", (name or "").lower()).strip()
    # Normalize common spellings
    low = (
        low.replace("dinning", "dining")
        .replace("reciption", "reception")
        .replace("corridoor", "corridor")
        .replace("trrace", "terrace")
        .replace("lanscape", "landscape")
        .replace("sating", "seating")
        .replace("bed room", "bedroom")
        .replace("bath room", "bathroom")
    )
    m_num = re.search(r"\b0*(\d+)\b", low)
    num = int(m_num.group(1)) if m_num else None
    tokens = [t for t in re.sub(r"\b0*\d+\b", "", low).split() if t and t not in ("room", "area", "no", "the", "and")]
    return (low, tokens, num)


def match_survey_floor_to_sheet(survey: SurveySheetData, floor_sheet: FloorSheet) -> Optional[SurveyFloor]:
    """Find the SurveyFloor matching a FloorSheet tab name (e.g. 'First Floor' -> 'first')."""
    if not survey.floors:
        return None
    if len(survey.floors) == 1:
        return survey.floors[0]
    fk, _ = normalize_floor_identity(floor_sheet.name)
    if fk:
        for sf in survey.floors:
            if sf.floor_key == fk:
                return sf
    # Substring fallback
    low = floor_sheet.name.lower()
    for sf in survey.floors:
        if sf.floor_key in low or sf.floor_label.lower() in low:
            return sf
    return survey.floors[0]


def _match_rooms_deterministic(
    survey_rooms: List[SurveyRoomEntry],
    cad_rooms: List[RoomZone],
) -> Dict[str, Optional[RoomZone]]:
    """Deterministically match each SurveyRoomEntry (by entry_id) to a CAD RoomZone."""
    active_entries = [sr for sr in survey_rooms if sr.total_devices() > 0]
    mapping: Dict[str, Optional[RoomZone]] = {sr.entry_id: None for sr in active_entries}
    used_cad_ids = set()

    cad_info = {rm.room_id: _norm_room_tokens(rm.name) for rm in cad_rooms}
    surv_info = {sr.entry_id: _norm_room_tokens(sr.room_name) for sr in active_entries}

    # Tier 1: Exact normalized name match (including room number, e.g., bedroom 1 == BEDROOM 1)
    for sr in active_entries:
        s_str, s_toks, s_num = surv_info[sr.entry_id]
        for rm in cad_rooms:
            if rm.room_id in used_cad_ids:
                continue
            c_str, c_toks, c_num = cad_info[rm.room_id]
            if s_str == c_str or (set(s_toks) == set(c_toks) and s_toks and s_num == c_num):
                mapping[sr.entry_id] = rm
                used_cad_ids.add(rm.room_id)
                break

    # Tier 2: Category + matching number (e.g. "bedroom01 + dressing" -> "BEDROOM 1", "toilet 02" -> "BATHROOM 2")
    for sr in active_entries:
        if mapping[sr.entry_id] is not None:
            continue
        _s_str, _s_toks, s_num = surv_info[sr.entry_id]
        if s_num is None:
            continue
        for rm in cad_rooms:
            if rm.room_id in used_cad_ids:
                continue
            _c_str, _c_toks, c_num = cad_info[rm.room_id]
            if rm.category == sr.room_category and c_num == s_num:
                mapping[sr.entry_id] = rm
                used_cad_ids.add(rm.room_id)
                break

    # Tier 3: Token overlap or exact category match (unused CAD rooms first)
    for sr in active_entries:
        if mapping[sr.entry_id] is not None:
            continue
        _s_str, s_toks, _s_num = surv_info[sr.entry_id]
        s_set = set(s_toks)
        best_rm = None
        best_score = 0.0
        for rm in cad_rooms:
            if rm.room_id in used_cad_ids:
                continue
            _c_str, c_toks, _c_num = cad_info[rm.room_id]
            overlap = len(s_set & set(c_toks))
            score = overlap * 2.0
            if rm.category == sr.room_category:
                score += 3.0
            elif {rm.category, sr.room_category} <= {"bedroom", "master_bedroom"}:
                score += 1.8
            elif {rm.category, sr.room_category} <= {"reception", "living", "dining"}:
                score += 1.2
            if score > best_score:
                best_score = score
                best_rm = rm
        if best_rm is not None and best_score >= 1.5:
            mapping[sr.entry_id] = best_rm
            used_cad_ids.add(best_rm.room_id)

    # Tier 4: Allow sharing an already-matched room of the SAME category (e.g., "bedroom01 + dressing" when dressing isn't separately labeled, or "reception 01" + "reception 02" into one "RECEPTION")
    for sr in active_entries:
        if mapping[sr.entry_id] is not None:
            continue
        for rm in cad_rooms:
            if rm.category == sr.room_category:
                mapping[sr.entry_id] = rm
                break

    return mapping


def apply_survey_floor_deterministic(
    floor: FloorSheet,
    survey_floor: SurveyFloor,
    quote_items: Optional[List[QuoteItem]] = None,
    clear_existing_auto: bool = True,
    include_ha_panel: bool = True,
    stage_unmatched: bool = True,
) -> SurveyPlacementReport:
    """Deterministically place exact device counts from `survey_floor` onto `floor`."""
    if clear_existing_auto:
        floor.devices = [d for d in floor.devices if not d.auto_generated]

    report = SurveyPlacementReport(floor_name=floor.name, survey_floor_label=survey_floor.floor_label)

    # Map symbol_key -> QuoteItem (if quotation is loaded, so BOM counters stay synced!)
    qid_by_sym: Dict[str, QuoteItem] = {}
    for qi in (quote_items or []):
        if qi.included and qi.symbol_key not in qid_by_sym:
            qid_by_sym[qi.symbol_key] = qi

    mapping = _match_rooms_deterministic(survey_floor.rooms, floor.rooms)
    occupied = [(d.x, d.y) for d in floor.devices]

    # Staging anchor STRICTLY INSIDE complex outer-wall boundary (prefer HA Panel or building interior centroid!)
    xmin, ymin, xmax, ymax = floor.bounds
    sym = max(4.0, floor.symbol_scale_world)
    ha_panels = [d for d in floor.devices if d.symbol_key == "ha_panel"]
    if ha_panels:
        base_sx, base_sy = ha_panels[0].x, ha_panels[0].y
    elif floor.outer_wall_polygon and len(floor.outer_wall_polygon) >= 3:
        base_sx, base_sy = _polygon_interior_centroid(floor.outer_wall_polygon, (0.5 * (xmin + xmax), 0.5 * (ymin + ymax)))
    else:
        base_sx, base_sy = (0.5 * (xmin + xmax), 0.5 * (ymin + ymax))
    stage_x, stage_y = clamp_inside_outer_wall(base_sx, base_sy, floor, inward_margin=sym * 0.6)

    for sr in survey_floor.rooms:
        if sr.total_devices() <= 0:
            continue
        cad_rm = mapping.get(sr.entry_id)
        if cad_rm is not None:
            report.matched_rooms.append((sr.room_name, cad_rm.name))
            target_room = cad_rm
        else:
            report.unmatched_rooms.append(sr.room_name)
            if not stage_unmatched:
                continue
            # Create a virtual staging RoomZone so zero devices are ever silently dropped
            target_room = RoomZone(
                room_id="stage",
                name=f"{sr.room_name} [Unmatched]",
                category=sr.room_category,
                x=stage_x,
                y=stage_y,
            )
            stage_x, stage_y = clamp_inside_outer_wall(stage_x + sym * 2.2, stage_y, floor, anchor_x=base_sx, anchor_y=base_sy, inward_margin=sym * 0.6)

        for skey, qty in sr.devices.items():
            spec = SYMBOL_CATALOG.get(skey, SYMBOL_CATALOG["generic_device"])
            qi = qid_by_sym.get(skey)
            for _ in range(qty):
                px, py = _choose_device_position(target_room, skey, floor, occupied)
                dev = PlacedDevice(
                    instance_id=new_id("dev"),
                    symbol_key=skey,
                    label=qi.short_label if qi else spec.display_name,
                    model_number=qi.model_number if qi else spec.default_model,
                    x=px,
                    y=py,
                    quote_item_id=qi.item_id if qi else None,
                    room_name=target_room.name,
                    auto_generated=True,
                )
                floor.devices.append(dev)
                report.placed_devices += 1

    if include_ha_panel and not any(d.symbol_key == "ha_panel" for d in floor.devices):
        ha_qi = qid_by_sym.get("ha_panel")
        ha_dev = _create_auto_ha_panel(floor, occupied, quote_item=ha_qi)
        floor.devices.append(ha_dev)
        report.placed_devices += 1

    return report


STANDARD_ROOM_PRESETS: List[str] = [
    "Master Bedroom",
    "Bedroom 1",
    "Bedroom 2",
    "Bedroom 3",
    "Reception",
    "Living Room",
    "Dining Room",
    "Kitchen",
    "Bathroom 1",
    "Guest Bathroom",
    "Master Bathroom",
    "Corridor",
    "Lobby",
    "Entrance",
    "Dressing",
    "Office",
    "Terrace",
    "Laundry",
    "Stairs",
]


def build_zone_choices(
    survey_rooms: List[str],
    assigned_names: Optional[List[str]] = None,
    current_name: str = "",
) -> Tuple[List[Tuple[str, str, bool]], int]:
    """Build zone dropdown choices for RoomNameDialog.

    When `survey_rooms` is non-empty (Survey Sheet loaded):
      - Returns ONLY the finite Survey Sheet room list (NO generic presets appended).
      - Tracks multiplicity for duplicate names (e.g. two 'toilet' rows) using remaining assigned counts.
      - Marks already-assigned entries with '  [assigned]' (except `current_name` when renaming).
      - Returns `(choices, default_index)` where each choice is `(display_label, raw_name, is_assigned)`.

    When `survey_rooms` is empty:
      - Falls back to `STANDARD_ROOM_PRESETS` as `(name, name, False)`.
    """
    cleaned_survey = [nm.strip() for nm in (survey_rooms or []) if nm and nm.strip()]
    if not cleaned_survey:
        presets = [(nm, nm, False) for nm in STANDARD_ROOM_PRESETS]
        default_idx = 0
        if current_name:
            cur_low = current_name.strip().lower()
            for i, (_lbl, raw, _asg) in enumerate(presets):
                if raw.lower() == cur_low:
                    default_idx = i
                    break
        return presets, default_idx

    # Count how many times each room name is already assigned to other manual zones
    assigned_counts: Dict[str, int] = {}
    for aname in (assigned_names or []):
        key = (aname or "").strip().lower()
        if key:
            assigned_counts[key] = assigned_counts.get(key, 0) + 1

    # Track total occurrences so duplicate names can show e.g. 'toilet' -> 'toilet' / 'toilet' clearly
    choices: List[Tuple[str, str, bool]] = []
    cur_low = (current_name or "").strip().lower()
    current_match_idx: Optional[int] = None
    first_unassigned_idx: Optional[int] = None

    for idx, raw_name in enumerate(cleaned_survey):
        key = raw_name.lower()
        rem = assigned_counts.get(key, 0)
        is_assigned = rem > 0
        if rem > 0:
            assigned_counts[key] = rem - 1
            display = f"{raw_name}  [assigned]"
        else:
            display = raw_name
            if first_unassigned_idx is None:
                first_unassigned_idx = idx
        if cur_low and key == cur_low and current_match_idx is None:
            current_match_idx = idx
        choices.append((display, raw_name, is_assigned))

    if current_match_idx is not None:
        default_idx = current_match_idx
    elif first_unassigned_idx is not None:
        default_idx = first_unassigned_idx
    else:
        default_idx = 0
    return choices, default_idx

