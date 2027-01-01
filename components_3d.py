"""Pure-Data 3D Smart-Home Component Shape Library & glTF 2.0 (.glb) Exporter (v2.2.0 — Zero PyQt6).

Defines multi-part real-world procedural 3D hardware models for every symbol in `SYMBOL_CATALOG`
(41 components), grounded in Arc/client reference photos and manufacturer datasheet dimensions.

Coordinate conventions (local component space, meters, right-handed Y-up):
  - `wall`, `window_wall`, `panel`: Back plate rests on `z = 0`; device protrudes along `+Z`
    into the room. `X` = width, `Y` = height (centered around `y = 0`).
  - `ceiling`: Ceiling flange rests on `y = 0`; device projects downward along `-Y`.
  - `floor`: Base rests on `y = 0`; extends upward along `+Y`; front faces `+Z`.

Exports:
  - `Part3D`, `Component3DSpec`, `COMPONENT_3D_CATALOG`
  - `get_component_3d_spec()`, `serialize_component_catalog()`, `find_custom_glb_overrides()`
  - `export_component_glb()`, `export_all_components_glb()` (pure-Python glTF 2.0 binary)
"""
from __future__ import annotations

import json
import math
import os
import struct
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple


VALID_PART_KINDS = ("box", "cylinder", "sphere", "hemisphere", "cone", "ring")
VALID_MOUNTS = ("wall", "window_wall", "ceiling", "floor", "panel")

CATEGORY_GROUPS: Tuple[str, ...] = (
    "Touch Screens",
    "KNX Keypads",
    "Motors & Shading",
    "Sensors & Safety",
    "CCTV & Security",
    "Audio & AV",
    "Panels & Network",
    "Entry & Power",
)


@dataclass(frozen=True)
class Part3D:
    """Single geometric primitive inside a procedural 3D component."""

    kind: str  # "box" | "cylinder" | "sphere" | "hemisphere" | "cone" | "ring"
    pos: Tuple[float, float, float]
    size: Tuple[float, float, float]
    rot: Tuple[float, float, float] = (0.0, 0.0, 0.0)  # Euler XYZ radians
    color: str = "#F8FAFC"
    roughness: float = 0.65
    metalness: float = 0.05
    emissive: str = ""
    emissive_intensity: float = 0.0
    opacity: float = 1.0
    texture: str = ""  # Optional procedural CanvasTexture key

    def to_dict(self) -> dict:
        d = {
            "kind": self.kind,
            "pos": [round(self.pos[0], 5), round(self.pos[1], 5), round(self.pos[2], 5)],
            "size": [round(self.size[0], 5), round(self.size[1], 5), round(self.size[2], 5)],
            "rot": [round(self.rot[0], 5), round(self.rot[1], 5), round(self.rot[2], 5)],
            "color": self.color,
            "roughness": round(self.roughness, 3),
            "metalness": round(self.metalness, 3),
            "opacity": round(self.opacity, 3),
        }
        if self.emissive:
            d["emissive"] = self.emissive
            d["emissive_intensity"] = round(self.emissive_intensity, 3)
        if self.texture:
            d["texture"] = self.texture
        return d


@dataclass(frozen=True)
class Component3DSpec:
    """Complete multi-part 3D hardware specification for a catalog symbol."""

    symbol_key: str
    title: str
    category_group: str
    reference_model: str
    mount: str  # "wall" | "window_wall" | "ceiling" | "floor" | "panel"
    default_height_m: float
    dimensions_m: Tuple[float, float, float]  # (width_m, height_m, depth_m)
    parts: Tuple[Part3D, ...]

    def to_dict(self) -> dict:
        return {
            "symbol_key": self.symbol_key,
            "title": self.title,
            "category_group": self.category_group,
            "reference_model": self.reference_model,
            "mount": self.mount,
            "default_height_m": round(self.default_height_m, 3),
            "dimensions_m": [
                round(self.dimensions_m[0], 4),
                round(self.dimensions_m[1], 4),
                round(self.dimensions_m[2], 4),
            ],
            "parts": [p.to_dict() for p in self.parts],
        }


# ---------------------------------------------------------------------------
# Reusable multi-part builders (keep specs concise, symmetric & true-to-scale)
# ---------------------------------------------------------------------------

_HALF_PI = math.pi * 0.5


def _build_akubela_pro_parts(w: float, h: float, d: float) -> Tuple[Part3D, ...]:
    """Brushed gunmetal bezel + flush glass UI + warm amber chin under-glow (image_2.png)."""
    bezel = 0.004
    return (
        # Gunmetal anodized outer chassis
        Part3D("box", (0.0, 0.0, d * 0.44), (w, h, d * 0.88), color="#4A4E56", roughness=0.35, metalness=0.72),
        # Slim matte-black inner border
        Part3D("box", (0.0, 0.001, d * 0.88), (w - bezel * 0.8, h - bezel * 0.8, d * 0.14), color="#121418", roughness=0.28, metalness=0.25),
        # Flush capacitive glass display with procedural Akubela UI texture
        Part3D("box", (0.0, 0.002, d * 0.96), (w - bezel * 2.0, h - bezel * 2.2, 0.002), color="#1C2434", roughness=0.10, metalness=0.15, emissive="#1E2B42", emissive_intensity=0.22, texture="akubela_pro"),
        # Chamfered lower aluminum chin bar
        Part3D("box", (0.0, -h * 0.47, d * 0.92), (w * 0.68, 0.006, 0.004), color="#3A3F47", roughness=0.32, metalness=0.78),
        # Warm amber LED ambient under-glow strip
        Part3D("box", (0.0, -h * 0.506, d * 0.62), (w * 0.60, 0.0045, 0.008), color="#FFCA7A", roughness=0.2, metalness=0.0, emissive="#FF9B38", emissive_intensity=1.45),
    )


def _build_shutter_parts() -> Tuple[Part3D, ...]:
    """Motorized exterior roller shutter (image_3.png / image_4.png)."""
    w, h = 1.20, 1.15
    head_h, head_d = 0.165, 0.180
    rail_w, rail_d = 0.052, 0.055
    slat_count = 11
    slat_area_h = h - head_h - 0.05
    slat_step = slat_area_h / slat_count
    slat_h = slat_step * 0.88
    parts: List[Part3D] = [
        # Main anthracite pelmet headbox (upper chamfered housing)
        Part3D("box", (0.0, h * 0.5 - head_h * 0.45, head_d * 0.5), (w, head_h * 0.82, head_d), color="#343A42", roughness=0.42, metalness=0.55),
        # Angled lower front lip of pelmet box
        Part3D("box", (0.0, h * 0.5 - head_h * 0.92, head_d * 0.42), (w, head_h * 0.24, head_d * 0.84), rot=(0.42, 0.0, 0.0), color="#2B3038", roughness=0.45, metalness=0.55),
        # Left & right vertical aluminum side guide rails
        Part3D("box", (-w * 0.5 + rail_w * 0.5, -head_h * 0.5, rail_d * 0.5), (rail_w, h - head_h, rail_d), color="#3A414A", roughness=0.42, metalness=0.58),
        Part3D("box", (w * 0.5 - rail_w * 0.5, -head_h * 0.5, rail_d * 0.5), (rail_w, h - head_h, rail_d), color="#3A414A", roughness=0.42, metalness=0.58),
        # Recessed dark window glass backing behind slats
        Part3D("box", (0.0, -head_h * 0.5, 0.006), (w - rail_w * 2.0, h - head_h, 0.008), color="#1F2937", roughness=0.14, metalness=0.35),
    ]
    top_y = h * 0.5 - head_h - slat_step * 0.5
    slat_w = w - rail_w * 1.92
    for i in range(slat_count):
        sy = top_y - i * slat_step
        shade = "#464E59" if i % 2 == 0 else "#343B45"
        parts.append(Part3D("box", (0.0, sy, 0.048), (slat_w, slat_h, 0.024), color=shade, roughness=0.46, metalness=0.48))
    # Weighted bottom bar with rubber seal
    parts.append(Part3D("box", (0.0, -h * 0.5 + 0.025, 0.052), (slat_w, 0.046, 0.032), color="#252A30", roughness=0.48, metalness=0.52))
    return tuple(parts)


def _build_curtain_parts() -> Tuple[Part3D, ...]:
    """Motorized curtain track, side motor, power drop to 86mm socket & pleated sheer (image_5.png)."""
    w, h = 1.40, 1.85
    track_y = h * 0.5 - 0.022
    motor_x = w * 0.5 - 0.055
    parts: List[Part3D] = [
        # White aluminum ceiling track rail
        Part3D("box", (-0.03, track_y, 0.075), (w - 0.11, 0.034, 0.034), color="#F4F4F5", roughness=0.38, metalness=0.22),
        # Track inner runner groove
        Part3D("box", (-0.03, track_y - 0.014, 0.075), (w - 0.12, 0.008, 0.018), color="#CBD5E1", roughness=0.40, metalness=0.55),
        # Track ceiling mounting brackets
        Part3D("box", (-w * 0.42, track_y + 0.016, 0.052), (0.030, 0.012, 0.075), color="#E2E8F0", roughness=0.45, metalness=0.25),
        Part3D("box", (0.0, track_y + 0.016, 0.052), (0.030, 0.012, 0.075), color="#E2E8F0", roughness=0.45, metalness=0.25),
        Part3D("box", (w * 0.32, track_y + 0.016, 0.052), (0.030, 0.012, 0.075), color="#E2E8F0", roughness=0.45, metalness=0.25),
        # Vertical white rectangular curtain motor unit at right end
        Part3D("box", (motor_x, track_y - 0.130, 0.078), (0.076, 0.245, 0.072), color="#FAFAFA", roughness=0.32, metalness=0.06),
        # Motor bottom cable collar
        Part3D("cylinder", (motor_x, track_y - 0.264, 0.078), (0.016, 0.024, 0.018), color="#E5E7EB", roughness=0.40, metalness=0.10),
        # Short vertical power cord curving into 86mm wall socket
        Part3D("cylinder", (motor_x + 0.012, track_y - 0.325, 0.066), (0.005, 0.115, 0.005), rot=(0.24, 0.0, 0.18), color="#F1F5F9", roughness=0.60, metalness=0.02),
        # Small white 86mm power socket faceplate on wall beside motor
        Part3D("box", (motor_x + 0.032, track_y - 0.390, 0.008), (0.086, 0.086, 0.014), color="#FFFFFF", roughness=0.35, metalness=0.04),
    ]
    # Translucent pleated sheer curtain folds hanging from track
    fold_count = 9
    span_w = w - 0.20
    left_x = -w * 0.5 + 0.05
    step_x = span_w / fold_count
    drape_h = h - 0.08
    drape_y = track_y - 0.030 - drape_h * 0.5
    for i in range(fold_count):
        fx = left_x + (i + 0.5) * step_x
        fz = 0.082 + (0.018 if i % 2 == 0 else -0.014)
        parts.append(
            Part3D(
                "cylinder",
                (fx, drape_y, fz),
                (step_x * 0.48, drape_h, step_x * 0.48),
                color="#F8FAFC" if i % 2 == 0 else "#E2E8F0",
                roughness=0.92,
                metalness=0.0,
                opacity=0.62,
            )
        )
    return tuple(parts)


