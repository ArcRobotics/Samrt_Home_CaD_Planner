"""Quotation PDF parser tailored for Arc / Panasonic KNX quotations (v2.0.0).

Supports:
  - Both 7-column priced tables (S/N | Picture | Brief Description | Model | Price | Q | Total)
    and 5-column unpriced tables (S/N | Picture | Brief Description | Model | Q)
  - Header-less continuation pages & swapped Picture/Model columns on CCTV tables
  - Multi-unit quotations (e.g., Apartment 01, Apartment 02) via `parse_quotation_units()`
  - Expanded classification: PHX1 (12.35"), Nexgen Water Sensor, Indoor/Outdoor CCTV,
    NVR, PoE Switch, Storage HDD (aggregated into `network_rack`), Water Solenoid Valve,
    Central vs. Standalone Sound System Amplifiers & Speakers, and Smart Door Locks (SL50/SL60).
"""
from __future__ import annotations
import re
from typing import Dict, List, Optional, Tuple
import pdfplumber

from models import QuoteItem, ProjectMetadata, new_id
from symbols import SYMBOL_CATALOG


def _clean(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def _clean_model(model: str) -> str:
    m = _clean(model)
    m = re.sub(r"-\s+", "-", m)
    m = re.sub(r"([A-Z0-9]{5,})\s+([A-Z])$", r"\1\2", m)
    return m


def _normalize_unit_banner(text: str) -> Optional[Tuple[str, str]]:
    """Detect unit/apartment banner rows such as 'apartment 02 (29 On/Off Lighting...)'."""
    t = _clean(text)
    m = re.search(r"\b(apartment|apt|unit|villa|flat)\s*0*(\d+)\b", t, re.I)
    if m:
        num = int(m.group(2))
        return (f"apartment_{num:02d}", f"Apartment {num:02d}")
    return None


def _is_currency_cell(s: str) -> bool:
    return bool(re.match(r"^\s*-?\s*(egp|usd|eur|sar|aed)\b", s or "", re.I))


def _is_arabic_supply_note(s: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in (s or ""))


def _classify_item(sn: str, section: str, desc: str, model: str) -> Tuple[str, str, str]:
    """Classify primarily from description & model, with section context for Audio/CCTV."""
    dm = f"{desc} {model}".lower()
    sec = (section or "").lower()
    sn_s = (sn or "").strip()

    # Cables first so trailing cable rows never misclassify as nearby sections
    if ("cable" in dm and ("knx" in dm or "twisted pair" in dm or "foil" in dm or "core" in dm)) or sn_s == "8044":
        return "generic_device", "cable", "KNX Shielded Cable"

    # Smart Door Locks MUST be checked before intercom/touch screens (SL50/SL60 descriptions mention intercom & screen!)
    if ("door lock" in dm or "smart lock" in dm or "wi-fi lock" in dm or "sl50" in dm or "sl60" in dm or sn_s in ("2160", "2164")):
        return "door_lock", "field_entry", "Smart Door Lock"

    # Touch screens (descending size order)
    if any(k in dm for k in ("12.35", "12 inch", "12-inch", '12"', "12”", "phx1")) or sn_s == "2605":
        return "screen_12in", "field_ui", "12\" Touch Screen"
    if any(k in dm for k in ("10.36", "10 inch", "10-inch", "ph81")) or sn_s == "2611":
        return "screen_10in", "field_ui", "10.36\" Touch Screen"
    if any(k in dm for k in ("8-inch", "8 inch", "pg71")) or sn_s == "2604":
        return "screen_8in", "field_ui", "8\" Touch Screen"
    if any(k in dm for k in ('4"', "4”", "4-inch", "4 inch", "ps51")) or sn_s == "2606":
        return "screen_4in", "field_ui", "4\" Touch Screen"

    # Switches & push buttons
    if ("display" in dm and ("switch" in dm or "wrkt6204" in dm)) or "wrkt62045fa" in dm or sn_s == "117":
        return "switch_display_4g", "field_ui", "4-Gang Display Switch"
    if "push button" in dm or "wrkt642" in dm:
        if "2 gang" in dm or "2g" in dm or "6422" in dm:
            return "pushbutton_2g", "field_ui", "2-Gang Push Button"
        return "pushbutton_4g", "field_ui", "4-Gang Push Button"

    # Motorized curtains & tracks
    if "curtain motor" in dm or "mwc1" in dm or "bcm400" in dm or sn_s == "8170":
        return "curtain_motor", "field_motor", "KNX Curtain Motor"
    if "curtain track" in dm or ("track" in dm and "aluminum" in dm) or sn_s == "8171":
        return "curtain_motor", "other", "KNX Curtain Track (m)"

    # AC / IR
    if "ir transmitter" in dm or "wrkt26401" in dm or sn_s == "105":
        return "ir_ac_tx", "field_ac", "KNX IR Transmitter (AC)"
    if "ir interface" in dm or "ir100" in dm or "wrkt26115" in dm or sn_s == "102":
        return "ir_ac_tx", "panel", "KNX IR Interface IR100"

    # Security / CCTV / Network (check cameras BEFORE HDD/storage so "on-board storage" in camera specs never hits NVR!)
    if ("dome" in dm or "in door" in dm or "indoor" in dm or "2cd1163" in dm or sn_s == "6224") and ("camera" in dm or "hikvision" in dm or "kvision" in dm or "cctv" in sec or "6 mp" in dm):
        return "cctv_indoor", "field_security", "Indoor Dome CCTV"
    if ("bullet" in dm or "out door" in dm or "outdoor" in dm or "2cd1063" in dm or sn_s == "6225") and ("camera" in dm or "hikvision" in dm or "kvision" in dm or "cctv" in sec or "6 mp" in dm):
        return "cctv_outdoor", "field_security", "Outdoor Bullet CCTV"
    if "nvr" in dm or "ds-76" in dm or sn_s in ("7090", "7096"):
        return "nvr", "panel_network", "NVR Recorder (Rack)"
    if ("poe" in dm and "switch" in dm) or "network switch" in dm or sn_s in ("1027", "1028"):
        return "poe_switch", "panel_network", "PoE Network Switch (Rack)"
    if "hdd" in dm or "purple" in dm or sn_s == "60353" or (re.search(r"\bstorage\b", dm) and "on-board" not in dm and "sd card" not in dm):
        return "nvr", "panel_network", "CCTV Storage HDD (Rack)"
    if "access point" in dm or "wifi ap" in dm or "wi-fi ap" in dm or "ap371" in dm or sn_s == "1118":
        return "access_point", "field_network", "Wi-Fi Access Point"

    # Intercom
    if "intercom" in dm or "door phone" in dm or "e12s" in dm or sn_s == "4098":
        return "intercom", "field_entry", "SIP Video Intercom"

    # Sensors & Valves (Water Sensor / Flood / Presence / PIR / Gas / Smoke)
    if "water valve" in dm or ("solenoid" in dm and "valve" in dm) or "2w160" in dm or sn_s == "8051":
        return "water_valve", "field_sensor", "Water Solenoid Valve"
    if "gas valve" in dm or ("ball valve" in dm and "gas" in dm) or sn_s == "1017":
        return "gas_valve", "field_sensor", "Gas Shut-Off Valve"
    if "flood" in dm or "ld-81" in dm or "water sensor" in dm or "nexgen water" in dm or sn_s in ("8120", "8179"):
        return "flood_detector", "field_sensor", "Water / Flood Sensor"
    if "gas" in dm and "sensor" in dm or sn_s in ("8119", "8052"):
        return "gas_sensor", "field_sensor", "Gas Sensor 12V"
    if "presence" in dm or "wrkt32015" in dm or sn_s == "106":
        return "presence_sensor", "field_sensor", "Presence Sensor"
    if "pir" in dm or "motion" in dm or sn_s == "8047":
        return "pir_sensor", "field_sensor", "PIR Motion Sensor"
    if "smoke" in dm and ("sensor" in dm or "detector" in dm):
        return "smoke_sensor", "field_sensor", "Smoke Detector"

    # Sound System: Central vs. Standalone (check amplifiers BEFORE speakers because amp specs say "Compatible with ... speakers"!)
    is_standalone_audio = ("stand alone" in sec or "standalone" in sec or sn_s in ("4085", "4035"))
    if ("amplifier" in dm or "amp-" in dm or "2x10w" in dm or "2 x 50watt" in dm or sn_s in ("2607", "4085")):
        if is_standalone_audio:
            return "amp_standalone", "field_av", "Standalone Amplifier (86)"
        return "amplifier", "field_av", "Central Smart Amplifier"
    if "speaker" in dm or sn_s in ("4054", "4035"):
        if is_standalone_audio or ("3w/6w" in dm and "ceiling speaker" in dm):
            return "speaker_standalone", "field_av", "Standalone Ceiling Speaker"
        return "speaker", "field_av", "Central Ceiling Speaker"

    # Motors & Misc
    if "shutter motor" in dm or ("shutter" in dm and "actuator" not in dm):
        return "shutter_motor", "field_motor", "KNX Shutter Motor"
    if "binary input" in dm or "wrkt2406" in dm or sn_s == "103":
        return "ha_panel", "panel", "KNX Binary Input 6-Way (Panel)"
    if "dry contact" in dm and "touch screen" not in dm and "panel" not in dm:
        return "dry_contact", "field_ui", "KNX Dry Contact"
    if "heating" in dm or "thermostat" in dm:
        return "heating_ctrl", "field_ac", "Heating / Thermostat"
    if "actuator" in dm or "power supply" in dm or "circuit protection" in dm or "ps164" in dm or "mx124" in dm or sn_s in ("104", "108", "109", "8079"):
        return "ha_panel", "panel", _short_panel_name(desc or sn_s)
    if "intercom" in sec:
        return "intercom", "field_entry", "SIP Video Intercom"
    return "generic_device", "other", desc[:42] if desc else "KNX Device"


def _short_panel_name(desc: str) -> str:
    dl = (desc or "").lower()
    if "actuator" in dl:
        return "KNX Mix Actuator (Panel)"
    if "power supply" in dl:
        return "KNX Power Supply 640mA (Panel)"
    if "circuit protection" in dl or dl.strip() == "8079":
        return "Circuit Protection (Panel)"
    return desc[:40] if desc else "KNX Panel Module"


def _extract_qty_and_flags(raw_row: List[str], has_price_cols: bool) -> Tuple[int, bool]:
    """Extract item quantity and optional flag from a normalized table row."""
    non_empty = [c for c in raw_row if c]
    if not non_empty:
        return 0, False

    # Inspect trailing cells from right to left to find qty cell cleanly
    candidates: List[str] = []
    if has_price_cols and len(raw_row) >= 2:
        # 7-col priced tables store Q right before Total EGP (raw_row[-2])
        candidates = [raw_row[-2], raw_row[-1]]
    else:
        candidates = [raw_row[-1]] + ([raw_row[-2]] if len(raw_row) >= 2 else [])

    for cell in candidates:
        cl = cell.lower().strip()
        if not cl or cl == "-" or _is_currency_cell(cl):
            continue
        if "optional" in cl:
            return 1, True
        if _is_arabic_supply_note(cl):
            return 1, False
        if re.fullmatch(r"\d{1,4}", cl):
            return int(cl), False

    # Fallback: scan right-to-left ignoring currency cells and SN column
    for idx in range(len(raw_row) - 1, 0, -1):
        cl = raw_row[idx].lower().strip()
        if not cl or cl == "-" or _is_currency_cell(cl):
            continue
        if "optional" in cl:
            return 1, True
        if re.fullmatch(r"\d{1,4}", cl):
            return int(cl), False
    return 0, False


def _pick_desc_and_model(raw_row: List[str], qty_idx_hint: int) -> Tuple[str, str]:
    """Choose (description, model_number) safely regardless of empty spacer columns or swapped CCTV columns."""
    inner = [c for c in raw_row[1:qty_idx_hint] if c and not _is_currency_cell(c) and c.lower() not in ("with icons", "-", "optional") and not _is_arabic_supply_note(c)]
    if not inner:
        return ("", "")
    if len(inner) == 1:
        val = inner[0]
        return (val, _clean_model(val) if len(val) <= 28 else "")
    # Longest text cell is the Brief Description; shorter identifier-like cell is the Model Number
    desc = max(inner, key=len)
    others = [c for c in inner if c != desc]
    # Prefer non-pure-integer model string
    model = ""
    for cand in others:
        if not re.fullmatch(r"\d+", cand):
            model = _clean_model(cand)
            break
    if not model and others:
        model = _clean_model(others[0])
    return (desc, model)


def parse_quotation_units(pdf_path: str) -> Tuple[ProjectMetadata, Dict[str, List[QuoteItem]]]:
    """Parse an Arc/Panasonic KNX quotation PDF into metadata and per-unit QuoteItem lists.

    Single-unit quotations return one entry `{"default": [...]}` (or `{"apartment_01": [...]}`).
    Multi-unit quotations (e.g. Eng. John #4041) split cleanly into `{"apartment_01": [...], "apartment_02": [...]}`.
    """
    meta = ProjectMetadata()
    units: Dict[str, List[QuoteItem]] = {}
    unit_labels: Dict[str, str] = {}
    current_unit_key = "default"
    current_unit_label = "Default Unit"
    current_section = "General"
    saw_explicit_unit = False

    with pdfplumber.open(pdf_path) as pdf:
        full_text = "\n".join((p.extract_text() or "") for p in pdf.pages)

        m_q = re.search(r"Quotation\s*#\s*[:\-]?\s*([A-Za-z0-9\-/]+)", full_text, re.I)
        if m_q:
            meta.quotation_number = m_q.group(1).strip()
        m_date = re.search(r"Date\s*[:\-]?\s*([0-9]{1,2}[/\-][0-9]{1,2}[/\-][0-9]{2,4})", full_text, re.I)
        if m_date:
            meta.date_str = m_date.group(1).strip()
        m_client = re.search(r"Q(?:uo|ou)ted\s*to\s*[:\-]?\s*(.+)", full_text, re.I)
        if m_client:
            meta.project_name = m_client.group(1).strip().rstrip(".")

        # Detect if the quotation uses currency/price columns globally
        doc_has_prices = bool(re.search(r"\b(EGP|USD|EUR)\s+[\d,]+\.?\d*", full_text, re.I))

        # Check if Page 1 already implies Apartment 01 when later pages declare Apartment 02
        if re.search(r"\bapartment\s*0?2\b", full_text, re.I):
            current_unit_key = "apartment_01"
            current_unit_label = "Apartment 01"
            saw_explicit_unit = True

        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                for raw_row in table:
                    row = [_clean(c) for c in (raw_row or [])]
                    non_empty = [c for c in row if c]
                    if not non_empty:
                        continue

                    joined = " ".join(non_empty).lower()
                    # Skip table header rows
                    if any(k in (row[0].lower() if row else "") for k in ("s/n", "(b) controller")) or (
                        "brief description" in joined and "model" in joined
                    ):
                        continue

                    # Check unit banner rows (e.g. "apartment 02 (...)")
                    if len(non_empty) == 1:
                        ub = _normalize_unit_banner(non_empty[0])
                        if ub:
                            current_unit_key, current_unit_label = ub
                            saw_explicit_unit = True
                            continue

                    # Check totals & footer notes
                    if re.match(r"^(subtotal|installation fees|discount|total\b|terms and conditions|notes:|\*)", joined):
                        continue

                    # Section banner row: exactly 1 non-empty cell anywhere in the row (centered banners in Quotation2.pdf!)
                    if len(non_empty) == 1:
                        cand_sec = non_empty[0]
                        if not re.fullmatch(r"\d+", cand_sec) and len(cand_sec) <= 45:
                            current_section = cand_sec
                        continue

                    # Skip rows that look like section headers where only 1 cell is text & rest are blank/dashes
                    text_cells = [c for c in row if c and c not in ("-", "—")]
                    if len(text_cells) <= 1:
                        continue

                    sn = row[0] if row else ""
                    if not re.fullmatch(r"\d{2,6}", sn):
                        # Might be a sub-header or merged continuation note
                        if not sn:
                            # Handle KNX cable row on Quotation2.pdf p.4 where S/N cell is merged/blank
                            if "knx" in joined and "cable" in joined and "shield" in joined:
                                sn = "8044"
                            else:
                                continue
                        else:
                            continue

                    row_has_price = doc_has_prices and any(_is_currency_cell(c) for c in row)
                    qty, optional_flag = _extract_qty_and_flags(row, has_price_cols=row_has_price)
                    if qty <= 0:
                        continue

                    # Determine index boundary before price/qty columns
                    qty_idx = len(row) - 1
                    for idx in range(len(row) - 1, 0, -1):
                        cl = row[idx].lower()
                        if _is_currency_cell(cl) or "optional" in cl or _is_arabic_supply_note(cl) or re.fullmatch(r"\d{1,4}", cl):
                            qty_idx = idx
                        else:
                            break

                    desc, model = _pick_desc_and_model(row, qty_idx)
                    if not desc and sn == "8079":
                        desc = "circuit protection"
                    elif not desc and sn == "60353":
                        desc = "HDD Purple 4 Tera"
                    elif not desc and sn == "1028":
                        desc = "Switch 16 Port POE"
                    elif not desc and sn == "1027":
                        desc = "Switch 8 Port POE"

                    symbol_key, category, short_label = _classify_item(sn, current_section, desc, model)
                    if category == "cable":
                        model = f"KNX-4x0.8 ({qty}m)"
                    elif not model and symbol_key in SYMBOL_CATALOG:
                        model = SYMBOL_CATALOG[symbol_key].default_model

                    # Aggregate panel & network rack hardware cleanly; include field items unless optional
                    included = (not optional_flag) and (
                        category
                        in (
                            "field_ui",
                            "field_motor",
                            "field_entry",
                            "field_sensor",
                            "field_ac",
                            "field_av",
                            "field_network",
                            "field_security",
                        )
                    )
                    # Optional cable/section banners flagged optional in section name
                    if "optional" in current_section.lower():
                        optional_flag = True
                        included = False

                    item = QuoteItem(
                        item_id=new_id("qi"),
                        sn=sn,
                        section=current_section,
                        description=desc or short_label,
                        model_number=model,
                        quantity=qty,
                        symbol_key=symbol_key,
                        category=category,
                        included=included,
                        optional_flag=optional_flag,
                        short_label=short_label,
                        unit_key=current_unit_key,
                        unit_label=current_unit_label,
                    )
                    units.setdefault(current_unit_key, []).append(item)
                    unit_labels[current_unit_key] = current_unit_label

    if not units:
        units["default"] = []
        unit_labels["default"] = "Default Unit"

    # Aggregate panel hardware -> single HA Panel, and CCTV/NVR/HDD/PoE Switch -> single Network / CCTV Rack (Q1 Option A)
    for ukey, uitems in units.items():
        ulabel = unit_labels.get(ukey, ukey)
        if any(it.category == "panel" for it in uitems) and not any(it.symbol_key == "ha_panel" and it.sn == "DB" for it in uitems):
            uitems.append(
                QuoteItem(
                    item_id=new_id("qi"),
                    sn="DB",
                    section="Panel",
                    description="HA (Home Automation Panel) - Aggregates Actuators, PSU, Binary Inputs & Breakers",
                    model_number="KNX-DB",
                    quantity=1,
                    symbol_key="ha_panel",
                    category="panel",
                    included=True,
                    optional_flag=False,
                    short_label="HA Panel (Floor DB)",
                    unit_key=ukey,
                    unit_label=ulabel,
                )
            )
        if any(it.category == "panel_network" for it in uitems) and not any(it.symbol_key == "network_rack" for it in uitems):
            uitems.append(
                QuoteItem(
                    item_id=new_id("qi"),
                    sn="RACK",
                    section="Network / CCTV Rack",
                    description="Network / CCTV Rack - Aggregates NVR, Storage HDD & PoE Switch",
                    model_number="NET-RACK",
                    quantity=1,
                    symbol_key="network_rack",
                    category="panel_network",
                    included=True,
                    optional_flag=False,
                    short_label="Network / CCTV Rack",
                    unit_key=ukey,
                    unit_label=ulabel,
                )
            )

    return meta, units


def parse_quotation_pdf(pdf_path: str, unit_key: Optional[str] = None) -> Tuple[ProjectMetadata, List[QuoteItem]]:
    """Backwards-compatible entry point returning (meta, items) for a single unit or flattened BOM."""
    meta, units = parse_quotation_units(pdf_path)
    if unit_key and unit_key in units:
        return meta, list(units[unit_key])
    if len(units) == 1:
        return meta, list(next(iter(units.values())))
    # Flattened list across all units if caller didn't pick one
    combined: List[QuoteItem] = []
    for uitems in units.values():
        combined.extend(uitems)
    return meta, combined
