"""Quotation PDF parser tailored for Panasonic KNX / NexGen quotations."""
from __future__ import annotations
import re
from typing import List, Tuple
import pdfplumber

from models import QuoteItem, ProjectMetadata, new_id
from symbols import SYMBOL_CATALOG


def _clean(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def _clean_model(model: str) -> str:
    m = _clean(model)
    m = re.sub(r"-\s+", "-", m)
    m = re.sub(r"([A-Z0-9]{5,})\s+([A-Z])$", r"\1\2", m)
    return m


def _classify_item(sn: str, section: str, desc: str, model: str) -> Tuple[str, str, str]:
    """Classify primarily from description & model (avoiding section-bleed into later rows)."""
    dm = f"{desc} {model}".lower()
    sec = section.lower()

    # Check cables first so trailing cable rows under 'intercom' don't misclassify
    if ("cable" in dm and ("knx" in dm or "twisted pair" in dm or "foil" in dm or "core" in dm)) or sn == "8044":
        return "generic_device", "cable", "KNX Shielded Cable"
    if "12 inch" in dm or "12-inch" in dm or "12\"" in dm or "12”" in dm:
        return "screen_12in", "field_ui", "12\" Touch Screen"
    if "10.36" in dm or "10 inch" in dm or "10-inch" in dm:
        return "screen_10in", "field_ui", "10.36\" Touch Screen"
    if "8-inch" in dm or "8 inch" in dm or "pg71" in dm or sn == "2604":
        return "screen_8in", "field_ui", "8\" Touch Screen"
    if "4\"" in dm or "4”" in dm or "4-inch" in dm or "4 inch" in dm or "ps51" in dm or sn == "2606":
        return "screen_4in", "field_ui", "4\" Touch Screen"
    if "display" in dm and ("switch" in dm or "wrkt6204" in dm):
        return "switch_display_4g", "field_ui", "4-Gang Display Switch"
    if "push button" in dm or "wrkt642" in dm:
        if "2 gang" in dm or "2g" in dm or "6422" in dm:
            return "pushbutton_2g", "field_ui", "2-Gang Push Button"
        return "pushbutton_4g", "field_ui", "4-Gang Push Button"
    if "curtain motor" in dm or "mwc1" in dm:
        return "curtain_motor", "field_motor", "KNX Curtain Motor"
    if "curtain track" in dm or ("track" in dm and "aluminum" in dm):
        return "curtain_motor", "other", "KNX Curtain Track (m)"
    if "ir transmitter" in dm or "wrkt26401" in dm:
        return "ir_ac_tx", "field_ac", "KNX IR Transmitter (AC)"
    if "ir interface" in dm or "ir100" in dm or "wrkt26115" in dm:
        return "ir_ac_tx", "panel", "KNX IR Interface IR100"
    if "intercom" in dm or "door phone" in dm or "e12s" in dm:
        return "intercom", "field_entry", "SIP Video Intercom"
    if "presence" in dm or "wrkt32015" in dm:
        return "presence_sensor", "field_sensor", "Presence Sensor"
    if "pir" in dm or "motion" in dm:
        return "pir_sensor", "field_sensor", "PIR Motion Sensor"
    if "flood" in dm or "ld-81" in dm:
        return "flood_detector", "field_sensor", "Bus Flood Detector"
    if "gas" in dm and "sensor" in dm:
        return "gas_sensor", "field_sensor", "Gas Sensor 12V"
    if "speaker" in dm:
        return "speaker", "field_av", "AV Speaker"
    if "access point" in dm or "wifi ap" in dm or "wi-fi ap" in dm:
        return "access_point", "field_network", "Wi-Fi Access Point"
    if "shutter motor" in dm or ("shutter" in dm and "actuator" not in dm):
        return "shutter_motor", "field_motor", "KNX Shutter Motor"
    if "smoke" in dm and ("sensor" in dm or "detector" in dm):
        return "smoke_sensor", "field_sensor", "Smoke Detector"
    if "gas valve" in dm:
        return "gas_valve", "field_sensor", "Gas Shut-Off Valve"
    if "dry contact" in dm and "touch screen" not in dm and "panel" not in dm:
        return "dry_contact", "field_ui", "KNX Dry Contact"
    if "heating" in dm or "thermostat" in dm:
        return "heating_ctrl", "field_ac", "Heating / Thermostat"
    if "amplifier" in dm:
        return "amplifier", "field_av", "AV Amplifier"
    if "door lock" in dm or "smart lock" in dm:
        return "door_lock", "field_entry", "Smart Door Lock"
    if "actuator" in dm or "power supply" in dm or "circuit protection" in dm or "ps164" in dm or "mx124" in dm:
        return "ha_panel", "panel", _short_panel_name(desc)
    if "intercom" in sec:
        return "intercom", "field_entry", "SIP Video Intercom"
    return "generic_device", "other", desc[:42] if desc else "KNX Device"


def _short_panel_name(desc: str) -> str:
    dl = desc.lower()
    if "actuator" in dl:
        return "KNX Mix Actuator (Panel)"
    if "power supply" in dl:
        return "KNX Power Supply 640mA (Panel)"
    if "circuit protection" in dl:
        return "Circuit Protection (Panel)"
    return desc[:40]


def parse_quotation_pdf(pdf_path: str) -> Tuple[ProjectMetadata, List[QuoteItem]]:
    """Parse a NexGen/Panasonic KNX quotation PDF into metadata and structured QuoteItems."""
    meta = ProjectMetadata()
    items: List[QuoteItem] = []
    current_section = "General"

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

        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                for raw_row in table:
                    row = [_clean(c) for c in (raw_row or [])]
                    if not any(row):
                        continue
                    while len(row) < 5:
                        row.append("")

                    c0, c1, c2, c3, c4 = row[0], row[1], row[2], row[3], row[4]
                    joined = " ".join(row).lower()

                    if c0.lower() in ("s/n", "sn", "(b) controller"):
                        continue
                    if joined.startswith("total") or "terms and conditions" in joined or joined.startswith("notes:"):
                        continue

                    if c0 and not c2 and not c3 and not c4:
                        current_section = c0
                        continue

                    qty_raw = c4.lower()
                    optional_flag = "optional" in qty_raw
                    qty = 0
                    if optional_flag:
                        qty = 1
                    elif "egp" in qty_raw or "usd" in qty_raw or "eur" in qty_raw:
                        m_num = re.search(r"\d+", c3)
                        qty = int(m_num.group()) if m_num else 1
                    else:
                        m_num = re.search(r"\d+", qty_raw)
                        if m_num:
                            qty = int(m_num.group())

                    if qty <= 0:
                        continue

                    desc = c2 or c1 or c0
                    model = "" if re.match(r"^(EGP|USD|EUR)\s", c3, re.I) else _clean_model(c3)
                    symbol_key, category, short_label = _classify_item(c0, current_section, desc, model)
                    if category == "cable" and model.isdigit():
                        model = f"KNX-4x0.8 ({model}m)"
                    elif not model and symbol_key in SYMBOL_CATALOG:
                        model = SYMBOL_CATALOG[symbol_key].default_model

                    included = (not optional_flag) and (
                        category in ("field_ui", "field_motor", "field_entry", "field_sensor", "field_ac", "field_av", "field_network")
                    )

                    items.append(
                        QuoteItem(
                            item_id=new_id("qi"),
                            sn=c0,
                            section=current_section,
                            description=desc,
                            model_number=model,
                            quantity=qty,
                            symbol_key=symbol_key,
                            category=category,
                            included=included,
                            optional_flag=optional_flag,
                            short_label=short_label,
                        )
                    )

    if any(it.category == "panel" for it in items):
        items.append(
            QuoteItem(
                item_id=new_id("qi"),
                sn="DB",
                section="Panel",
                description="HA (Home Automation Panel) - Aggregates Actuators, PSU & Breakers",
                model_number="KNX-DB",
                quantity=1,
                symbol_key="ha_panel",
                category="panel",
                included=True,
                optional_flag=False,
                short_label="HA Panel (Floor DB)",
            )
        )

    return meta, items
