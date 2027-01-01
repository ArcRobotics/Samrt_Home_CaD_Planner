"""Arc CAD Automation Mapper — Dual Brand Theme System.

Sourced from ArcRobotics Theme.py:
- Dark Theme:  Atomica.AI Official Brand Palette (#EB622E Orange, #A8441B Rust, #1F2329 Graphite, #16191D Action Ink, #F8F7F4 Warm White)
- Light Theme: PMI Brand Palette (#4F17A8 Violet, #05BFE0 Aqua, #C94A00 Tangerine, #FFFFFF White, #14042E Deep Violet)
"""
from __future__ import annotations
from typing import Dict

THEME_DARK: Dict[str, str] = {
    "bg_root": "#16191D",          # Atomica Action Ink — deepest graphite base
    "bg_surface": "#1F2329",       # Atomica Graphite — primary dark surface
    "bg_card": "#262B33",          # Elevated graphite card container
    "bg_subcard": "#1B1F24",       # Recessed dark inner layer for inputs/headers
    "border_default": "#323842",   # Subtle graphite structural border
    "border_focus": "#F2794B",     # Bright Atomica Orange focus ring
    "accent_yellow": "#EB622E",    # Atomica Orange — primary action & active accent
    "primary_hover": "#F2794B",    # Bright orange hover for primary buttons
    "accent_amber": "#A8441B",     # Atomica Rust — secondary deep-orange accent
    "accent_gold": "#F28B63",      # Warm orange highlight for status/toggle indicators
    "accent_text": "#EB622E",      # High-contrast orange accent text on dark graphite
    "accent_hover": "#BF4E20",     # Hover state for secondary rust accent button
    "text_primary": "#F8F7F4",     # Atomica Warm White — primary text
    "text_secondary": "#9AA2AC",   # Lightened Slate — accessible secondary text on dark
    "text_on_yellow": "#16191D",   # Atomica Action Ink — label text over orange buttons
    "danger_bg": "#D13B32",        # Warm clinical red for destructive actions
    "danger_hover": "#B52E26",     # Deeper red hover state
    "secondary_btn": "#2A3039",    # Graphite secondary button surface
    "secondary_hover": "#353C47",  # Lighter graphite interactive hover state
}

THEME_LIGHT: Dict[str, str] = {
    "bg_root": "#F6F5F9",          # Soft violet-tinted light canvas
    "bg_surface": "#FFFFFF",       # PMI crisp white primary surface
    "bg_card": "#FFFFFF",          # Elevated white card container
    "bg_subcard": "#F1EFF7",       # Recessed cool-lavender inner layer for inputs/headers
    "border_default": "#DDD9E6",   # Subtle violet-gray structural border
    "border_focus": "#05BFE0",     # PMI Aqua — bright focus ring & interactive highlight
    "accent_yellow": "#4F17A8",    # PMI Violet — primary action buttons & selections
    "primary_hover": "#3B1080",    # Deeper PMI Violet hover state
    "accent_amber": "#C94A00",     # PMI Tangerine — secondary action accent
    "accent_gold": "#007C92",      # Accessible deep PMI Aqua — status banner & toggle text
    "accent_text": "#4F17A8",      # PMI Violet — titles, group headers, active tabs
    "accent_hover": "#A83D00",     # Deeper Tangerine hover state
    "text_primary": "#14042E",     # PMI Deep Violet — primary ink & headlines
    "text_secondary": "#534B66",   # Muted slate-violet supporting text
    "text_on_yellow": "#FFFFFF",   # Crisp white text over primary violet buttons
    "danger_bg": "#C81E3A",        # High-contrast red for destructive actions
    "danger_hover": "#A6162E",     # Deeper red hover state
    "secondary_btn": "#ECEAF3",    # Soft lavender-gray secondary button surface
    "secondary_hover": "#DFDCEB",  # Interactive hover state for secondary buttons
}

THEME = THEME_DARK


