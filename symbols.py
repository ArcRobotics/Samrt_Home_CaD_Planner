"""Dual-mode symbol catalog & cable definitions (v1.2).

Includes custom asset icon support (SVG/PNG) with crisp 1-to-1 programmatic vector fallback
for both PyQt6 QPainter and ReportLab PDF export.
"""
from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple


@dataclass(frozen=True)
class SymbolSpec:
    key: str
    display_name: str
    default_model: str
    category: str
    shape: str
    code: str
    stroke_hex: str
    fill_hex: str
    note_triggers: Tuple[str, ...] = ()


SYMBOL_CATALOG: Dict[str, SymbolSpec] = {
    "screen_12in": SymbolSpec(
        key="screen_12in",
        display_name="KNX 12-inch Touch Screen",
        default_model="PG12-KNX-EU",
        category="field_ui",
        shape="screen_rect",
        code="12\"",
        stroke_hex="#0F172A",
        fill_hex="#6366F1",
        note_triggers=("height_140", "screen_cat6"),
    ),
    "screen_10in": SymbolSpec(
        key="screen_10in",
        display_name="KNX 10.36-inch Touch Screen",
        default_model="PG10-KNX-EU",
        category="field_ui",
        shape="screen_rect",
        code="10\"",
        stroke_hex="#0F172A",
        fill_hex="#38BDF8",
        note_triggers=("height_140", "screen_cat6"),
    ),
    "screen_8in": SymbolSpec(
        key="screen_8in",
        display_name="KNX 8-inch Touch Screen",
        default_model="PG71-KNX-EU",
        category="field_ui",
        shape="screen_rect",
        code="8\"",
        stroke_hex="#0F172A",
        fill_hex="#2563EB",
        note_triggers=("height_140", "screen_cat6"),
    ),
    "screen_4in": SymbolSpec(
        key="screen_4in",
        display_name="KNX 4-inch Touch Screen",
        default_model="PS51-KNX-EU",
        category="field_ui",
        shape="screen_rect",
        code="4\"",
        stroke_hex="#0F172A",
        fill_hex="#0EA5E9",
        note_triggers=("height_140", "screen_cat6"),
    ),
    "switch_display_4g": SymbolSpec(
        key="switch_display_4g",
        display_name="KNX Multi-Functional Display Keypad 4G",
        default_model="WRKT62045FA",
        category="field_ui",
        shape="display_sw",
        code="KP",
        stroke_hex="#1E293B",
        fill_hex="#F59E0B",
        note_triggers=("height_140",),
    ),
    "pushbutton_4g": SymbolSpec(
        key="pushbutton_4g",
        display_name="KNX Modular Push Button Multi Color+Temp 4G",
        default_model="WRKT64245NC",
        category="field_ui",
        shape="keypad_4g",
        code="4G",
        stroke_hex="#1E293B",
        fill_hex="#FACC15",
        note_triggers=("height_140",),
    ),
    "pushbutton_2g": SymbolSpec(
        key="pushbutton_2g",
        display_name="KNX Modular Push Button Multi Color+Temp 2G",
        default_model="WRKT64225NC",
        category="field_ui",
        shape="keypad_2g",
        code="2G",
        stroke_hex="#1E293B",
        fill_hex="#FDE047",
        note_triggers=("height_140",),
    ),
    "dry_contact": SymbolSpec(
        key="dry_contact",
        display_name="KNX Dry Contact Interface",
        default_model="KNX-DC",
        category="field_ui",
        shape="dry_contact",
        code="DC",
        stroke_hex="#1E293B",
        fill_hex="#94A3B8",
        note_triggers=(),
    ),
    "curtain_motor": SymbolSpec(
        key="curtain_motor",
        display_name="KNX Curtain Motor (AC220V)",
        default_model="knx-MWc1-bp.10",
        category="field_motor",
        shape="curtain_m",
        code="CM",
        stroke_hex="#065F46",
        fill_hex="#10B981",
        note_triggers=("curtain_pocket",),
    ),
    "shutter_motor": SymbolSpec(
        key="shutter_motor",
        display_name="KNX Shutter Motor",
        default_model="KNX-SH",
        category="field_motor",
        shape="shutter",
        code="SH",
        stroke_hex="#0F766E",
        fill_hex="#2DD4BF",
        note_triggers=("lighting_returns",),
    ),
    "rollup_motor": SymbolSpec(
        key="rollup_motor",
        display_name="KNX Roll-Up Blind Motor",
        default_model="KNX-RU",
        category="field_motor",
        shape="rollup",
        code="RU",
        stroke_hex="#115E59",
        fill_hex="#5EEAD4",
        note_triggers=(),
    ),
    "ir_ac_tx": SymbolSpec(
        key="ir_ac_tx",
        display_name="KNX AC IR Transmitter / Receiver",
        default_model="WRKT26401NC",
        category="field_ac",
        shape="ir_ac",
        code="AC",
        stroke_hex="#0369A1",
        fill_hex="#7DD3FC",
        note_triggers=("ac_cat6",),
    ),
    "heating_ctrl": SymbolSpec(
        key="heating_ctrl",
        display_name="KNX Heating / Thermostat Actuator",
        default_model="KNX-HT",
        category="field_ac",
        shape="heating",
        code="HT",
        stroke_hex="#9A3412",
        fill_hex="#FDBA74",
        note_triggers=(),
    ),
    "intercom": SymbolSpec(
        key="intercom",
        display_name="SIP Video Door Phone (Intercom)",
        default_model="E12S-2",
        category="field_entry",
        shape="intercom",
        code="IC",
        stroke_hex="#7C2D12",
        fill_hex="#FB923C",
        note_triggers=("intercom_cat6", "height_140"),
    ),
    "access_point": SymbolSpec(
        key="access_point",
        display_name="Wi-Fi Access Point (Ceiling/Wall)",
        default_model="WIFI-AP",
        category="field_network",
        shape="wifi_ap",
        code="AP",
        stroke_hex="#1D4ED8",
        fill_hex="#60A5FA",
        note_triggers=("ap_cat6",),
    ),
    "ha_panel": SymbolSpec(
        key="ha_panel",
        display_name="HA (Home Automation Panel)",
        default_model="KNX-DB",
        category="panel",
        shape="ha_panel",
        code="HA",
        stroke_hex="#991B1B",
        fill_hex="#EF4444",
        note_triggers=("lighting_returns",),
    ),
    "presence_sensor": SymbolSpec(
        key="presence_sensor",
        display_name="Presence Sensor",
        default_model="WRKT32015NC",
        category="field_sensor",
        shape="presence",
        code="PS",
        stroke_hex="#4C1D95",
        fill_hex="#C4B5FD",
        note_triggers=(),
    ),
    "pir_sensor": SymbolSpec(
        key="pir_sensor",
        display_name="PIR / Motion Sensor",
        default_model="PIR",
        category="field_sensor",
        shape="pir",
        code="PIR",
        stroke_hex="#5B21B6",
        fill_hex="#A78BFA",
        note_triggers=(),
    ),
    "flood_detector": SymbolSpec(
        key="flood_detector",
        display_name="Bus Water / Flood Detector",
        default_model="LD-81",
        category="field_sensor",
        shape="flood",
        code="WS",
        stroke_hex="#0C4A6E",
        fill_hex="#38BDF8",
        note_triggers=(),
    ),
    "gas_sensor": SymbolSpec(
        key="gas_sensor",
        display_name="Gas Sensor 12V with Relay",
        default_model="GS-12V",
        category="field_sensor",
        shape="gas",
        code="GS",
        stroke_hex="#B91C1C",
        fill_hex="#FCA5A5",
        note_triggers=(),
    ),
    "gas_valve": SymbolSpec(
        key="gas_valve",
        display_name="Automated Gas Shut-Off Valve",
        default_model="GV-12V",
        category="field_sensor",
        shape="valve",
        code="GV",
        stroke_hex="#991B1B",
        fill_hex="#F87171",
        note_triggers=(),
    ),
    "smoke_sensor": SymbolSpec(
        key="smoke_sensor",
        display_name="KNX / Bus Smoke Detector",
        default_model="SMK-01",
        category="field_sensor",
        shape="smoke",
        code="SMK",
        stroke_hex="#7F1D1D",
        fill_hex="#FECACA",
        note_triggers=(),
    ),
    "speaker": SymbolSpec(
        key="speaker",
        display_name="Central Ceiling Speaker (Sound System)",
        default_model="Qi-65-cb",
        category="field_av",
        shape="speaker",
        code="SPK",
        stroke_hex="#1E3A8A",
        fill_hex="#93C5FD",
        note_triggers=(),
    ),
    "speaker_standalone": SymbolSpec(
        key="speaker_standalone",
        display_name="Standalone Zone Ceiling Speaker (6\")",
        default_model="SPK-6W",
        category="field_av",
        shape="speaker",
        code="S-SPK",
        stroke_hex="#6B21A8",
        fill_hex="#D8B4FE",
        note_triggers=(),
    ),
    "amplifier": SymbolSpec(
        key="amplifier",
        display_name="Central Multi-Room Smart Amplifier",
        default_model="AMP-E1",
        category="field_av",
        shape="amp",
        code="AMP",
        stroke_hex="#312E81",
        fill_hex="#818CF8",
        note_triggers=(),
    ),
    "amp_standalone": SymbolSpec(
        key="amp_standalone",
        display_name="Standalone Wall-Mount Amplifier (86-Box)",
        default_model="AMP-86",
        category="field_av",
        shape="amp_standalone",
        code="S-AMP",
        stroke_hex="#581C87",
        fill_hex="#C084FC",
        note_triggers=(),
    ),
    "home_cinema": SymbolSpec(
        key="home_cinema",
        display_name="Home Cinema Receiver / System",
        default_model="AV-HC",
        category="field_av",
        shape="cinema",
        code="HC",
        stroke_hex="#4338CA",
        fill_hex="#A5B4FC",
        note_triggers=(),
    ),
    "alexa_voice": SymbolSpec(
        key="alexa_voice",
        display_name="Voice Control Hub (Alexa)",
        default_model="ALX-HUB",
        category="field_av",
        shape="voice",
        code="ALX",
        stroke_hex="#0E7490",
        fill_hex="#67E8F9",
        note_triggers=(),
    ),
    "socket_220v": SymbolSpec(
        key="socket_220v",
        display_name="Socket 220 V",
        default_model="220V",
        category="field_power",
        shape="socket",
        code="220V",
        stroke_hex="#92400E",
        fill_hex="#FDE68A",
        note_triggers=(),
    ),
    "door_lock": SymbolSpec(
        key="door_lock",
        display_name="Smart Door Lock",
        default_model="SL50",
        category="field_entry",
        shape="door_lock",
        code="DL",
        stroke_hex="#334155",
        fill_hex="#CBD5E1",
        note_triggers=(),
    ),
    "door_sensor": SymbolSpec(
        key="door_sensor",
        display_name="Magnetic Door / Window Sensor",
        default_model="DS-MAG",
        category="field_sensor",
        shape="door_sensor",
        code="DS",
        stroke_hex="#92400E",
        fill_hex="#FCD34D",
        note_triggers=(),
    ),
    "siren": SymbolSpec(
        key="siren",
        display_name="Security Alarm Siren",
        default_model="SRN-12V",
        category="field_sensor",
        shape="siren",
        code="SRN",
        stroke_hex="#991B1B",
        fill_hex="#F87171",
        note_triggers=(),
    ),
    "water_valve": SymbolSpec(
        key="water_valve",
        display_name="Motorized Water Solenoid Valve (AC 220V)",
        default_model="2W160-15",
        category="field_sensor",
        shape="water_valve",
        code="WV",
        stroke_hex="#0369A1",
        fill_hex="#38BDF8",
        note_triggers=(),
    ),
    "cctv_indoor": SymbolSpec(
        key="cctv_indoor",
        display_name="Indoor Dome IP Camera (PoE)",
        default_model="DS-2CD1163G2",
        category="field_security",
        shape="cctv_dome",
        code="CAM-I",
        stroke_hex="#1E293B",
        fill_hex="#60A5FA",
        note_triggers=(),
    ),
    "cctv_outdoor": SymbolSpec(
        key="cctv_outdoor",
        display_name="Outdoor Bullet IP Camera (PoE)",
        default_model="DS-2CD1063G2",
        category="field_security",
        shape="cctv_bullet",
        code="CAM-O",
        stroke_hex="#0F172A",
        fill_hex="#38BDF8",
        note_triggers=(),
    ),
    "nvr": SymbolSpec(
        key="nvr",
        display_name="Network Video Recorder (NVR)",
        default_model="DS-7616NI-K1",
        category="panel_network",
        shape="nvr",
        code="NVR",
        stroke_hex="#1E3A8A",
        fill_hex="#93C5FD",
        note_triggers=(),
    ),
    "poe_switch": SymbolSpec(
        key="poe_switch",
        display_name="PoE Network Switch",
        default_model="POE-SW",
        category="panel_network",
        shape="poe_switch",
        code="SW",
        stroke_hex="#0E7490",
        fill_hex="#67E8F9",
        note_triggers=(),
    ),
    "network_rack": SymbolSpec(
        key="network_rack",
        display_name="Network / CCTV Rack (NVR + HDD + PoE Switch)",
        default_model="NET-RACK",
        category="panel_network",
        shape="network_rack",
        code="RACK",
        stroke_hex="#1E3A8A",
        fill_hex="#3B82F6",
        note_triggers=(),
    ),
    "piano_stairs": SymbolSpec(
        key="piano_stairs",
        display_name="Piano Stairs Lighting Controller",
        default_model="KNX-STAIR",
        category="field_ui",
        shape="stairs",
        code="ST",
        stroke_hex="#0F766E",
        fill_hex="#5EEAD4",
        note_triggers=(),
    ),
    "outdoor_speaker": SymbolSpec(
        key="outdoor_speaker",
        display_name="Outdoor Weatherproof Speaker",
        default_model="AV-OSPK",
        category="field_av",
        shape="speaker",
        code="OSP",
        stroke_hex="#0F766E",
        fill_hex="#67E8F9",
        note_triggers=(),
    ),
    "generic_device": SymbolSpec(
        key="generic_device",
        display_name="Automation Device",
        default_model="KNX",
        category="other",
        shape="generic",
        code="DEV",
        stroke_hex="#334155",
        fill_hex="#94A3B8",
        note_triggers=(),
    ),
}