def _build_presence_sensor_parts(outer_d: float, dome_r: float) -> Tuple[Part3D, ...]:
    """Recessed ceiling PIR / Presence sensor with pearlescent Fresnel dome (image_8.png)."""
    outer_r = outer_d * 0.5
    return (
        # Wide white flush outer ceiling trim flange
        Part3D("cylinder", (0.0, -0.004, 0.0), (outer_r, 0.008, outer_r), color="#F8FAFC", roughness=0.32, metalness=0.04),
        # Outer bevel lip ring
        Part3D("ring", (0.0, -0.006, 0.0), (outer_r * 0.94, 0.003, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#E2E8F0", roughness=0.35, metalness=0.06),
        # Recessed matte dish collar
        Part3D("cylinder", (0.0, -0.011, 0.0), (outer_r * 0.58, 0.010, outer_r * 0.64), color="#E5E9F0", roughness=0.45, metalness=0.05),
        # Dark recessed shadow throat around lens
        Part3D("ring", (0.0, -0.012, 0.0), (outer_r * 0.52, 0.0025, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#94A3B8", roughness=0.55, metalness=0.10),
        # Central semi-translucent pearlescent Fresnel hemisphere dome (pointing downward -Y)
        Part3D("hemisphere", (0.0, -0.012, 0.0), (dome_r, dome_r * 0.85, dome_r), rot=(math.pi, 0.0, 0.0), color="#EEF2F7", roughness=0.22, metalness=0.04, opacity=0.88),
        # Inner Fresnel optical cap tint
        Part3D("sphere", (0.0, -0.015, 0.0), (dome_r * 0.52, dome_r * 0.36, dome_r * 0.52), color="#CBD5E1", roughness=0.35, metalness=0.08, opacity=0.65),
    )


def _build_valve_parts(actuator_color: str, lever_color: str, w: float, h: float, d: float) -> Tuple[Part3D, ...]:
    """2W160-15 / motorized shut-off valve on brass pipe body."""
    pipe_y = 0.032
    return (
        # Horizontal brass pipe body
        Part3D("cylinder", (0.0, pipe_y, 0.0), (0.020, w * 0.90, 0.020), rot=(0.0, 0.0, _HALF_PI), color="#C69C46", roughness=0.34, metalness=0.85),
        # Left & right hex brass inlet/outlet flanges
        Part3D("box", (-w * 0.41, pipe_y, 0.0), (0.018, 0.052, 0.052), color="#B58932", roughness=0.38, metalness=0.86),
        Part3D("box", (w * 0.41, pipe_y, 0.0), (0.018, 0.052, 0.052), color="#B58932", roughness=0.38, metalness=0.86),
        # Center valve bonnet / chamber
        Part3D("cylinder", (0.0, pipe_y + 0.018, 0.0), (0.026, 0.034, 0.030), color="#B98E3A", roughness=0.36, metalness=0.84),
        # Vertical stainless actuator stem
        Part3D("cylinder", (0.0, pipe_y + 0.048, 0.0), (0.010, 0.032, 0.010), color="#94A3B8", roughness=0.28, metalness=0.88),
        # Motorized solenoid / valve actuator head
        Part3D("box", (0.0, pipe_y + 0.088, 0.0), (0.070, 0.054, 0.064), color=actuator_color, roughness=0.38, metalness=0.22),
        # Top cap / status dome
        Part3D("cylinder", (0.0, pipe_y + 0.118, 0.0), (0.012, 0.010, 0.012), color="#1E293B", roughness=0.30, metalness=0.50),
        # Manual override lever
        Part3D("box", (0.044, pipe_y + 0.095, 0.022), (0.038, 0.010, 0.010), color=lever_color, roughness=0.40, metalness=0.25),
    )


# ---------------------------------------------------------------------------
# Complete 41-Component 3D Shape Catalog (1:1 parity with SYMBOL_CATALOG)
# ---------------------------------------------------------------------------

COMPONENT_3D_CATALOG: Dict[str, Component3DSpec] = {
    # --- Touch Screens (Akubela HyPanel family — image.png & image_2.png) ---
    "screen_4in": Component3DSpec(
        symbol_key="screen_4in",
        title="KNX 4-inch Touch Screen (HyPanel)",
        category_group="Touch Screens",
        reference_model="PS51-KNX-EU / Akubela HyPanel",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.086, 0.086, 0.012),
        parts=(
            Part3D("box", (0.0, 0.0, 0.0055), (0.086, 0.086, 0.011), color="#181A1F", roughness=0.32, metalness=0.65),
            Part3D("box", (0.0, 0.0, 0.0112), (0.078, 0.078, 0.0018), color="#0B0D12", roughness=0.08, metalness=0.18, emissive="#2A1812", emissive_intensity=0.25, texture="akubela_4in"),
            Part3D("box", (0.0, -0.041, 0.0114), (0.044, 0.0018, 0.0015), color="#333842", roughness=0.35, metalness=0.70),
        ),
    ),
    "screen_8in": Component3DSpec(
        symbol_key="screen_8in",
        title="KNX 8-inch Touch Screen (HyPanel Pro)",
        category_group="Touch Screens",
        reference_model="PG71-KNX-EU / Akubela HyPanel Pro",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.200, 0.130, 0.013),
        parts=_build_akubela_pro_parts(0.200, 0.130, 0.013),
    ),
    "screen_10in": Component3DSpec(
        symbol_key="screen_10in",
        title="KNX 10.36-inch Touch Screen (HyPanel)",
        category_group="Touch Screens",
        reference_model="PG10-KNX-EU / Akubela HyPanel Pro",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.250, 0.165, 0.014),
        parts=_build_akubela_pro_parts(0.250, 0.165, 0.014),
    ),
    "screen_12in": Component3DSpec(
        symbol_key="screen_12in",
        title="KNX 12-inch Touch Screen (HyPanel Ultra)",
        category_group="Touch Screens",
        reference_model="PG12-KNX-EU / PHX1-KNX-EU",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.295, 0.195, 0.014),
        parts=_build_akubela_pro_parts(0.295, 0.195, 0.014),
    ),

    # --- KNX Keypads & Interfaces (Panasonic MultiS — image_6.png) ---
    "switch_display_4g": Component3DSpec(
        symbol_key="switch_display_4g",
        title="KNX Multi-Functional Display Keypad 4G",
        category_group="KNX Keypads",
        reference_model="Panasonic MultiS WRKT62045FA",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.086, 0.118, 0.013),
        parts=(
            # Slight brushed charcoal rear housing
            Part3D("box", (0.0, 0.0, 0.0045), (0.086, 0.118, 0.009), color="#2D3036", roughness=0.40, metalness=0.62),
            # Curved/stepped brushed dark metallic faceplate with LCD & backlit icons
            Part3D("box", (0.0, 0.0, 0.0108), (0.083, 0.114, 0.0042), color="#3A3D45", roughness=0.30, metalness=0.68, texture="multis_lcd"),
            # Subtle bottom trim lip
            Part3D("box", (0.0, -0.056, 0.0112), (0.072, 0.003, 0.003), color="#525660", roughness=0.30, metalness=0.75),
        ),
    ),
    "pushbutton_4g": Component3DSpec(
        symbol_key="pushbutton_4g",
        title="KNX Modular Push Button 4G",
        category_group="KNX Keypads",
        reference_model="Panasonic MultiS WRKT64245NC",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.086, 0.086, 0.012),
        parts=(
            Part3D("box", (0.0, 0.0, 0.0045), (0.086, 0.086, 0.009), color="#2C2F35", roughness=0.42, metalness=0.62),
            Part3D("box", (0.0, 0.0, 0.0105), (0.082, 0.082, 0.0035), color="#434750", roughness=0.32, metalness=0.70, texture="multis_4g"),
            # Side tactile indicator bezel strips
            Part3D("box", (-0.041, 0.0, 0.008), (0.003, 0.080, 0.008), color="#5A5F69", roughness=0.28, metalness=0.78),
            Part3D("box", (0.041, 0.0, 0.008), (0.003, 0.080, 0.008), color="#5A5F69", roughness=0.28, metalness=0.78),
        ),
    ),
    "pushbutton_2g": Component3DSpec(
        symbol_key="pushbutton_2g",
        title="KNX Modular Push Button 2G",
        category_group="KNX Keypads",
        reference_model="Panasonic MultiS WRKT64225NC",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.086, 0.086, 0.012),
        parts=(
            Part3D("box", (0.0, 0.0, 0.0045), (0.086, 0.086, 0.009), color="#2C2F35", roughness=0.42, metalness=0.62),
            Part3D("box", (0.0, 0.0, 0.0105), (0.082, 0.082, 0.0035), color="#434750", roughness=0.32, metalness=0.70, texture="multis_2g"),
            Part3D("box", (0.0, 0.0, 0.0122), (0.0018, 0.068, 0.0012), color="#1E2025", roughness=0.5, metalness=0.2),
        ),
    ),
    "dry_contact": Component3DSpec(
        symbol_key="dry_contact",
        title="KNX Dry Contact Interface",
        category_group="KNX Keypads",
        reference_model="KNX-DC (Flush 86-Box)",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.052, 0.052, 0.024),
        parts=(
            Part3D("box", (0.0, 0.0, 0.011), (0.052, 0.052, 0.022), color="#E2E8F0", roughness=0.50, metalness=0.05),
            Part3D("box", (0.0, 0.014, 0.022), (0.044, 0.012, 0.006), color="#16A34A", roughness=0.48, metalness=0.05),
            Part3D("box", (0.0, -0.012, 0.0225), (0.036, 0.016, 0.004), color="#334155", roughness=0.42, metalness=0.20),
            Part3D("cylinder", (0.014, -0.012, 0.0245), (0.0028, 0.002, 0.0028), rot=(_HALF_PI, 0.0, 0.0), color="#EF4444", roughness=0.3, metalness=0.0, emissive="#EF4444", emissive_intensity=0.8),
        ),
    ),
    "heating_ctrl": Component3DSpec(
        symbol_key="heating_ctrl",
        title="KNX Heating / Thermostat Actuator",
        category_group="KNX Keypads",
        reference_model="KNX-HT Thermostat",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.086, 0.086, 0.022),
        parts=(
            Part3D("box", (0.0, 0.0, 0.008), (0.086, 0.086, 0.016), color="#F8FAFC", roughness=0.34, metalness=0.05),
            Part3D("ring", (0.0, 0.0, 0.0175), (0.026, 0.0026, 0.0), color="#FB923C", roughness=0.25, metalness=0.0, emissive="#F97316", emissive_intensity=0.9),
            Part3D("cylinder", (0.0, 0.0, 0.019), (0.024, 0.008, 0.024), rot=(_HALF_PI, 0.0, 0.0), color="#FFFFFF", roughness=0.28, metalness=0.10),
            Part3D("cylinder", (0.0, 0.0, 0.0232), (0.018, 0.0018, 0.018), rot=(_HALF_PI, 0.0, 0.0), color="#0F172A", roughness=0.12, metalness=0.20),
        ),
    ),

    # --- Motors & Shading (image_3.png, image_4.png, image_5.png) ---
    "shutter_motor": Component3DSpec(
        symbol_key="shutter_motor",
        title="KNX Exterior Roller Shutter Motor",
        category_group="Motors & Shading",
        reference_model="KNX-SH Anthracite Pelmet Shutter",
        mount="window_wall",
        default_height_m=1.75,
        dimensions_m=(1.20, 1.15, 0.18),
        parts=_build_shutter_parts(),
    ),
    "curtain_motor": Component3DSpec(
        symbol_key="curtain_motor",
        title="KNX Motorized Curtain Track & Motor",
        category_group="Motors & Shading",
        reference_model="knx-MWc1-bp.10 AC220V",
        mount="window_wall",
        default_height_m=1.75,
        dimensions_m=(1.40, 1.85, 0.16),
        parts=_build_curtain_parts(),
    ),
    "rollup_motor": Component3DSpec(
        symbol_key="rollup_motor",
        title="KNX Roll-Up Blind Motor",
        category_group="Motors & Shading",
        reference_model="KNX-RU Cassette Blind",
        mount="window_wall",
        default_height_m=1.80,
        dimensions_m=(1.10, 1.00, 0.10),
        parts=(
            # White aluminum cassette roller housing
            Part3D("box", (0.0, 0.455, 0.050), (1.10, 0.090, 0.096), color="#F1F5F9", roughness=0.36, metalness=0.25),
            # Roller tube cylinder visible beneath lip
            Part3D("cylinder", (0.0, 0.425, 0.046), (0.032, 1.06, 0.032), rot=(0.0, 0.0, _HALF_PI), color="#E2E8F0", roughness=0.45, metalness=0.30),
            # Flat sheer roller blind fabric panel
            Part3D("box", (0.0, -0.02, 0.048), (1.04, 0.88, 0.008), color="#F8FAFC", roughness=0.90, metalness=0.0, opacity=0.78),
            # Bottom anodized aluminum weight bar
            Part3D("box", (0.0, -0.475, 0.048), (1.05, 0.028, 0.018), color="#CBD5E1", roughness=0.34, metalness=0.65),
        ),
    ),

    # --- Sensors & Safety (image_7.png, image_8.png) ---
    "smoke_sensor": Component3DSpec(
        symbol_key="smoke_sensor",
        title="KNX / Bus Smoke Detector",
        category_group="Sensors & Safety",
        reference_model="SMK-01 Optical Smoke Detector",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.108, 0.046, 0.108),
        parts=(
            # Ceiling mounting base plate
            Part3D("cylinder", (0.0, -0.008, 0.0), (0.054, 0.016, 0.054), color="#FFFFFF", roughness=0.35, metalness=0.04),
            # Dark recessed optical vent ring
            Part3D("cylinder", (0.0, -0.022, 0.0), (0.044, 0.014, 0.044), color="#1E293B", roughness=0.55, metalness=0.10),
            # Lower stepped white perforated sensing cap
            Part3D("cylinder", (0.0, -0.034, 0.0), (0.049, 0.016, 0.044), color="#F8FAFC", roughness=0.36, metalness=0.04, texture="smoke_grille"),
            # Recessed circular inner plate
            Part3D("cylinder", (0.0, -0.043, 0.0), (0.028, 0.005, 0.028), color="#F1F5F9", roughness=0.32, metalness=0.04),
            # Red status / test LED pill
            Part3D("box", (0.036, -0.039, 0.018), (0.012, 0.006, 0.006), rot=(0.0, -0.45, 0.0), color="#EF4444", roughness=0.18, metalness=0.0, emissive="#EF4444", emissive_intensity=1.2),
        ),
    ),
    "presence_sensor": Component3DSpec(
        symbol_key="presence_sensor",
        title="Presence Sensor (Recessed Ceiling)",
        category_group="Sensors & Safety",
        reference_model="Panasonic WRKT32015NC A100-T",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.105, 0.032, 0.105),
        parts=_build_presence_sensor_parts(0.105, 0.020),
    ),
    "pir_sensor": Component3DSpec(
        symbol_key="pir_sensor",
        title="PIR / Motion Sensor (Ceiling)",
        category_group="Sensors & Safety",
        reference_model="KNX PIR Ceiling Sensor",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.095, 0.034, 0.095),
        parts=_build_presence_sensor_parts(0.095, 0.022),
    ),
    "ir_ac_tx": Component3DSpec(
        symbol_key="ir_ac_tx",
        title="Split Unit Air Conditioner (KNX AC / IR)",
        category_group="Sensors & Safety",
        reference_model="Split AC Indoor Unit + KNX IR",
        mount="wall",
        default_height_m=2.35,
        dimensions_m=(0.840, 0.290, 0.205),
        parts=(
            # Wall-mount rear chassis spine
            Part3D("box", (0.0, 0.015, 0.056), (0.820, 0.250, 0.112), color="#E5E9F0", roughness=0.35, metalness=0.06),
            # Curved pearl-white main front indoor body
            Part3D("box", (0.0, 0.025, 0.168), (0.820, 0.205, 0.062), color="#FFFFFF", roughness=0.22, metalness=0.05, texture="split_ac_front"),
            # Soft rounded upper top edge fairing
            Part3D("cylinder", (0.0, 0.125, 0.130), (0.028, 0.820, 0.028), rot=(0.0, 0.0, _HALF_PI), color="#F8FAFC", roughness=0.26, metalness=0.04),
            # Rounded left & right side end-caps
            Part3D("box", (-0.415, 0.010, 0.105), (0.018, 0.265, 0.185), color="#E2E8F0", roughness=0.32, metalness=0.08),
            Part3D("box", (0.415, 0.010, 0.105), (0.018, 0.265, 0.185), color="#E2E8F0", roughness=0.32, metalness=0.08),
            # Horizontal brushed chrome trim bar above outlet
            Part3D("box", (0.0, -0.080, 0.196), (0.816, 0.010, 0.010), color="#CBD5E1", roughness=0.24, metalness=0.72),
            # Dark recessed lower air-outlet plenum
            Part3D("box", (0.0, -0.108, 0.145), (0.760, 0.050, 0.088), color="#1E293B", roughness=0.65, metalness=0.10),
            # Angled motorized white lower airflow deflector vane
            Part3D("box", (0.0, -0.132, 0.172), (0.770, 0.010, 0.068), rot=(0.45, 0.0, 0.0), color="#F8FAFC", roughness=0.28, metalness=0.04),
        ),
    ),
    "flood_detector": Component3DSpec(
        symbol_key="flood_detector",
        title="Bus Water / Flood Detector",
        category_group="Sensors & Safety",
        reference_model="LD-81 Flood Sensor",
        mount="floor",
        default_height_m=0.35,  # Preserved for v2.1.0 scene height contract
        dimensions_m=(0.068, 0.024, 0.068),
        parts=(
            Part3D("cylinder", (0.0, 0.011, 0.0), (0.032, 0.018, 0.034), color="#FFFFFF", roughness=0.28, metalness=0.05),
            # Gold/chrome water detection probe pins beneath base
            Part3D("cylinder", (-0.016, 0.002, 0.012), (0.003, 0.004, 0.003), color="#D4AF37", roughness=0.22, metalness=0.92),
            Part3D("cylinder", (0.016, 0.002, 0.012), (0.003, 0.004, 0.003), color="#D4AF37", roughness=0.22, metalness=0.92),
            Part3D("cylinder", (0.0, 0.002, -0.018), (0.003, 0.004, 0.003), color="#D4AF37", roughness=0.22, metalness=0.92),
            # Cyan water-alert ring LED on top
            Part3D("ring", (0.0, 0.0205, 0.0), (0.016, 0.002, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#38BDF8", roughness=0.2, metalness=0.0, emissive="#0EA5E9", emissive_intensity=0.9),
        ),
    ),
    "water_valve": Component3DSpec(
        symbol_key="water_valve",
        title="Motorized Water Solenoid Valve (AC 220V)",
        category_group="Sensors & Safety",
        reference_model="2W160-15 Brass Solenoid Valve",
        mount="floor",
        default_height_m=0.35,
        dimensions_m=(0.140, 0.145, 0.085),
        parts=_build_valve_parts("#0369A1", "#38BDF8", 0.140, 0.145, 0.085),
    ),
    "gas_valve": Component3DSpec(
        symbol_key="gas_valve",
        title="Automated Gas Shut-Off Valve",
        category_group="Sensors & Safety",
        reference_model="GV-12V Motorized Valve",
        mount="floor",
        default_height_m=0.35,
        dimensions_m=(0.135, 0.140, 0.080),
        parts=_build_valve_parts("#B91C1C", "#FACC15", 0.135, 0.140, 0.080),
    ),
    "gas_sensor": Component3DSpec(
        symbol_key="gas_sensor",
        title="Gas Sensor 12V with Relay",
        category_group="Sensors & Safety",
        reference_model="GS-12V Gas Detector",
        mount="wall",
        default_height_m=0.35,
        dimensions_m=(0.095, 0.115, 0.040),
        parts=(
            Part3D("box", (0.0, 0.0, 0.019), (0.095, 0.115, 0.038), color="#F8FAFC", roughness=0.38, metalness=0.05),
            # Intake louver slots
            Part3D("box", (0.0, -0.022, 0.0385), (0.068, 0.005, 0.003), color="#475569", roughness=0.6, metalness=0.1),
            Part3D("box", (0.0, -0.032, 0.0385), (0.068, 0.005, 0.003), color="#475569", roughness=0.6, metalness=0.1),
            Part3D("box", (0.0, -0.042, 0.0385), (0.068, 0.005, 0.003), color="#475569", roughness=0.6, metalness=0.1),
            # Power green & alarm red indicator LEDs
            Part3D("cylinder", (-0.016, 0.028, 0.039), (0.004, 0.002, 0.004), rot=(_HALF_PI, 0.0, 0.0), color="#22C55E", roughness=0.2, metalness=0.0, emissive="#22C55E", emissive_intensity=0.9),
            Part3D("cylinder", (0.016, 0.028, 0.039), (0.004, 0.002, 0.004), rot=(_HALF_PI, 0.0, 0.0), color="#EF4444", roughness=0.2, metalness=0.0, emissive="#EF4444", emissive_intensity=0.9),
        ),
    ),
    "door_sensor": Component3DSpec(
        symbol_key="door_sensor",
        title="Magnetic Door / Window Sensor",
        category_group="Sensors & Safety",
        reference_model="DS-MAG Reed Contact",
        mount="wall",
        default_height_m=2.00,
        dimensions_m=(0.032, 0.065, 0.014),
        parts=(
            # Main reed sensor body
            Part3D("box", (-0.009, 0.0, 0.007), (0.016, 0.065, 0.014), color="#FFFFFF", roughness=0.35, metalness=0.04),
            # Separate narrow magnet bar
            Part3D("box", (0.011, 0.0, 0.006), (0.010, 0.062, 0.012), color="#F1F5F9", roughness=0.35, metalness=0.04),
            Part3D("cylinder", (-0.009, 0.020, 0.0145), (0.0022, 0.0015, 0.0022), rot=(_HALF_PI, 0.0, 0.0), color="#38BDF8", roughness=0.2, metalness=0.0, emissive="#38BDF8", emissive_intensity=0.8),
        ),
    ),
    "siren": Component3DSpec(
        symbol_key="siren",
        title="Security Alarm Siren & Strobe",
        category_group="Sensors & Safety",
        reference_model="SRN-12V Strobe Siren",
        mount="wall",
        default_height_m=2.45,
        dimensions_m=(0.115, 0.115, 0.045),
        parts=(
            Part3D("box", (0.0, 0.0, 0.014), (0.115, 0.115, 0.028), color="#F8FAFC", roughness=0.38, metalness=0.05),
            # Translucent crimson strobe beacon lens
            Part3D("box", (0.0, 0.020, 0.034), (0.072, 0.038, 0.020), color="#EF4444", roughness=0.16, metalness=0.05, emissive="#DC2626", emissive_intensity=1.0, opacity=0.85),
            # Acoustic louver grille bars
            Part3D("box", (0.0, -0.020, 0.0295), (0.078, 0.006, 0.004), color="#334155", roughness=0.6, metalness=0.1),
            Part3D("box", (0.0, -0.034, 0.0295), (0.078, 0.006, 0.004), color="#334155", roughness=0.6, metalness=0.1),
        ),
    ),

    # --- CCTV & Security (Hikvision DS-2CD1163G2 / DS-2CD1063G2) ---
    "cctv_indoor": Component3DSpec(
        symbol_key="cctv_indoor",
        title="Indoor Dome IP Camera (PoE)",
        category_group="CCTV & Security",
        reference_model="Hikvision DS-2CD1163G2-LIU",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.122, 0.098, 0.122),
        parts=(
            # White cast-aluminum mounting flange ring (Ø121.4 mm)
            Part3D("cylinder", (0.0, -0.014, 0.0), (0.060, 0.028, 0.061), color="#F8FAFC", roughness=0.30, metalness=0.18),
            # Lower white collar rim
            Part3D("cylinder", (0.0, -0.032, 0.0), (0.052, 0.012, 0.056), color="#E2E8F0", roughness=0.34, metalness=0.20),
            # Dark optical smoked dome housing
            Part3D("hemisphere", (0.0, -0.036, 0.0), (0.044, 0.046, 0.044), rot=(math.pi, 0.0, 0.0), color="#111827", roughness=0.12, metalness=0.30, opacity=0.90),
            # Internal eyeball camera barrel + IR ring
            Part3D("cylinder", (0.0, -0.058, 0.014), (0.016, 0.018, 0.016), rot=(0.48, 0.0, 0.0), color="#0F172A", roughness=0.18, metalness=0.45),
            Part3D("ring", (0.0, -0.065, 0.018), (0.011, 0.0022, 0.0), rot=(0.48 + _HALF_PI, 0.0, 0.0), color="#38BDF8", roughness=0.2, metalness=0.0, emissive="#38BDF8", emissive_intensity=0.7),
        ),
    ),
    "cctv_outdoor": Component3DSpec(
        symbol_key="cctv_outdoor",
        title="Outdoor Bullet IP Camera (PoE)",
        category_group="CCTV & Security",
        reference_model="Hikvision DS-2CD1063G2-LIU",
        mount="wall",
        default_height_m=2.65,
        dimensions_m=(0.072, 0.072, 0.175),
        parts=(
            # Wall bracket circular base plate
            Part3D("cylinder", (0.0, 0.0, 0.008), (0.036, 0.016, 0.036), rot=(_HALF_PI, 0.0, 0.0), color="#F1F5F9", roughness=0.38, metalness=0.28),
            # Articulated gooseneck bracket arm
            Part3D("cylinder", (0.0, -0.006, 0.042), (0.014, 0.060, 0.014), rot=(_HALF_PI - 0.18, 0.0, 0.0), color="#E2E8F0", roughness=0.36, metalness=0.35),
            # Bullet body housing (white metal IP67 enclosure)
            Part3D("box", (0.0, 0.006, 0.118), (0.066, 0.062, 0.104), rot=(0.14, 0.0, 0.0), color="#F8FAFC", roughness=0.30, metalness=0.22),
            # Top integrated sun-visor hood
            Part3D("box", (0.0, 0.040, 0.128), (0.072, 0.010, 0.118), rot=(0.14, 0.0, 0.0), color="#FFFFFF", roughness=0.28, metalness=0.18),
            # Matte-black front camera bezel & optics face
            Part3D("box", (0.0, -0.002, 0.170), (0.056, 0.052, 0.008), rot=(0.14, 0.0, 0.0), color="#0F172A", roughness=0.16, metalness=0.30),
            # Lens ring + Smart Hybrid LEDs
            Part3D("cylinder", (0.0, 0.004, 0.175), (0.014, 0.006, 0.014), rot=(_HALF_PI + 0.14, 0.0, 0.0), color="#1E293B", roughness=0.06, metalness=0.60),
            Part3D("cylinder", (0.0, -0.016, 0.173), (0.006, 0.004, 0.006), rot=(_HALF_PI + 0.14, 0.0, 0.0), color="#F8FAFC", roughness=0.18, metalness=0.0, emissive="#93C5FD", emissive_intensity=0.8),
        ),
    ),

    # --- Audio & AV (Q Acoustics Qi65CB, Central & Standalone Amp) ---
    "speaker": Component3DSpec(
        symbol_key="speaker",
        title="Central Ceiling Speaker (6.5\")",
        category_group="Audio & AV",
        reference_model="Q Acoustics Qi65CB",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.232, 0.044, 0.232),
        parts=(
            # Rear acoustic mounting basket & dog-ear clip brackets (visible in gallery)
            Part3D("cylinder", (0.0, 0.016, 0.0), (0.088, 0.032, 0.082), color="#94A3B8", roughness=0.50, metalness=0.45),
            Part3D("box", (-0.088, 0.010, 0.0), (0.016, 0.022, 0.018), color="#64748B", roughness=0.45, metalness=0.60),
            Part3D("box", (0.088, 0.010, 0.0), (0.016, 0.022, 0.018), color="#64748B", roughness=0.45, metalness=0.60),
            # Wide matte-white beveled circular outer trim flange (Ø232 mm)
            Part3D("cylinder", (0.0, -0.005, 0.0), (0.116, 0.010, 0.114), color="#FFFFFF", roughness=0.34, metalness=0.04),
            # Recessed micro-perforated circular acoustic grille
            Part3D("cylinder", (0.0, -0.0105, 0.0), (0.091, 0.003, 0.091), color="#F8FAFC", roughness=0.45, metalness=0.14, texture="speaker_grille"),
            # Fine brushed perimeter groove ring
            Part3D("ring", (0.0, -0.0102, 0.0), (0.092, 0.0020, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#CBD5E1", roughness=0.38, metalness=0.30),
            # Small brushed silver center tweeter logo emblem
            Part3D("cylinder", (0.0, -0.0124, 0.0), (0.0085, 0.002, 0.0085), color="#CBD5E1", roughness=0.22, metalness=0.88),
        ),
    ),
    "speaker_standalone": Component3DSpec(
        symbol_key="speaker_standalone",
        title="Standalone Zone Ceiling Speaker (6\")",
        category_group="Audio & AV",
        reference_model="SPK-6W Standalone",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.190, 0.040, 0.190),
        parts=(
            Part3D("cylinder", (0.0, 0.014, 0.0), (0.072, 0.028, 0.068), color="#94A3B8", roughness=0.50, metalness=0.45),
            Part3D("cylinder", (0.0, -0.005, 0.0), (0.095, 0.010, 0.093), color="#FFFFFF", roughness=0.34, metalness=0.04),
            Part3D("cylinder", (0.0, -0.0105, 0.0), (0.075, 0.003, 0.075), color="#F8FAFC", roughness=0.45, metalness=0.12, texture="speaker_grille"),
            # Subtle violet acoustic accent ring distinguishing standalone zones
            Part3D("ring", (0.0, -0.0102, 0.0), (0.076, 0.0022, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#C084FC", roughness=0.38, metalness=0.25),
            Part3D("cylinder", (0.0, -0.0124, 0.0), (0.0072, 0.002, 0.0072), color="#CBD5E1", roughness=0.22, metalness=0.88),
        ),
    ),
    "outdoor_speaker": Component3DSpec(
        symbol_key="outdoor_speaker",
        title="Outdoor Weatherproof Speaker",
        category_group="Audio & AV",
        reference_model="AV-OSPK Wall Cabinet",
        mount="wall",
        default_height_m=2.40,
        dimensions_m=(0.165, 0.250, 0.155),
        parts=(
            # Wall U-bracket mounting plate
            Part3D("box", (0.0, 0.0, 0.008), (0.085, 0.180, 0.016), color="#1E293B", roughness=0.48, metalness=0.65),
            Part3D("box", (0.0, 0.102, 0.056), (0.140, 0.012, 0.090), color="#1E293B", roughness=0.48, metalness=0.65),
            Part3D("box", (0.0, -0.102, 0.056), (0.140, 0.012, 0.090), color="#1E293B", roughness=0.48, metalness=0.65),
            # Weatherproof dark charcoal acoustic enclosure
            Part3D("box", (0.0, 0.0, 0.086), (0.165, 0.228, 0.125), rot=(0.18, 0.0, 0.0), color="#272C35", roughness=0.58, metalness=0.18),
            # Perforated front metal grille
            Part3D("box", (0.0, -0.002, 0.148), (0.148, 0.208, 0.010), rot=(0.18, 0.0, 0.0), color="#111827", roughness=0.55, metalness=0.55, texture="speaker_grille"),
        ),
    ),
    "amplifier": Component3DSpec(
        symbol_key="amplifier",
        title="Central Multi-Room Smart Amplifier",
        category_group="Audio & AV",
        reference_model="AMP-E1 Multi-Zone",
        mount="panel",
        default_height_m=1.35,
        dimensions_m=(0.430, 0.090, 0.280),
        parts=(
            Part3D("box", (0.0, 0.0, 0.140), (0.430, 0.090, 0.280), color="#1F2329", roughness=0.40, metalness=0.60),
            # Brushed aluminum front bezel
            Part3D("box", (0.0, 0.0, 0.278), (0.426, 0.084, 0.008), color="#2C323B", roughness=0.32, metalness=0.72),
            # Central OLED status strip
            Part3D("box", (-0.04, 0.006, 0.283), (0.180, 0.024, 0.002), color="#0F172A", roughness=0.10, metalness=0.20, emissive="#38BDF8", emissive_intensity=0.45),
            # Tactile master volume rotary dial
            Part3D("cylinder", (0.145, 0.0, 0.290), (0.024, 0.018, 0.024), rot=(_HALF_PI, 0.0, 0.0), color="#475569", roughness=0.26, metalness=0.85),
            # Power/zone LED bar
            Part3D("box", (-0.175, -0.022, 0.283), (0.036, 0.004, 0.002), color="#EB622E", roughness=0.2, metalness=0.0, emissive="#EB622E", emissive_intensity=1.0),
        ),
    ),
    "amp_standalone": Component3DSpec(
        symbol_key="amp_standalone",
        title="Standalone Wall-Mount Amplifier (86-Box)",
        category_group="Audio & AV",
        reference_model="AMP-86 In-Wall Stereo Amp",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.086, 0.086, 0.014),
        parts=(
            Part3D("box", (0.0, 0.0, 0.006), (0.086, 0.086, 0.012), color="#181A1F", roughness=0.30, metalness=0.55),
            Part3D("box", (0.0, 0.0, 0.013), (0.080, 0.080, 0.0025), color="#0F172A", roughness=0.10, metalness=0.22, emissive="#4C1D95", emissive_intensity=0.25, texture="amp_86_front"),
        ),
    ),
    "home_cinema": Component3DSpec(
        symbol_key="home_cinema",
        title="Home Cinema 5.1 Surround Setup",
        category_group="Audio & AV",
        reference_model="Denon AVR + B&W 5.1 Cinema Wall",
        mount="panel",
        default_height_m=0.0,
        dimensions_m=(2.850, 1.850, 0.450),
        parts=(
            # Wall-mounted 65" widescreen cinema TV frame & alpine sunset screen
            Part3D("box", (0.0, 1.320, 0.025), (1.500, 0.860, 0.032), color="#111318", roughness=0.25, metalness=0.55),
            Part3D("box", (0.0, 1.320, 0.044), (1.455, 0.818, 0.008), color="#1F2937", roughness=0.10, metalness=0.15, emissive="#334155", emissive_intensity=0.25, texture="cinema_screen"),
            # Low warm walnut floating media console
            Part3D("box", (0.0, 0.210, 0.200), (1.480, 0.320, 0.400), color="#6B442A", roughness=0.55, metalness=0.06),
            # Warm LED under-cabinet ambient glow strip
            Part3D("box", (0.0, 0.042, 0.240), (1.360, 0.014, 0.020), color="#FFD194", roughness=0.2, metalness=0.0, emissive="#FFAA4C", emissive_intensity=1.25),
            # Black Denon AVR receiver on left of console
            Part3D("box", (-0.360, 0.450, 0.200), (0.430, 0.160, 0.340), color="#16191E", roughness=0.40, metalness=0.58),
            Part3D("box", (-0.360, 0.470, 0.372), (0.240, 0.044, 0.005), color="#090C10", roughness=0.08, metalness=0.20, emissive="#38BDF8", emissive_intensity=0.42),
            Part3D("cylinder", (-0.525, 0.465, 0.378), (0.024, 0.020, 0.024), rot=(_HALF_PI, 0.0, 0.0), color="#334155", roughness=0.28, metalness=0.82),
            Part3D("cylinder", (-0.195, 0.465, 0.378), (0.024, 0.020, 0.024), rot=(_HALF_PI, 0.0, 0.0), color="#334155", roughness=0.28, metalness=0.82),
            # White horizontal center channel speaker (B&W HTM6 S3) on right of console
            Part3D("box", (0.340, 0.455, 0.220), (0.460, 0.170, 0.240), color="#F8FAFC", roughness=0.35, metalness=0.06),
            Part3D("box", (0.340, 0.455, 0.342), (0.440, 0.152, 0.008), color="#E2E8F0", roughness=0.40, metalness=0.10, texture="bw_center"),
            # White cube subwoofer (B&W ASW610) on floor to right of console
            Part3D("box", (0.940, 0.170, 0.220), (0.340, 0.340, 0.340), color="#F8FAFC", roughness=0.36, metalness=0.06),
            Part3D("cylinder", (0.940, 0.170, 0.392), (0.125, 0.014, 0.125), rot=(_HALF_PI, 0.0, 0.0), color="#181C22", roughness=0.55, metalness=0.18),
            Part3D("cylinder", (0.940, 0.170, 0.400), (0.042, 0.008, 0.042), rot=(_HALF_PI, 0.0, 0.0), color="#334155", roughness=0.35, metalness=0.30),
            # Front Left Tower Speaker (B&W 603 S3)
            Part3D("box", (-1.120, 0.015, 0.230), (0.280, 0.030, 0.360), color="#E2E8F0", roughness=0.40, metalness=0.25),
            Part3D("box", (-1.120, 0.550, 0.230), (0.220, 1.040, 0.300), color="#F8FAFC", roughness=0.32, metalness=0.05),
            Part3D("cylinder", (-1.120, 0.900, 0.382), (0.058, 0.012, 0.058), rot=(_HALF_PI, 0.0, 0.0), color="#CBD5E1", roughness=0.28, metalness=0.55),
            Part3D("cylinder", (-1.120, 0.700, 0.382), (0.072, 0.012, 0.072), rot=(_HALF_PI, 0.0, 0.0), color="#1E293B", roughness=0.55, metalness=0.18),
            Part3D("cylinder", (-1.120, 0.480, 0.382), (0.072, 0.012, 0.072), rot=(_HALF_PI, 0.0, 0.0), color="#1E293B", roughness=0.55, metalness=0.18),
            # Front Right Tower Speaker (B&W 603 S3)
            Part3D("box", (1.290, 0.015, 0.230), (0.280, 0.030, 0.360), color="#E2E8F0", roughness=0.40, metalness=0.25),
            Part3D("box", (1.290, 0.550, 0.230), (0.220, 1.040, 0.300), color="#F8FAFC", roughness=0.32, metalness=0.05),
            Part3D("cylinder", (1.290, 0.900, 0.382), (0.058, 0.012, 0.058), rot=(_HALF_PI, 0.0, 0.0), color="#CBD5E1", roughness=0.28, metalness=0.55),
            Part3D("cylinder", (1.290, 0.700, 0.382), (0.072, 0.012, 0.072), rot=(_HALF_PI, 0.0, 0.0), color="#1E293B", roughness=0.55, metalness=0.18),
            Part3D("cylinder", (1.290, 0.480, 0.382), (0.072, 0.012, 0.072), rot=(_HALF_PI, 0.0, 0.0), color="#1E293B", roughness=0.55, metalness=0.18),
        ),
    ),
    "alexa_voice": Component3DSpec(
        symbol_key="alexa_voice",
        title="Amazon Echo Dot (Alexa Voice Control)",
        category_group="Audio & AV",
        reference_model="Amazon Echo Dot (5th Gen)",
        mount="floor",
        default_height_m=1.00,
        dimensions_m=(0.100, 0.089, 0.100),
        parts=(
            # Glossy dark lower tapered base collar
            Part3D("cylinder", (0.0, 0.008, 0.0), (0.036, 0.016, 0.032), color="#121418", roughness=0.28, metalness=0.28),
            # Signature vibrant glowing cyan/blue Alexa LED base ring
            Part3D("ring", (0.0, 0.012, 0.0), (0.037, 0.0036, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#00B8FF", roughness=0.12, metalness=0.0, emissive="#00A8FF", emissive_intensity=1.6),
            # Matte dark charcoal woven fabric sphere
            Part3D("sphere", (0.0, 0.048, 0.0), (0.050, 0.044, 0.050), color="#1F2329", roughness=0.92, metalness=0.02, texture="echo_mesh"),
            # Subtle crown touch button dots
            Part3D("cylinder", (0.0, 0.091, 0.0), (0.012, 0.002, 0.012), color="#2D333C", roughness=0.55, metalness=0.10),
        ),
    ),

    # --- Panels & Network ---
    "ha_panel": Component3DSpec(
        symbol_key="ha_panel",
        title="HA (Home Automation KNX Panel)",
        category_group="Panels & Network",
        reference_model="KNX-DB Steel Enclosure",
        mount="panel",
        default_height_m=1.50,
        dimensions_m=(0.480, 0.650, 0.160),
        parts=(
            # Powder-coated light grey steel enclosure
            Part3D("box", (0.0, 0.0, 0.075), (0.480, 0.650, 0.150), color="#CBD5E1", roughness=0.45, metalness=0.42),
            # Front hinged door plate with subtle panel graphics
            Part3D("box", (0.0, 0.0, 0.153), (0.456, 0.626, 0.008), color="#E2E8F0", roughness=0.38, metalness=0.35, texture="ha_panel_front"),
            # Arc Atomica Orange vertical accent stripe
            Part3D("box", (-0.195, 0.0, 0.1585), (0.014, 0.560, 0.003), color="#EB622E", roughness=0.32, metalness=0.18),
            # Recessed door latch handle
            Part3D("box", (0.190, 0.0, 0.160), (0.022, 0.095, 0.010), color="#334155", roughness=0.32, metalness=0.75),
        ),
    ),
    "network_rack": Component3DSpec(
        symbol_key="network_rack",
        title="Network / CCTV Rack (NVR + PoE Switch)",
        category_group="Panels & Network",
        reference_model="NET-RACK 19\" Wall Cabinet",
        mount="panel",
        default_height_m=1.50,
        dimensions_m=(0.550, 0.620, 0.420),
        parts=(
            # Matte-black 19" wall-mount steel cabinet
            Part3D("box", (0.0, 0.0, 0.205), (0.550, 0.620, 0.410), color="#1A1E24", roughness=0.48, metalness=0.58),
            # Front smoked tempered glass door frame showing stacked NVR & PoE switch texture
            Part3D("box", (0.0, 0.0, 0.414), (0.520, 0.586, 0.012), color="#0F172A", roughness=0.16, metalness=0.35, texture="rack_front"),
            # Side vertical frame rails
            Part3D("box", (-0.264, 0.0, 0.416), (0.022, 0.610, 0.016), color="#2D333C", roughness=0.38, metalness=0.68),
            Part3D("box", (0.264, 0.0, 0.416), (0.022, 0.610, 0.016), color="#2D333C", roughness=0.38, metalness=0.68),
            # Door lock handle
            Part3D("box", (0.228, -0.020, 0.424), (0.018, 0.072, 0.010), color="#94A3B8", roughness=0.28, metalness=0.82),
        ),
    ),
    "nvr": Component3DSpec(
        symbol_key="nvr",
        title="Network Video Recorder (NVR)",
        category_group="Panels & Network",
        reference_model="Hikvision DS-7616NI-K1",
        mount="panel",
        default_height_m=1.50,
        dimensions_m=(0.315, 0.048, 0.240),
        parts=(
            Part3D("box", (0.0, 0.0, 0.120), (0.315, 0.048, 0.240), color="#181C22", roughness=0.42, metalness=0.62),
            Part3D("box", (0.0, 0.0, 0.241), (0.305, 0.042, 0.005), color="#0F172A", roughness=0.22, metalness=0.45, texture="rack_front"),
        ),
    ),
    "poe_switch": Component3DSpec(
        symbol_key="poe_switch",
        title="PoE Network Switch",
        category_group="Panels & Network",
        reference_model="POE-SW 1U Switch",
        mount="panel",
        default_height_m=1.50,
        dimensions_m=(0.280, 0.044, 0.180),
        parts=(
            Part3D("box", (0.0, 0.0, 0.090), (0.280, 0.044, 0.180), color="#1F2937", roughness=0.40, metalness=0.68),
            Part3D("box", (0.0, 0.0, 0.181), (0.270, 0.038, 0.005), color="#0F172A", roughness=0.26, metalness=0.50, texture="rack_front"),
        ),
    ),
    "access_point": Component3DSpec(
        symbol_key="access_point",
        title="Wi-Fi Access Point (Ceiling)",
        category_group="Panels & Network",
        reference_model="WIFI-AP Enterprise Saucer",
        mount="ceiling",
        default_height_m=2.88,
        dimensions_m=(0.185, 0.036, 0.185),
        parts=(
            # Smooth white flying-saucer body
            Part3D("cylinder", (0.0, -0.012, 0.0), (0.092, 0.022, 0.072), color="#FAFAFA", roughness=0.28, metalness=0.05),
            Part3D("cylinder", (0.0, -0.028, 0.0), (0.072, 0.012, 0.048), color="#FFFFFF", roughness=0.25, metalness=0.05),
            # Signature glowing cyan status ring LED
            Part3D("ring", (0.0, -0.0335, 0.0), (0.022, 0.003, 0.0), rot=(_HALF_PI, 0.0, 0.0), color="#38BDF8", roughness=0.15, metalness=0.0, emissive="#0EA5E9", emissive_intensity=1.2),
        ),
    ),

    # --- Entry & Power ---
    "intercom": Component3DSpec(
        symbol_key="intercom",
        title="SIP Video Door Phone (Intercom)",
        category_group="Entry & Power",
        reference_model="Akuvox E12S-2 (146x70x23mm)",
        mount="wall",
        default_height_m=1.40,
        dimensions_m=(0.070, 0.146, 0.023),
        parts=(
            # Slim vertical weatherproof housing
            Part3D("box", (0.0, 0.0, 0.011), (0.070, 0.146, 0.022), color="#272A30", roughness=0.38, metalness=0.55),
            # Front brushed-silver lower / glossy black upper composite plate
            Part3D("box", (0.0, 0.0, 0.0225), (0.066, 0.142, 0.0025), color="#111827", roughness=0.14, metalness=0.32, texture="intercom_front"),
            # Recessed wide-angle camera lens at upper center
            Part3D("cylinder", (0.0, 0.044, 0.0242), (0.009, 0.003, 0.009), rot=(_HALF_PI, 0.0, 0.0), color="#020617", roughness=0.05, metalness=0.65),
            # Backlit circular call button ring
            Part3D("ring", (0.0, -0.022, 0.0244), (0.014, 0.0024, 0.0), color="#38BDF8", roughness=0.2, metalness=0.0, emissive="#38BDF8", emissive_intensity=0.9),
        ),
    ),
    "door_lock": Component3DSpec(
        symbol_key="door_lock",
        title="Wooden Entry Door + Smart Mortise Lock",
        category_group="Entry & Power",
        reference_model="Walnut Panel Door + SL50 Lock",
        mount="wall",
        default_height_m=1.09,
        dimensions_m=(1.040, 2.180, 0.180),
        parts=(
            # Outer walnut door jamb/casing (centered at z=0 to wrap cleanly inside wall opening)
            Part3D("box", (-0.490, 0.0, 0.0), (0.060, 2.180, 0.180), color="#6E4E34", roughness=0.58, metalness=0.04),
            Part3D("box", (0.490, 0.0, 0.0), (0.060, 2.180, 0.180), color="#6E4E34", roughness=0.58, metalness=0.04),
            Part3D("box", (0.0, 1.060, 0.0), (1.040, 0.060, 0.180), color="#6E4E34", roughness=0.58, metalness=0.04),
            # Trim architrave frames front & back
            Part3D("box", (-0.502, 0.0, 0.092), (0.084, 2.190, 0.016), color="#7A573B", roughness=0.55, metalness=0.04),
            Part3D("box", (0.502, 0.0, 0.092), (0.084, 2.190, 0.016), color="#7A573B", roughness=0.55, metalness=0.04),
            Part3D("box", (0.0, 1.068, 0.092), (1.088, 0.072, 0.016), color="#7A573B", roughness=0.55, metalness=0.04),
            Part3D("box", (-0.502, 0.0, -0.092), (0.084, 2.190, 0.016), color="#7A573B", roughness=0.55, metalness=0.04),
            Part3D("box", (0.502, 0.0, -0.092), (0.084, 2.190, 0.016), color="#7A573B", roughness=0.55, metalness=0.04),
            Part3D("box", (0.0, 1.068, -0.092), (1.088, 0.072, 0.016), color="#7A573B", roughness=0.55, metalness=0.04),
            # Modern grooved natural walnut door leaf (matching reference photo)
            Part3D("box", (0.0, -0.025, 0.0), (0.920, 2.120, 0.048), color="#9C7653", roughness=0.54, metalness=0.04, texture="wood_door"),
            # Front SL50 Smart Mortise Lock escutcheon + keypad + lever handle
            Part3D("box", (0.355, -0.040, 0.036), (0.068, 0.340, 0.024), color="#181A1F", roughness=0.30, metalness=0.65),
            Part3D("box", (0.355, 0.015, 0.049), (0.056, 0.180, 0.003), color="#090C10", roughness=0.08, metalness=0.20, texture="lock_keypad"),
            Part3D("cylinder", (0.355, -0.072, 0.062), (0.012, 0.032, 0.012), rot=(_HALF_PI, 0.0, 0.0), color="#2D323A", roughness=0.28, metalness=0.80),
            Part3D("box", (0.300, -0.072, 0.078), (0.128, 0.020, 0.016), color="#1E2228", roughness=0.26, metalness=0.82),
            # Rear SL50 Smart Mortise Lock escutcheon + lever handle
            Part3D("box", (0.355, -0.040, -0.036), (0.068, 0.320, 0.024), color="#181A1F", roughness=0.30, metalness=0.65),
            Part3D("cylinder", (0.355, -0.072, -0.062), (0.012, 0.032, 0.012), rot=(_HALF_PI, 0.0, 0.0), color="#2D323A", roughness=0.28, metalness=0.80),
            Part3D("box", (0.300, -0.072, -0.078), (0.128, 0.020, 0.016), color="#1E2228", roughness=0.26, metalness=0.82),
        ),
    ),
    "socket_220v": Component3DSpec(
        symbol_key="socket_220v",
        title="Socket 220 V (EU / Schuko)",
        category_group="Entry & Power",
        reference_model="220V 86x86mm Flush Socket",
        mount="wall",
        default_height_m=0.35,
        dimensions_m=(0.086, 0.086, 0.012),
        parts=(
            Part3D("box", (0.0, 0.0, 0.0055), (0.086, 0.086, 0.011), color="#FFFFFF", roughness=0.30, metalness=0.04),
            # Recessed circular Schuko well
            Part3D("cylinder", (0.0, 0.0, 0.0102), (0.022, 0.003, 0.022), rot=(_HALF_PI, 0.0, 0.0), color="#E2E8F0", roughness=0.45, metalness=0.05),
            # Twin pin holes
            Part3D("cylinder", (-0.0095, 0.0, 0.0118), (0.0032, 0.002, 0.0032), rot=(_HALF_PI, 0.0, 0.0), color="#0F172A", roughness=0.8, metalness=0.0),
            Part3D("cylinder", (0.0095, 0.0, 0.0118), (0.0032, 0.002, 0.0032), rot=(_HALF_PI, 0.0, 0.0), color="#0F172A", roughness=0.8, metalness=0.0),
        ),
    ),
    "piano_stairs": Component3DSpec(
        symbol_key="piano_stairs",
        title="Piano Stairs Lighting Controller",
        category_group="Entry & Power",
        reference_model="KNX-STAIR Multi-Channel",
        mount="wall",
        default_height_m=1.20,
        dimensions_m=(0.120, 0.080, 0.035),
        parts=(
            Part3D("box", (0.0, 0.0, 0.016), (0.120, 0.080, 0.032), color="#1E293B", roughness=0.40, metalness=0.48),
            Part3D("box", (0.0, 0.018, 0.033), (0.098, 0.012, 0.003), color="#0D9488", roughness=0.25, metalness=0.20),
            # Numbered step-channel status LED dots
            Part3D("cylinder", (-0.036, -0.012, 0.033), (0.003, 0.002, 0.003), rot=(_HALF_PI, 0.0, 0.0), color="#5EEAD4", roughness=0.2, metalness=0.0, emissive="#14B8A6", emissive_intensity=0.9),
            Part3D("cylinder", (-0.018, -0.012, 0.033), (0.003, 0.002, 0.003), rot=(_HALF_PI, 0.0, 0.0), color="#5EEAD4", roughness=0.2, metalness=0.0, emissive="#14B8A6", emissive_intensity=0.9),
            Part3D("cylinder", (0.0, -0.012, 0.033), (0.003, 0.002, 0.003), rot=(_HALF_PI, 0.0, 0.0), color="#5EEAD4", roughness=0.2, metalness=0.0, emissive="#14B8A6", emissive_intensity=0.9),
            Part3D("cylinder", (0.018, -0.012, 0.033), (0.003, 0.002, 0.003), rot=(_HALF_PI, 0.0, 0.0), color="#5EEAD4", roughness=0.2, metalness=0.0, emissive="#14B8A6", emissive_intensity=0.9),
            Part3D("cylinder", (0.036, -0.012, 0.033), (0.003, 0.002, 0.003), rot=(_HALF_PI, 0.0, 0.0), color="#5EEAD4", roughness=0.2, metalness=0.0, emissive="#14B8A6", emissive_intensity=0.9),
        ),
    ),
    "generic_device": Component3DSpec(
        symbol_key="generic_device",
        title="Arc Smart Automation Node",
        category_group="Entry & Power",
        reference_model="KNX Generic Module",
        mount="wall",
        default_height_m=1.20,
        dimensions_m=(0.086, 0.086, 0.028),
        parts=(
            Part3D("box", (0.0, 0.0, 0.013), (0.086, 0.086, 0.026), color="#334155", roughness=0.40, metalness=0.45),
            Part3D("box", (0.0, 0.028, 0.027), (0.068, 0.010, 0.003), color="#EB622E", roughness=0.30, metalness=0.10, emissive="#EB622E", emissive_intensity=0.6),
            Part3D("cylinder", (0.0, -0.010, 0.027), (0.010, 0.003, 0.010), rot=(_HALF_PI, 0.0, 0.0), color="#E2E8F0", roughness=0.32, metalness=0.50),
        ),
    ),
}


def get_component_3d_spec(symbol_key: str) -> Component3DSpec:
    """Return the `Component3DSpec` for `symbol_key`, falling back to `generic_device`."""
    return COMPONENT_3D_CATALOG.get(symbol_key, COMPONENT_3D_CATALOG["generic_device"])


def serialize_component_catalog(symbol_keys: Optional[Iterable[str]] = None) -> Dict[str, dict]:
    """Return a JSON-serializable dict mapping `symbol_key` -> component 3D spec dict."""
    keys = list(symbol_keys) if symbol_keys is not None else list(COMPONENT_3D_CATALOG.keys())
    return {k: get_component_3d_spec(k).to_dict() for k in keys}


def find_custom_glb_overrides(assets_dir: Optional[str] = None) -> Dict[str, str]:
    """Scan `<assets_dir>/models_3d/<symbol_key>.glb` for optional user-supplied custom 3D models."""
    base = assets_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    models_dir = os.path.join(base, "models_3d")
    overrides: Dict[str, str] = {}
    if not os.path.isdir(models_dir):
        return overrides
    for fname in sorted(os.listdir(models_dir)):
        if fname.lower().endswith(".glb"):
            sym_key = os.path.splitext(fname)[0]
            overrides[sym_key] = os.path.join(models_dir, fname)
    return overrides


# ---------------------------------------------------------------------------
# Pure-Python Standard glTF 2.0 Binary (.glb) Exporter (zero extra deps)
# ---------------------------------------------------------------------------

def _hex_to_rgb_float(hex_color: str) -> Tuple[float, float, float]:
    h = (hex_color or "#CCCCCC").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r = int(h[0:2], 16) / 255.0
        g = int(h[2:4], 16) / 255.0
        b = int(h[4:6], 16) / 255.0
        return (r, g, b)
    except ValueError:
        return (0.8, 0.8, 0.8)


def _euler_xyz_matrix(rx: float, ry: float, rz: float) -> Tuple[Tuple[float, float, float], ...]:
    """Rotation matrix matching Three.js default Euler XYZ order (`R = Rx * Ry * Rz`)."""
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    return (
        (cy * cz, -cy * sz, sy),
        (cx * sz + sx * sy * cz, cx * cz - sx * sy * sz, -sx * cy),
        (sx * sz - cx * sy * cz, sx * cz + cx * sy * sz, cx * cy),
    )


def _transform_mesh(
    positions: List[Tuple[float, float, float]],
    normals: List[Tuple[float, float, float]],
    pos: Tuple[float, float, float],
    rot: Tuple[float, float, float],
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, float]]]:
    m = _euler_xyz_matrix(*rot)
    px, py, pz = pos
    out_p: List[Tuple[float, float, float]] = []
    out_n: List[Tuple[float, float, float]] = []
    for x, y, z in positions:
        tx = m[0][0] * x + m[0][1] * y + m[0][2] * z + px
        ty = m[1][0] * x + m[1][1] * y + m[1][2] * z + py
        tz = m[2][0] * x + m[2][1] * y + m[2][2] * z + pz
        out_p.append((tx, ty, tz))
    for nx, ny, nz in normals:
        tnx = m[0][0] * nx + m[0][1] * ny + m[0][2] * nz
        tny = m[1][0] * nx + m[1][1] * ny + m[1][2] * nz
        tnz = m[2][0] * nx + m[2][1] * ny + m[2][2] * nz
        nl = math.sqrt(tnx * tnx + tny * tny + tnz * tnz) or 1.0
        out_n.append((tnx / nl, tny / nl, tnz / nl))
    return (out_p, out_n)


def _gen_box(w: float, h: float, d: float):
    hx, hy, hz = w * 0.5, h * 0.5, d * 0.5
    faces = [
        ((0, 0, 1), [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]),
        ((0, 0, -1), [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)]),
        ((1, 0, 0), [(hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz)]),
        ((-1, 0, 0), [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz)]),
        ((0, 1, 0), [(-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz)]),
        ((0, -1, 0), [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)]),
    ]
    pos, norm, idx = [], [], []
    for n, quad in faces:
        base = len(pos)
        pos.extend(quad)
        norm.extend([n] * 4)
        idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return pos, norm, idx