def get_theme(mode: str = "dark") -> Dict[str, str]:
    return THEME_LIGHT if str(mode).lower() == "light" else THEME_DARK


def build_stylesheet(theme: Dict[str, str]) -> str:
    """Generate scoped PyQt6 QSS from a THEME dictionary (including CAD toolbar & studio widgets)."""
    t = theme
    accent_text = t.get("accent_text", t["accent_yellow"])
    accent_hover = t.get("accent_hover", t["accent_amber"])
    primary_hover = t.get("primary_hover", t["border_focus"])
    return f"""
QMainWindow, QDialog, QWidget {{
    background-color: {t["bg_root"]};
    color: {t["text_primary"]};
    font-family: "Inter", "Segoe UI", Arial, sans-serif;
    font-size: 12px;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background-color: {t["bg_root"]};
    border: none;
}}
QToolBar {{
    background-color: {t["bg_surface"]};
    border-bottom: 1px solid {t["border_default"]};
    spacing: 4px;
    padding: 4px 6px;
}}
QToolBar QToolButton {{
    background-color: {t["secondary_btn"]};
    color: {t["text_primary"]};
    border: 1px solid {t["border_default"]};
    border-radius: 4px;
    padding: 4px 7px;
    font-weight: 600;
}}
QToolBar QToolButton:hover {{
    background-color: {t["secondary_hover"]};
    border-color: {t["border_focus"]};
}}
QGroupBox {{
    background-color: {t["bg_card"]};
    border: 1px solid {t["border_default"]};
    border-radius: 6px;
    margin-top: 11px;
    padding: 10px 8px 8px 8px;
    font-weight: 700;
    color: {accent_text};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: {accent_text};
    background-color: {t["bg_root"]};
}}
QGroupBox QLabel {{
    background-color: transparent;
    color: {t["text_primary"]};
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit {{
    background-color: {t["bg_subcard"]};
    border: 1px solid {t["border_default"]};
    border-radius: 4px;
    padding: 4px 6px;
    color: {t["text_primary"]};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QTextEdit:focus {{
    border: 1.5px solid {t["border_focus"]};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    background-color: {t["bg_surface"]};
    color: {t["text_secondary"]};
}}
QComboBox QAbstractItemView {{
    background-color: {t["bg_surface"]};
    color: {t["text_primary"]};
    border: 1px solid {t["border_focus"]};
    selection-background-color: {t["accent_yellow"]};
    selection-color: {t["text_on_yellow"]};
}}
QPushButton {{
    background-color: {t["secondary_btn"]};
    border: 1px solid {t["border_default"]};
    border-radius: 4px;
    padding: 5px 9px;
    color: {t["text_primary"]};
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {t["secondary_hover"]};
    border-color: {t["border_focus"]};
}}
QPushButton:checked {{
    background-color: {t["accent_yellow"]};
    border-color: {primary_hover};
    color: {t["text_on_yellow"]};
}}
QPushButton#PrimaryBtn, QPushButton#primaryBtn {{
    background-color: {t["accent_yellow"]};
    color: {t["text_on_yellow"]};
    border: 1px solid {t["accent_yellow"]};
    font-weight: 700;
}}
QPushButton#PrimaryBtn:hover, QPushButton#primaryBtn:hover {{
    background-color: {primary_hover};
    border-color: {primary_hover};
}}
QPushButton#AccentBtn, QPushButton#accentBtn {{
    background-color: {t["accent_amber"]};
    color: #FFFFFF;
    border: 1px solid {t["accent_amber"]};
    font-weight: 700;
}}
QPushButton#AccentBtn:hover, QPushButton#accentBtn:hover {{
    background-color: {accent_hover};
    border-color: {t["border_focus"]};
}}
QPushButton#DangerBtn, QPushButton#dangerBtn {{
    background-color: {t["danger_bg"]};
    color: #FFFFFF;
    border: 1px solid {t["danger_bg"]};
    font-weight: 700;
}}
QPushButton#DangerBtn:hover, QPushButton#dangerBtn:hover {{
    background-color: {t["danger_hover"]};
}}
QTableWidget, QListWidget {{
    background-color: {t["bg_surface"]};
    alternate-background-color: {t["bg_card"]};
    gridline-color: {t["border_default"]};
    border: 1px solid {t["border_default"]};
    border-radius: 5px;
    color: {t["text_primary"]};
    selection-background-color: {t["accent_yellow"]};
    selection-color: {t["text_on_yellow"]};
}}
QHeaderView::section {{
    background-color: {t["bg_subcard"]};
    color: {accent_text};
    padding: 5px;
    border: 1px solid {t["border_default"]};
    font-weight: 700;
}}
QTabWidget::pane {{
    border: 1px solid {t["border_default"]};
    background-color: {t["bg_surface"]};
    border-radius: 5px;
}}
QTabBar::tab {{
    background-color: {t["bg_subcard"]};
    color: {t["text_secondary"]};
    padding: 7px 12px;
    border: 1px solid {t["border_default"]};
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    font-weight: 600;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background-color: {t["bg_surface"]};
    color: {accent_text};
    border-bottom: 2px solid {t["accent_yellow"]};
}}
QTabBar::tab:hover:!selected {{
    background-color: {t["bg_card"]};
    color: {t["text_primary"]};
}}
QCheckBox {{
    spacing: 6px;
    color: {t["text_primary"]};
    background-color: transparent;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1.5px solid {t["border_default"]};
    background-color: {t["bg_subcard"]};
}}
QCheckBox::indicator:checked {{
    background-color: {t["accent_yellow"]};
    border-color: {t["accent_yellow"]};
}}
QStatusBar {{
    background-color: {t["bg_surface"]};
    color: {t["text_secondary"]};
    border-top: 1px solid {t["border_default"]};
}}
QSplitter::handle {{
    background-color: {t["border_default"]};
    width: 2px;
}}
QScrollBar:vertical {{
    background-color: {t["bg_subcard"]};
    width: 10px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical {{
    background-color: {t["border_default"]};
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {t["border_focus"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QMenuBar {{
    background-color: {t["bg_surface"]};
    color: {t["text_primary"]};
    border-bottom: 1px solid {t["border_default"]};
    padding: 2px 6px;
}}
QMenuBar::item {{
    background-color: transparent;
    padding: 4px 9px;
    border-radius: 4px;
    font-weight: 600;
}}
QMenuBar::item:selected {{
    background-color: {t["bg_card"]};
    color: {accent_text};
}}
QMenu {{
    background-color: {t["bg_surface"]};
    color: {t["text_primary"]};
    border: 1px solid {t["border_default"]};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {t["accent_yellow"]};
    color: {t["text_on_yellow"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["border_default"]};
    margin: 4px 8px;
}}
QKeySequenceEdit {{
    background-color: {t["bg_subcard"]};
    color: {t["text_primary"]};
    border: 1px solid {t["border_default"]};
    border-radius: 4px;
    padding: 3px 6px;
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}
QToolButton#CollapsibleHeader {{
    background-color: {t["bg_subcard"]};
    color: {accent_text};
    border: 1px solid {t["border_default"]};
    border-radius: 5px;
    padding: 6px 8px;
    font-weight: 700;
    text-align: left;
}}
QToolButton#CollapsibleHeader:hover {{
    background-color: {t["bg_card"]};
    border-color: {t["border_focus"]};
}}
QToolButton#CollapsibleHeader:checked {{
    border-bottom-left-radius: 0px;
    border-bottom-right-radius: 0px;
    border-bottom-color: transparent;
}}
QFrame#CollapsibleBody {{
    background-color: {t["bg_card"]};
    border: 1px solid {t["border_default"]};
    border-top: none;
    border-bottom-left-radius: 5px;
    border-bottom-right-radius: 5px;
}}
"""