# Centralized engineering classification sets for Auto-Routing & Auto-Callouts
SCREEN_KEYS: Set[str] = {"screen_4in", "screen_8in", "screen_10in", "screen_12in"}
KEYPAD_KEYS: Set[str] = {"switch_display_4g", "pushbutton_4g", "pushbutton_2g"}
CCTV_KEYS: Set[str] = {"cctv_indoor", "cctv_outdoor"}
HEIGHT_140_KEYS: Set[str] = SCREEN_KEYS | KEYPAD_KEYS | {"intercom", "amp_standalone"}
CAT6_RACK_CALLOUT_KEYS: Set[str] = SCREEN_KEYS | {"access_point", "intercom"} | CCTV_KEYS
CAT6_STAR_KEYS: Set[str] = SCREEN_KEYS | {"access_point", "intercom"} | CCTV_KEYS
CENTRAL_SPEAKER_KEYS: Set[str] = {"speaker", "outdoor_speaker"}
STANDALONE_SPEAKER_KEYS: Set[str] = {"speaker_standalone"}
KNX_LOOP_KEYS: Set[str] = (
    KEYPAD_KEYS
    | {
        "dry_contact",
        "curtain_motor",
        "shutter_motor",
        "rollup_motor",
        "ir_ac_tx",
        "heating_ctrl",
        "presence_sensor",
        "pir_sensor",
        "flood_detector",
        "gas_sensor",
        "gas_valve",
        "water_valve",
        "smoke_sensor",
        "door_lock",
        "door_sensor",
        "siren",
        "piano_stairs",
    }
)