def _gen_cylinder(r_top: float, height: float, r_bot: float, radial_segs: int = 20):
    hy = height * 0.5
    pos: List[Tuple[float, float, float]] = []
    norm: List[Tuple[float, float, float]] = []
    idx: List[int] = []
    slope = (r_bot - r_top) / max(height, 1e-6)

    # Side ring vertices (two rings so normals stay smooth around side wall)
    side_base = 0
    for i in range(radial_segs + 1):
        ang = (2.0 * math.pi * i) / radial_segs
        ca, sa = math.cos(ang), math.sin(ang)
        nl = math.sqrt(ca * ca + slope * slope + sa * sa) or 1.0
        n = (ca / nl, slope / nl, sa / nl)
        pos.append((r_top * ca, hy, r_top * sa))
        norm.append(n)
        pos.append((r_bot * ca, -hy, r_bot * sa))
        norm.append(n)
    for i in range(radial_segs):
        a = side_base + i * 2
        b = a + 1
        c = a + 2
        d = a + 3
        idx.extend([a, b, d, a, d, c])

    # Top cap
    if r_top > 1e-6:
        c_idx = len(pos)
        pos.append((0.0, hy, 0.0))
        norm.append((0.0, 1.0, 0.0))
        ring_start = len(pos)
        for i in range(radial_segs + 1):
            ang = (2.0 * math.pi * i) / radial_segs
            pos.append((r_top * math.cos(ang), hy, r_top * math.sin(ang)))
            norm.append((0.0, 1.0, 0.0))
        for i in range(radial_segs):
            idx.extend([c_idx, ring_start + i + 1, ring_start + i])

    # Bottom cap
    if r_bot > 1e-6:
        c_idx = len(pos)
        pos.append((0.0, -hy, 0.0))
        norm.append((0.0, -1.0, 0.0))
        ring_start = len(pos)
        for i in range(radial_segs + 1):
            ang = (2.0 * math.pi * i) / radial_segs
            pos.append((r_bot * math.cos(ang), -hy, r_bot * math.sin(ang)))
            norm.append((0.0, -1.0, 0.0))
        for i in range(radial_segs):
            idx.extend([c_idx, ring_start + i, ring_start + i + 1])

    return pos, norm, idx


