"""Self-contained CI test suite for Arc CAD Automation Mapper v2.4.0.

Validates the pure-data key mapping engine (`keybindings.py`), conflict-free
default bindings, persistence round-trip, alias matching, theme styling for the
native menu bar and key capture widget, and `main_window.py` AST structure.
"""
from __future__ import annotations

import ast
import os
import sys
import tempfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def test_default_keymap_conflict_free_and_rotate_on_r():
    from keybindings import (
        ACTION_SPECS,
        ACTION_SPEC_BY_ID,
        DEFAULT_KEYMAP,
        find_conflicts,
        normalize_key_sequence,
    )

    assert len(ACTION_SPECS) == 19
    assert len(ACTION_SPEC_BY_ID) == 19
    assert find_conflicts(DEFAULT_KEYMAP) == {}

    assert DEFAULT_KEYMAP["rotate_selected"] == "R"
    assert DEFAULT_KEYMAP["rotate_selected_fine"] == "Shift+R"
    assert DEFAULT_KEYMAP["draw_room_rect"] == "B"

    for spec in ACTION_SPECS:
        norm = normalize_key_sequence(spec.default_key)
        assert norm == spec.default_key, f"Non-canonical default for {spec.action_id}: {spec.default_key!r} -> {norm!r}"
        assert DEFAULT_KEYMAP[spec.action_id] == spec.default_key
        assert spec.label and spec.category and spec.description


def test_keymap_normalize_conflict_detection_and_persistence():
    from keybindings import (
        DEFAULT_KEYMAP,
        find_conflicts,
        load_keymap,
        normalize_key_sequence,
        save_keymap,
    )

    assert normalize_key_sequence("+") == "+"
    assert normalize_key_sequence("Ctrl++") == "Ctrl++"
    assert normalize_key_sequence("ctrl+shift+r") == "Ctrl+Shift+R"
    assert normalize_key_sequence("Delete") == "Del"
    assert normalize_key_sequence("escape") == "Esc"
    assert normalize_key_sequence("  ") == ""

    dup = dict(DEFAULT_KEYMAP)
    dup["draw_room_rect"] = "r"  # case-insensitive conflict with rotate_selected
    conflicts = find_conflicts(dup)
    assert "R" in conflicts
    assert set(conflicts["R"]) == {"draw_room_rect", "rotate_selected"}

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = os.path.join(tmp, "keys.json")
        custom = dict(DEFAULT_KEYMAP)
        custom["draw_room_rect"] = "Ctrl+B"
        custom["rotate_selected"] = "t"
        saved = save_keymap(custom, path=cfg_path)
        assert os.path.isfile(saved)

        loaded = load_keymap(path=cfg_path)
        assert loaded["draw_room_rect"] == "Ctrl+B"
        assert loaded["rotate_selected"] == "T"
        assert loaded["rotate_selected_fine"] == "Shift+R"

        # Corrupt JSON falls back gracefully to DEFAULT_KEYMAP
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write("{invalid json")
        fallback = load_keymap(path=cfg_path)
        assert fallback == DEFAULT_KEYMAP


def test_keymap_match_action_custom_remapping_and_aliases():
    from keybindings import DEFAULT_KEYMAP, match_action

    assert match_action(DEFAULT_KEYMAP, "R") == "rotate_selected"
    assert match_action(DEFAULT_KEYMAP, "Shift+R") == "rotate_selected_fine"
    assert match_action(DEFAULT_KEYMAP, "B") == "draw_room_rect"

    # Standard convenience aliases when default primary keys remain active
    assert match_action(DEFAULT_KEYMAP, "=") == "scale_up"
    assert match_action(DEFAULT_KEYMAP, "]") == "scale_up"
    assert match_action(DEFAULT_KEYMAP, "[") == "scale_down"
    assert match_action(DEFAULT_KEYMAP, "_") == "scale_down"
    assert match_action(DEFAULT_KEYMAP, "Backspace") == "delete_selected"

    # Custom remapping routes cleanly without colliding with old defaults
    custom = dict(DEFAULT_KEYMAP)
    custom["draw_room_rect"] = "R"
    custom["rotate_selected"] = "T"
    assert match_action(custom, "R") == "draw_room_rect"
    assert match_action(custom, "T") == "rotate_selected"
    assert match_action(custom, "B") is None


def test_menubar_theme_styles_and_main_window_ast():
    from theme import build_stylesheet, get_theme

    for mode in ("dark", "light"):
        qss = build_stylesheet(get_theme(mode))
        assert "QMenuBar" in qss, f"Missing QMenuBar style in {mode} theme"
        assert "QMenu" in qss, f"Missing QMenu style in {mode} theme"
        assert "QKeySequenceEdit" in qss, f"Missing QKeySequenceEdit style in {mode} theme"

    mw_path = os.path.join(ROOT_DIR, "main_window.py")
    with open(mw_path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename="main_window.py")

    classes = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    funcs = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "KeyMappingDialog" in classes
    assert "_build_menubar" in funcs
    assert "on_open_key_mapping_dialog" in funcs
    assert "on_export_all_glb" in funcs