@dataclass(frozen=True)
class CableSpec:
    key: str
    label_en: str
    label_ar: str
    color_hex: str
    dash_pattern: Tuple[float, ...]  # empty = solid


CABLE_CATALOG: Dict[str, CableSpec] = {
    "knx": CableSpec("knx", "KNX Bus Loop 2x2x0.8mm", "KNX Bus Loop (4*0.8 mm)", "#16A34A", ()),
    "knx_aux": CableSpec("knx_aux", "KNX Auxiliary Loop (Parallel)", "كابل مساعد موازي (Aux Loop)", "#F97316", (5.0, 3.0)),
    "knx_direct": CableSpec("knx_direct", "KNX Direct Wire (Screens -> Panel)", "كابل KNX مباشر للشاشات للوحة", "#06B6D4", ()),
    "cat6": CableSpec("cat6", "Cat 6 Cable (to Rack)", "كابل كات 6 من الراك", "#2563EB", (6.0, 3.0)),
    "speaker": CableSpec("speaker", "Speaker Cable", "كابل سماعات", "#9333EA", (4.0, 2.0, 1.5, 2.0)),
    "power": CableSpec("power", "Power Cable 220V", "كابل كهرباء", "#DC2626", ()),
}


STANDARD_ARABIC_NOTES: Dict[str, str] = {
    "lighting_returns": "جميع رواجع الإنارات ومواتير الشاترات يتم تجميعها عند لوحة الأوتوميشن.",
    "ac_cat6": "جميع وحدات التكييف عند كل ريسيفر تتطلب كابل كات 6 قادم من لوحة الأوتوميشن.",
    "height_140": "كل أجهزة الأوتوميشن من شاشات وكيبادات وغيره يتم تثبيتها على ارتفاع 140 سم من الأرض والبوكس الخلفي يكون 7*7.",
    "screen_cat6": "جميع الشاشات تتطلب كابل KNX مباشر إلى لوحة الأوتوميشن بالإضافة إلى كابل كات 6 مباشر من الراك.",
    "ap_cat6": "جميع نقاط الـ Access Point تتطلب كابل كات 6 مباشر من الراك.",
    "curtain_pocket": "عمل بيت الستارة الدابل يجب أن لا يقل عن 25 سنتي مع توفير مخرج كهرباء 220 فولت وكابل KNX.",
    "intercom_cat6": "يتم توصيل كابل كات 6 للإنتركم من الراك.",
}