def _gen_ellipsoid(rx: float, ry: float, rz: float, hemisphere: bool = False, segs: int = 16, rings: int = 10):
    pos: List[Tuple[float, float, float]] = []
    norm: List[Tuple[float, float, float]] = []
    idx: List[int] = []
    max_phi = _HALF_PI if hemisphere else math.pi
    for r in range(rings + 1):
        phi = (max_phi * r) / rings
        sp, cp = math.sin(phi), math.cos(phi)
        for s in range(segs + 1):
            theta = (2.0 * math.pi * s) / segs
            st, ct = math.sin(theta), math.cos(theta)
            ux, uy, uz = sp * ct, cp, sp * st
            pos.append((rx * ux, ry * uy, rz * uz))
            nx, ny, nz = ux / max(rx, 1e-6), uy / max(ry, 1e-6), uz / max(rz, 1e-6)
            nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            norm.append((nx / nl, ny / nl, nz / nl))
    stride = segs + 1
    for r in range(rings):
        for s in range(segs):
            a = r * stride + s
            b = a + stride
            idx.extend([a, b + 1, b, a, a + 1, b + 1])
    if hemisphere:
        c_idx = len(pos)
        pos.append((0.0, 0.0, 0.0))
        norm.append((0.0, -1.0, 0.0))
        ring_start = len(pos)
        for s in range(segs + 1):
            theta = (2.0 * math.pi * s) / segs
            pos.append((rx * math.cos(theta), 0.0, rz * math.sin(theta)))
            norm.append((0.0, -1.0, 0.0))
        for s in range(segs):
            idx.extend([c_idx, ring_start + s, ring_start + s + 1])
    return pos, norm, idx


