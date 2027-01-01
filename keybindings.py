"""Pure-Data Configurable Key Mapping Engine (v2.4.0 — Zero PyQt6).

Defines the canonical keyboard shortcut catalog, normalization rules, conflict detection,
alias matching, and JSON persistence (`~/.arc_cad_mapper_keys.json`).

Defaults restore `R` / `Shift+R` for rotating selected items (moving Draw Room Rectangle
to `B`) so every default binding is 100% conflict-free.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    label: str
    category: str
    default_key: str
    description: str


ACTION_SPECS: Tuple[ActionSpec, ...] = (
    # Drawing & Tools
    ActionSpec("draw_room_rect", "Draw Room Rectangle", "Drawing & Tools", "B", "Draw a rectangular room boundary (box)"),
    ActionSpec("draw_room_poly", "Draw Room Polyline", "Drawing & Tools", "L", "Draw a multi-vertex polygon room boundary"),
    ActionSpec("draw_exclusion", "Draw Exclusion Area", "Drawing & Tools", "E", "Mask out an area from detection, routing, and PDF export"),
    ActionSpec("select_mode", "Select Mode", "Drawing & Tools", "V", "Switch back to pointer selection mode (Esc also cancels)"),
    # Selection & Editing
    ActionSpec("rotate_selected", "Rotate Selected (45 deg)", "Selection & Editing", "R", "Rotate selected devices or callouts by 45 degrees"),
    ActionSpec("rotate_selected_fine", "Rotate Selected Fine (15 deg)", "Selection & Editing", "Shift+R", "Rotate selected devices or callouts by 15 degrees"),
    ActionSpec("scale_up", "Enlarge Selected / All", "Selection & Editing", "+", "Scale up selected items, or all floor symbols if none selected"),
    ActionSpec("scale_down", "Shrink Selected / All", "Selection & Editing", "-", "Scale down selected items, or all floor symbols if none selected"),
    ActionSpec("delete_selected", "Delete Selected", "Selection & Editing", "Del", "Remove selected devices, rooms, doors, walls, or exclusions"),
    # View & Navigation
    ActionSpec("fit_view", "Fit Plan to View", "View & Navigation", "F", "Zoom and center the active floor plan inside the canvas"),
    ActionSpec("toggle_hide_dims", "Toggle Hide Dimensions", "View & Navigation", "H", "Show or hide CAD dimension lines on canvas and PDF export"),
    ActionSpec("run_detect", "Run Detection", "View & Navigation", "D", "Run room, door, wall, and outer-envelope detection"),
    ActionSpec("open_3d_view", "Open 3D View", "View & Navigation", "3", "Export and open the interactive 3D white-wall preview"),
    ActionSpec("open_3d_gallery", "Open 3D Gallery", "View & Navigation", "4", "Export and open the 3D Component Gallery showroom"),
    # Automation & Project
    ActionSpec("auto_place", "Auto-Place Devices", "Automation & Project", "Ctrl+P", "Run automatic placement on the active floor"),
    ActionSpec("auto_route", "Auto-Route Cables", "Automation & Project", "Ctrl+R", "Run orthogonal KNX / Cat 6 / speaker auto-routing"),
    ActionSpec("save_project", "Save Project", "Automation & Project", "Ctrl+S", "Save current workspace to an .arcmap file"),
    ActionSpec("open_project", "Open Project", "Automation & Project", "Ctrl+O", "Open an existing .arcmap or .ngmap project"),
    ActionSpec("export_pdf", "Export Active Floor PDF", "Automation & Project", "Ctrl+E", "Export the active floor plan as a vector PDF drawing"),
)

ACTION_SPEC_BY_ID: Dict[str, ActionSpec] = {spec.action_id: spec for spec in ACTION_SPECS}
DEFAULT_KEYMAP: Dict[str, str] = {spec.action_id: spec.default_key for spec in ACTION_SPECS}

_MOD_ORDER = ("Ctrl", "Alt", "Shift", "Meta")
_MOD_ALIASES = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "option": "Alt",
    "shift": "Shift",
    "meta": "Meta",
    "cmd": "Meta",
    "command": "Meta",
    "super": "Meta",
}
_KEY_ALIASES = {
    "delete": "Del",
    "del": "Del",
    "escape": "Esc",
    "esc": "Esc",
    "return": "Enter",
    "enter": "Enter",
    "backspace": "Backspace",
    "back": "Backspace",
    "plus": "+",
    "minus": "-",
    "space": "Space",
    "tab": "Tab",
}


def default_keymap_path() -> str:
    """Return the per-user JSON file path for persisting custom keyboard shortcuts."""
    return os.path.join(os.path.expanduser("~"), ".arc_cad_mapper_keys.json")


def normalize_key_sequence(seq: str) -> str:
    """Normalize a shortcut string to canonical `Ctrl+Alt+Shift+Key` form.

    Handles literal `+` keys (e.g., `"+"`, `"Ctrl++"`), modifier ordering, and common
    token aliases (`"Delete"` -> `"Del"`, `"control+shift+r"` -> `"Ctrl+Shift+R"`).
    """
    raw = (seq or "").strip()
    if not raw:
        return ""
    # Take only the first chord if a multi-chord string is supplied
    raw = raw.split(",")[0].strip()
    if not raw:
        return ""

    if raw == "+":
        return "+"

    # Protect literal trailing '+' key (e.g., "Ctrl++") before splitting on '+'
    has_trailing_plus = raw.endswith("++")
    work = raw[:-2] + "+__PLUS__" if has_trailing_plus else raw
    tokens = [tok.strip() for tok in work.split("+") if tok.strip()]
    if not tokens:
        return "+" if "+" in raw else ""

    mods: List[str] = []
    main_key = ""
    for tok in tokens:
        low = tok.lower()
        if low in _MOD_ALIASES:
            m = _MOD_ALIASES[low]
            if m not in mods:
                mods.append(m)
        elif tok == "__PLUS__":
            main_key = "+"
        elif low in _KEY_ALIASES:
            main_key = _KEY_ALIASES[low]
        elif len(tok) == 1:
            main_key = tok.upper()
        else:
            main_key = tok[0].upper() + tok[1:]

    if not main_key:
        return ""
    ordered_mods = [m for m in _MOD_ORDER if m in mods]
    return "+".join(ordered_mods + [main_key])


def find_conflicts(keymap: Dict[str, str]) -> Dict[str, List[str]]:
    """Return `{normalized_shortcut: [action_ids...]}` for any shortcut bound to >= 2 actions."""
    buckets: Dict[str, List[str]] = {}
    for action_id, raw_key in keymap.items():
        norm = normalize_key_sequence(raw_key)
        if not norm:
            continue
        buckets.setdefault(norm, []).append(action_id)
    return {k: ids for k, ids in buckets.items() if len(ids) >= 2}


def load_keymap(path: Optional[str] = None) -> Dict[str, str]:
    """Load user keymap overlaid onto `DEFAULT_KEYMAP`, falling back gracefully if missing/corrupt."""
    keymap = dict(DEFAULT_KEYMAP)
    target = path or default_keymap_path()
    if not os.path.isfile(target):
        return keymap
    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for action_id, raw_key in data.items():
                if action_id in ACTION_SPEC_BY_ID and isinstance(raw_key, str):
                    keymap[action_id] = normalize_key_sequence(raw_key)
    except (OSError, ValueError, TypeError):
        return dict(DEFAULT_KEYMAP)
    return keymap


def save_keymap(keymap: Dict[str, str], path: Optional[str] = None) -> str:
    """Persist normalized keymap entries (known action IDs only) as clean JSON."""
    target = path or default_keymap_path()
    parent = os.path.dirname(os.path.abspath(target))
    if parent:
        os.makedirs(parent, exist_ok=True)
    clean = {
        spec.action_id: normalize_key_sequence(keymap.get(spec.action_id, spec.default_key))
        for spec in ACTION_SPECS
    }
    with open(target, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2, ensure_ascii=False)
    return target


def match_action(keymap: Dict[str, str], key_seq: str) -> Optional[str]:
    """Return the `action_id` matching `key_seq`, checking direct bindings then standard aliases."""
    norm = normalize_key_sequence(key_seq)
    if not norm:
        return None
    for spec in ACTION_SPECS:
        bound = normalize_key_sequence(keymap.get(spec.action_id, ""))
        if bound and bound == norm:
            return spec.action_id

    # Secondary convenience aliases when primary defaults remain active
    if norm in ("=", "]") and normalize_key_sequence(keymap.get("scale_up", "")) == "+":
        return "scale_up"
    if norm in ("_", "[") and normalize_key_sequence(keymap.get("scale_down", "")) == "-":
        return "scale_down"
    if norm == "Backspace" and normalize_key_sequence(keymap.get("delete_selected", "")) == "Del":
        return "delete_selected"
    return None