STANDARD_CALLOUT_PRESETS: List[str] = [
    "كابل كات 6 من الراك",
    "ارتفاع 140 سم من الأرض",
    "كابل كات 6 من الراك | ارتفاع 140 سم",
    "كابل كات 6 من لوحة الأوتوميشن",
    "مخرج كهرباء 220 فولت + كابل KNX",
    "لوحة الأوتوميشن",
]


def hex_to_rgb01(color_hex: str) -> Tuple[float, float, float]:
    h = color_hex.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def hex_to_rgb255(color_hex: str) -> Tuple[int, int, int]:
    h = color_hex.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def find_asset_file(symbol_key: str, assets_dir: str) -> Optional[str]:
    """Return path to custom SVG/PNG asset matching symbol_key, or None to use vector fallback."""
    if not assets_dir or not os.path.isdir(assets_dir):
        return None
    for ext in (".svg", ".png", ".jpg", ".jpeg"):
        candidate = os.path.join(assets_dir, f"{symbol_key}{ext}")
        if os.path.isfile(candidate):
            return candidate
    return None


def draw_symbol_reportlab(
    c,
    symbol_key: str,
    cx: float,
    cy: float,
    size: float,
    rotation_deg: float = 0.0,
    assets_dir: str = "",
    prefer_assets: bool = True,
) -> None:
    """Draw either the custom asset icon (PNG/JPG) or crisp programmatic vector symbol onto a ReportLab canvas."""
    spec = SYMBOL_CATALOG.get(symbol_key, SYMBOL_CATALOG["generic_device"])
    c.saveState()
    c.translate(cx, cy)
    if rotation_deg:
        c.rotate(rotation_deg)

    asset_path = find_asset_file(symbol_key, assets_dir) if prefer_assets else None
    if asset_path and asset_path.lower().endswith((".png", ".jpg", ".jpeg")):
        try:
            c.drawImage(
                asset_path,
                -size / 2.0,
                -size / 2.0,
                width=size,
                height=size,
                preserveAspectRatio=True,
                mask="auto",
            )
            c.restoreState()
            return
        except Exception:
            pass

    sr, sg, sb = hex_to_rgb01(spec.stroke_hex)
    fr, fg, fb = hex_to_rgb01(spec.fill_hex)
    half = size / 2.0
    lw = max(0.55, size * 0.06)
    c.setLineWidth(lw)
    c.setStrokeColorRGB(sr, sg, sb)
    c.setFillColorRGB(fr, fg, fb)

    shape = spec.shape
    if shape == "screen_rect":
        c.roundRect(-half * 1.15, -half * 0.78, size * 1.15, size * 0.78, size * 0.12, stroke=1, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.rect(-half * 0.92, -half * 0.56, size * 0.92, size * 0.56, stroke=0, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(4.0, size * 0.34))
        c.drawCentredString(0, -size * 0.12, spec.code)
    elif shape in ("keypad_4g", "keypad_2g", "display_sw"):
        c.roundRect(-half, -half, size, size, size * 0.1, stroke=1, fill=1)
        c.setStrokeColorRGB(sr, sg, sb)
        c.setLineWidth(lw * 0.75)
        if shape == "keypad_4g":
            c.line(0, -half, 0, half)
            c.line(-half, 0, half, 0)
        elif shape == "keypad_2g":
            c.line(0, -half, 0, half)
        else:
            c.setFillColorRGB(0.08, 0.12, 0.2)
            c.rect(-half * 0.75, 0, size * 0.75, half * 0.72, stroke=0, fill=1)
            c.line(0, -half, 0, 0)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.8, size * 0.28))
        c.drawCentredString(0, -half - size * 0.32, spec.code)
    elif shape == "ha_panel":
        c.rect(-half * 1.25, -half * 0.85, size * 1.25, size * 0.85, stroke=1, fill=1)
        c.setFillColorRGB(1, 1, 1)
        p = c.beginPath()
        p.moveTo(-half * 1.25, -half * 0.85)
        p.lineTo(half * 1.25, half * 0.85)
        p.lineTo(half * 1.25, -half * 0.85)
        p.close()
        c.drawPath(p, stroke=1, fill=1)
        c.setFillColorRGB(0.08, 0.08, 0.08)
        c.setFont("Helvetica-Bold", max(4.8, size * 0.42))
        c.drawCentredString(0, -size * 0.14, "HA")
    elif shape in ("curtain_m", "shutter", "rollup"):
        if shape == "curtain_m":
            c.circle(0, 0, half * 0.85, stroke=1, fill=1)
            c.setLineWidth(lw * 1.1)
            c.line(-half * 1.35, 0, -half * 0.85, 0)
            c.line(half * 0.85, 0, half * 1.35, 0)
        else:
            c.rect(-half * 1.05, -half * 0.72, size * 1.05, size * 0.72, stroke=1, fill=1)
            c.line(-half * 1.05, half * 0.2, half * 1.05, half * 0.2)
            c.line(-half * 1.05, -half * 0.2, half * 1.05, -half * 0.2)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(4.0, size * 0.32))
        c.drawCentredString(0, -size * 0.12, spec.code)
    elif shape in ("ir_ac", "heating"):
        p = c.beginPath()
        p.moveTo(0, half)
        p.lineTo(half, 0)
        p.lineTo(0, -half)
        p.lineTo(-half, 0)
        p.close()
        c.drawPath(p, stroke=1, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(4.0, size * 0.32))
        c.drawCentredString(0, -size * 0.11, spec.code)
    elif shape == "wifi_ap":
        c.circle(0, 0, half * 0.92, stroke=1, fill=1)
        c.setStrokeColorRGB(1, 1, 1)
        c.setLineWidth(lw * 0.9)
        c.arc(-half * 0.6, -half * 0.6, half * 0.6, half * 0.6, 35, 110)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(4.0, size * 0.32))
        c.drawCentredString(0, -size * 0.14, "AP")
    elif shape in ("valve", "water_valve"):
        # Bowtie valve symbol
        p = c.beginPath()
        p.moveTo(-half, -half * 0.65)
        p.lineTo(-half, half * 0.65)
        p.lineTo(half, -half * 0.65)
        p.lineTo(half, half * 0.65)
        p.close()
        c.drawPath(p, stroke=1, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.6, size * 0.28))
        c.drawCentredString(0, -half - size * 0.25, spec.code)
    elif shape == "cctv_dome":
        c.circle(0, 0, half * 0.92, stroke=1, fill=1)
        c.setFillColorRGB(0.06, 0.09, 0.16)
        c.circle(0, 0, half * 0.42, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.circle(-half * 0.14, half * 0.14, half * 0.11, stroke=0, fill=1)
    elif shape == "cctv_bullet":
        c.roundRect(-half * 1.05, -half * 0.24, size * 0.85, size * 0.48, size * 0.08, stroke=1, fill=1)
        p = c.beginPath()
        p.moveTo(half * 0.55, -half * 0.35)
        p.lineTo(half * 1.05, -half * 0.62)
        p.lineTo(half * 1.05, half * 0.62)
        p.lineTo(half * 0.55, half * 0.35)
        p.close()
        c.setFillColorRGB(0.06, 0.09, 0.16)
        c.drawPath(p, stroke=1, fill=1)
    elif shape in ("nvr", "poe_switch", "network_rack"):
        if shape == "network_rack":
            c.rect(-half * 1.25, -half * 0.9, size * 1.25, size * 0.9, stroke=1, fill=1)
            c.setStrokeColorRGB(1, 1, 1)
            c.line(-half * 1.05, -half * 0.3, half * 1.05, -half * 0.3)
            c.line(-half * 1.05, half * 0.3, half * 1.05, half * 0.3)
            c.setFillColorRGB(1, 1, 1)
            c.setFont("Helvetica-Bold", max(3.6, size * 0.28))
            c.drawCentredString(0, -size * 0.1, "RACK")
        else:
            c.roundRect(-half * 1.15, -half * 0.31, size * 1.15, size * 0.62, size * 0.08, stroke=1, fill=1)
            c.setFillColorRGB(sr, sg, sb)
            c.setFont("Helvetica-Bold", max(3.6, size * 0.30))
            c.drawCentredString(0, -size * 0.1, spec.code)
    elif shape == "intercom":
        c.roundRect(-half * 0.72, -half * 1.05, size * 0.72, size * 1.05, size * 0.12, stroke=1, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.circle(0, half * 0.35, half * 0.28, stroke=1, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.8, size * 0.30))
        c.drawCentredString(0, -half * 0.55, "IC")
    elif shape in ("pir", "presence", "flood", "gas", "smoke", "voice", "siren"):
        c.circle(0, 0, half * 0.92, stroke=1, fill=1)
        if shape in ("presence", "smoke"):
            c.setFillColorRGB(1, 1, 1)
            c.circle(0, 0, half * 0.58, stroke=1, fill=0)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.8, size * 0.30))
        c.drawCentredString(0, -size * 0.11, spec.code)
    elif shape == "speaker":
        p = c.beginPath()
        p.moveTo(-half * 0.8, -half * 0.45)
        p.lineTo(-half * 0.2, -half * 0.45)
        p.lineTo(half * 0.65, -half * 0.95)
        p.lineTo(half * 0.65, half * 0.95)
        p.lineTo(-half * 0.2, half * 0.45)
        p.lineTo(-half * 0.8, half * 0.45)
        p.close()
        c.drawPath(p, stroke=1, fill=1)
    elif shape in ("amp", "amp_standalone", "cinema", "dry_contact", "door_sensor", "stairs"):
        c.rect(-half * 1.05, -half * 0.75, size * 1.05, size * 0.75, stroke=1, fill=1)
        if shape == "amp_standalone":
            c.setFillColorRGB(1, 1, 1)
            c.rect(-half * 0.72, 0.08 * half, size * 0.72, half * 0.42, stroke=0, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.4, size * 0.26))
        c.drawCentredString(0, -size * 0.11, spec.code)
    elif shape == "socket":
        c.circle(0, 0, half * 0.85, stroke=1, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.circle(-half * 0.3, 0, half * 0.13, stroke=0, fill=1)
        c.circle(half * 0.3, 0, half * 0.13, stroke=0, fill=1)
    elif shape == "door_lock":
        c.roundRect(-half * 0.75, -half * 0.75, size * 0.75, size * 0.75, size * 0.1, stroke=1, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.8, size * 0.34))
        c.drawCentredString(0, -size * 0.12, "DL")
    else:
        c.rect(-half, -half, size, size, stroke=1, fill=1)
        c.setFillColorRGB(sr, sg, sb)
        c.setFont("Helvetica-Bold", max(3.8, size * 0.30))
        c.drawCentredString(0, -size * 0.11, spec.code)

    c.restoreState()