def _gen_torus(major_r: float, tube_r: float, major_segs: int = 24, tube_segs: int = 10):
    """Torus lying in the XY plane (matching Three.js `TorusGeometry`)."""
    pos: List[Tuple[float, float, float]] = []
    norm: List[Tuple[float, float, float]] = []
    idx: List[int] = []
    for i in range(major_segs + 1):
        u = (2.0 * math.pi * i) / major_segs
        cu, su = math.cos(u), math.sin(u)
        for j in range(tube_segs + 1):
            v = (2.0 * math.pi * j) / tube_segs
            cv, sv = math.cos(v), math.sin(v)
            x = (major_r + tube_r * cv) * cu
            y = (major_r + tube_r * cv) * su
            z = tube_r * sv
            pos.append((x, y, z))
            norm.append((cv * cu, cv * su, sv))
    stride = tube_segs + 1
    for i in range(major_segs):
        for j in range(tube_segs):
            a = i * stride + j
            b = a + stride
            idx.extend([a, b, b + 1, a, b + 1, a + 1])
    return pos, norm, idx


def _build_part_mesh(part: Part3D):
    sx, sy, sz = part.size
    if part.kind == "box":
        p, n, i = _gen_box(sx, sy, sz)
    elif part.kind == "cylinder":
        p, n, i = _gen_cylinder(sx, sy, sz)
    elif part.kind == "cone":
        p, n, i = _gen_cylinder(sx, sy, sz)
    elif part.kind == "sphere":
        p, n, i = _gen_ellipsoid(sx, sy, sz, hemisphere=False)
    elif part.kind == "hemisphere":
        p, n, i = _gen_ellipsoid(sx, sy, sz, hemisphere=True)
    elif part.kind == "ring":
        p, n, i = _gen_torus(sx, max(sy, 1e-4))
    else:
        p, n, i = _gen_box(max(sx, 0.01), max(sy, 0.01), max(sz, 0.01))
    tp, tn = _transform_mesh(p, n, part.pos, part.rot)
    return tp, tn, i


def export_component_glb(symbol_key: str, output_path: str) -> str:
    """Export a single component spec as a standard glTF 2.0 binary (`.glb`) file."""
    spec = get_component_3d_spec(symbol_key)
    bin_buf = bytearray()
    buffer_views: List[dict] = []
    accessors: List[dict] = []
    materials: List[dict] = []
    mat_cache: Dict[tuple, int] = {}
    primitives: List[dict] = []

    def _pad4() -> None:
        rem = len(bin_buf) % 4
        if rem:
            bin_buf.extend(b"\x00" * (4 - rem))

    def _get_material(part: Part3D) -> int:
        key = (part.color, round(part.roughness, 3), round(part.metalness, 3), part.emissive, round(part.emissive_intensity, 3), round(part.opacity, 3))
        if key in mat_cache:
            return mat_cache[key]
        r, g, b = _hex_to_rgb_float(part.color)
        mat: dict = {
            "name": f"mat_{len(materials)}",
            "pbrMetallicRoughness": {
                "baseColorFactor": [round(r, 4), round(g, 4), round(b, 4), round(part.opacity, 4)],
                "metallicFactor": round(part.metalness, 4),
                "roughnessFactor": round(part.roughness, 4),
            },
        }
        if part.emissive and part.emissive_intensity > 0:
            er, eg, eb = _hex_to_rgb_float(part.emissive)
            s = min(1.0, part.emissive_intensity)
            mat["emissiveFactor"] = [round(er * s, 4), round(eg * s, 4), round(eb * s, 4)]
        if part.opacity < 0.999:
            mat["alphaMode"] = "BLEND"
        idx = len(materials)
        materials.append(mat)
        mat_cache[key] = idx
        return idx

    for part in spec.parts:
        pos, norm, indices = _build_part_mesh(part)
        if not pos or not indices:
            continue

        # POSITION bufferView + accessor
        _pad4()
        pos_off = len(bin_buf)
        xs = [v[0] for v in pos]
        ys = [v[1] for v in pos]
        zs = [v[2] for v in pos]
        for vx, vy, vz in pos:
            bin_buf.extend(struct.pack("<fff", vx, vy, vz))
        pos_len = len(bin_buf) - pos_off
        pos_bv = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len, "target": 34962})
        pos_acc = len(accessors)
        accessors.append({
            "bufferView": pos_bv,
            "componentType": 5126,  # FLOAT
            "count": len(pos),
            "type": "VEC3",
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        })

        # NORMAL bufferView + accessor
        _pad4()
        norm_off = len(bin_buf)
        for nx, ny, nz in norm:
            bin_buf.extend(struct.pack("<fff", nx, ny, nz))
        norm_len = len(bin_buf) - norm_off
        norm_bv = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": norm_off, "byteLength": norm_len, "target": 34962})
        norm_acc = len(accessors)
        accessors.append({
            "bufferView": norm_bv,
            "componentType": 5126,  # FLOAT
            "count": len(norm),
            "type": "VEC3",
        })

        # INDICES bufferView + accessor (unsigned short when < 65535, else unsigned int)
        _pad4()
        idx_off = len(bin_buf)
        use_u32 = len(pos) > 65535
        fmt = "<I" if use_u32 else "<H"
        ctype = 5125 if use_u32 else 5123
        for ii in indices:
            bin_buf.extend(struct.pack(fmt, ii))
        idx_len = len(bin_buf) - idx_off
        idx_bv = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len, "target": 34963})
        idx_acc = len(accessors)
        accessors.append({
            "bufferView": idx_bv,
            "componentType": ctype,
            "count": len(indices),
            "type": "SCALAR",
        })

        primitives.append({
            "attributes": {"POSITION": pos_acc, "NORMAL": norm_acc},
            "indices": idx_acc,
            "material": _get_material(part),
        })

    _pad4()

    gltf = {
        "asset": {
            "version": "2.0",
            "generator": "Arc CAD Automation Mapper v2.2.0",
        },
        "scene": 0,
        "scenes": [{"name": spec.symbol_key, "nodes": [0]}],
        "nodes": [{"name": spec.symbol_key, "mesh": 0}],
        "meshes": [{"name": spec.title, "primitives": primitives}],
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_buf)}],
    }

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    j_rem = len(json_bytes) % 4
    if j_rem:
        json_bytes += b" " * (4 - j_rem)

    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    header = struct.pack("<III", 0x46546C67, 2, total_length)  # magic 'glTF', version 2
    json_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)  # 'JSON'
    bin_hdr = struct.pack("<II", len(bin_buf), 0x004E4942)  # 'BIN\0'

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(header)
        f.write(json_hdr)
        f.write(json_bytes)
        f.write(bin_hdr)
        f.write(bin_buf)
    return output_path


def export_all_components_glb(output_dir: str) -> List[str]:
    """Export all 41 components in `COMPONENT_3D_CATALOG` as `.glb` files in `output_dir`."""
    os.makedirs(output_dir, exist_ok=True)
    paths: List[str] = []
    for key in COMPONENT_3D_CATALOG:
        out = os.path.join(output_dir, f"{key}.glb")
        paths.append(export_component_glb(key, out))
    return paths
