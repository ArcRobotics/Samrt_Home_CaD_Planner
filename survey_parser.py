"""Universal NexGen Survey Sheet Parser (Deterministic Mode).

Supports all 4 real NexGen Survey Sheet PDF layouts plus Excel (.xlsx):
  1) Single-Floor Matrix Table (e.g. #3537 Apartment)
  2) Multi-Floor Matrix Table with vertical/merged Floor column (e.g. #3574 Villa, 4070 Villa)
  3) Stacked Floor Matrix Tables with per-floor header banners (e.g. 3687 Villa)
  4) Spatial Survey Sheet numbered device list format (e.g. PROJ_2160_210926)
"""
from __future__ import annotations
import os
import re
from typing import Dict, List, Optional, Tuple
import pdfplumber

from models import SurveyFloor, SurveyRoomEntry, SurveySheetData, new_id


def _clean(s: Optional[str]) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def normalize_floor_identity(raw: str) -> Tuple[str, str]:
    """Normalize messy/fragmented floor strings (e.g. 'g ro u n d Flo o r', 'Basement (L-1)')
    into (floor_key, clean_label)."""
    compact = re.sub(r"[^a-z0-9\u0600-\u06FF]+", "", (raw or "").lower())
    if not compact:
        return ("", "")
    if "basement" in compact or "l1" == compact or "l-1" in (raw or "").lower() or "بدروم" in compact:
        return ("basement", "Basement")
    if "ground" in compact or "l0" in compact or "ارضي" in compact or "أرضي" in compact:
        return ("ground", "Ground Floor")
    if "first" in compact or "1st" in compact or "(l1)" in (raw or "").lower() or "اول" in compact or "أول" in compact:
        return ("first", "First Floor")
    if "second" in compact or "2nd" in compact or "ثاني" in compact:
        return ("second", "Second Floor")
    if "third" in compact or "3rd" in compact:
        return ("third", "Third Floor")
    if "roof" in compact or "penthouse" in compact or "(l2)" in (raw or "").lower() or "روف" in compact or "سطح" in compact:
        return ("roof", "Roof Floor")
    if "landscape" in compact or "garden" in compact or "لاندسكيب" in compact:
        return ("landscape", "Landscape")
    if "apartment" in compact or "flat" in compact or "شقة" in compact:
        return ("ground", "Apartment")
    return ("", "")


def classify_survey_room_category(room_name: str) -> str:
    low = _clean(room_name).lower()
    if any(k in low for k in ("master bed", "master room", "m.bed", "master suite")):
        return "master_bedroom"
    if any(k in low for k in ("bed", "room", "نوم")) and not any(k in low for k in ("living", "dining", "dinning", "bath", "toilet")):
        return "bedroom"
    if any(k in low for k in ("bath", "toilet", "w.c", "wc", "حمام")):
        return "bathroom"
    if any(k in low for k in ("reception", "reciption", "salon", "ريسبشن")):
        return "reception"
    if any(k in low for k in ("living", "lounge", "family", "معيشة")):
        return "living"
    if any(k in low for k in ("dining", "dinning", "سفرة")):
        return "dining"
    if any(k in low for k in ("kitchen", "pantry", "مطبخ")):
        return "kitchen"
    if any(k in low for k in ("dressing", "wardrobe", "closet", "دريسنج")):
        return "dressing"
    if any(k in low for k in ("corridor", "corridoor", "lobby", "foyer", "hall", "passage", "طرقة", "ممر")):
        return "corridor"
    if any(k in low for k in ("office", "study", "مكتب")):
        return "office"
    if any(k in low for k in ("entrance", "entry", "مدخل")):
        return "entrance"
    if any(k in low for k in ("terrace", "trrace", "balcony", "out door", "outdoor", "seating", "sating", "pool", "lanscape", "landscape")):
        return "balcony"
    if any(k in low for k in ("stair", "سلم")):
        return "circulation"
    if any(k in low for k in ("laundry", "storage", "store", "maid", "service", "gym")):
        return "utility"
    return "other"


def map_survey_column_to_symbol(header: str) -> Optional[str]:
    """Map a survey column header or spatial list device string to a SYMBOL_CATALOG key or '__lighting__'."""
    h = re.sub(r"\s+", " ", (header or "").lower()).strip()
    if not h or h in ("area", "room", "room type", "floor", "#", "no", "no."):
        return None
    if any(k in h for k in ("light", "lighting")):
        return "__lighting__"

    # Screens (check 12, 10, 8, 4 in descending size order; also handle OCR typos like 't.54', 'binch')
    if any(k in h for k in ("12.35", "12 inch", "12inch", '12"')):
        return "screen_12in"
    if any(k in h for k in ("10.36", "10 inch", "10inch", '10"')):
        return "screen_10in"
    if any(k in h for k in ("8 inch", "8inch", "binch", '8"')):
        return "screen_8in"
    if any(k in h for k in ("4 inch", "4inch", "t.54", '4"')) or ("t.s" in h and "4" in h):
        return "screen_4in"

    if "push" in h and ("button" in h or "putton" in h):
        return "pushbutton_2g" if "2g" in h or "2 gang" in h else "pushbutton_4g"
    if "keypad" in h:
        return "switch_display_4g"
    if "dry contact" in h or h == "dry":
        return "dry_contact"
    if "curtain" in h:
        return "curtain_motor"
    if "shutter" in h:
        return "shutter_motor"
    if "rollup" in h or "roll-up" in h or "roll up" in h:
        return "rollup_motor"
    if "heating" in h or "thermostat" in h:
        return "heating_ctrl"
    if "piano" in h and "stair" in h:
        return "piano_stairs"
    if "outdoor" in h and "speaker" in h:
        return "outdoor_speaker"
    if "speaker" in h:
        return "speaker"
    if "amplifier" in h or h == "amp":
        return "amplifier"
    if "access" in h or "wifi" in h or "wi-fi" in h:
        return "access_point"
    if "intercom" in h or "door phone" in h:
        return "intercom"
    if "door lock" in h or "smart lock" in h:
        return "door_lock"
    if ("door" in h or "dor" in h) and "sensor" in h:
        return "door_sensor"
    if "siren" in h:
        return "siren"
    if "presence" in h:
        return "presence_sensor"
    if "motion" in h or "pir" in h:
        return "pir_sensor"
    if "water" in h or "flood" in h:
        return "flood_detector"
    if "gas" in h and "valve" in h:
        return "gas_valve"
    if "gas" in h:
        return "gas_sensor"
    if "smoke" in h:
        return "smoke_sensor"
    if re.search(r"\bac\b|\bac'?s\b|air\s*condition", h):
        return "ir_ac_tx"
    return None


def _parse_int(val: str) -> int:
    m = re.search(r"\d+", val or "")
    return int(m.group()) if m else 0


def _is_total_row(row: List[str]) -> bool:
    first_two = " ".join(_clean(c) for c in row[:2]).lower()
    return bool(re.search(r"\b(total|grand total|total all|total no)\b", first_two))


def _extract_metadata(full_text: str, data: SurveySheetData) -> None:
    m_q = re.search(r"(?:Quotation\s*#|Technical\s*Offer|Document\s*number)\s*[:\-]?\s*([A-Za-z0-9_\-/]+)", full_text, re.I)
    if m_q:
        data.quotation_number = m_q.group(1).strip()
    m_d = re.search(r"(?:Date|Issue\s*date)\s*[:\-]?\s*([0-9]{1,2}[/\-][0-9]{1,2}[/\-][0-9]{2,4})", full_text, re.I)
    if m_d:
        data.date_str = m_d.group(1).strip()
    m_c = re.search(r"Q(?:uo|ou)ted\s*to\s*[:\-]?\s*(.+)", full_text, re.I)
    if m_c:
        val = m_c.group(1).strip().rstrip(".")
        if val:
            data.project_name = val


def _parse_spatial_survey(all_tables: List[List[List[Optional[str]]]], data: SurveySheetData) -> None:
    """Format 4: Spatial Survey Sheet (# | Floor | Room Type | Devices | Total/Floor)."""
    data.format_name = "Spatial Survey Sheet"
    floors_map: Dict[str, SurveyFloor] = {}
    cur_fk, cur_fl = "ground", "Ground Floor"

    for table in all_tables:
        if not table:
            continue
        hdr = [_clean(c).lower() for c in table[0]]
        col_floor = next((i for i, h in enumerate(hdr) if "floor" in h), 1)
        col_room = next((i for i, h in enumerate(hdr) if "room" in h or "area" in h), 2)
        col_dev = next((i for i, h in enumerate(hdr) if "device" in h), 3)

        for raw_row in table[1:]:
            row = [str(c or "") for c in raw_row]
            if len(row) <= col_dev:
                continue
            fl_raw = _clean(row[col_floor])
            if fl_raw:
                fk, fl = normalize_floor_identity(fl_raw)
                if fk:
                    cur_fk, cur_fl = fk, fl

            room_name = _clean(row[col_room])
            dev_cell = row[col_dev].strip()
            if not room_name or not dev_cell:
                continue

            # Split numbered device lines: "1- Curtain KNX\n2- Air Conditioner (AC) x2\n3- Water sensor\n(Wireless)"
            chunks = re.split(r"(?:^|\n)\s*\d+\s*[-.)]\s*", dev_cell)
            devices: Dict[str, int] = {}
            lighting = 0
            for ch in chunks:
                item_txt = _clean(ch)
                if not item_txt:
                    continue
                qty = 1
                m_x = re.search(r"\bx\s*(\d+)\b", item_txt, re.I)
                if m_x:
                    qty = int(m_x.group(1))
                    item_txt = re.sub(r"\bx\s*\d+\b", "", item_txt, flags=re.I).strip()
                skey = map_survey_column_to_symbol(item_txt)
                if skey == "__lighting__":
                    lighting += qty
                elif skey:
                    devices[skey] = devices.get(skey, 0) + qty

            fl_obj = floors_map.setdefault(cur_fk, SurveyFloor(floor_key=cur_fk, floor_label=cur_fl))
            fl_obj.rooms.append(
                SurveyRoomEntry(
                    entry_id=new_id("sr"),
                    floor_key=cur_fk,
                    floor_label=cur_fl,
                    room_name=room_name,
                    room_category=classify_survey_room_category(room_name),
                    lighting_lines=lighting,
                    devices=devices,
                )
            )

    data.floors = list(floors_map.values())


def _parse_matrix_survey(all_tables: List[List[List[Optional[str]]]], data: SurveySheetData) -> None:
    """Formats 1, 2, 3: Single-floor, Merged-Floor-Column, and Stacked-Floor matrix sheets."""
    rows: List[List[str]] = []
    for table in all_tables:
        for raw_row in table:
            if not raw_row:
                continue
            r = [str(c or "").strip() for c in raw_row]
            if any(r):
                rows.append(r)

    if not rows:
        return

    # Find first header row containing "Area"
    hdr_idx = -1
    for i, r in enumerate(rows):
        c0 = _clean(r[0]).lower()
        c1 = _clean(r[1]).lower() if len(r) > 1 else ""
        if c0 == "area" or c1 == "area":
            hdr_idx = i
            break
    if hdr_idx < 0:
        return

    header = rows[hdr_idx]
    # Detect whether there is a dedicated Floor column at col 0 (e.g. ['Area', '', 'Lighting', ...] where col 1 holds rooms!)
    has_left_floor_col = False
    if len(header) >= 3 and _clean(header[0]).lower() == "area" and _clean(header[1]) == "":
        has_left_floor_col = True
    elif len(header) >= 3 and _clean(header[1]).lower() == "area":
        has_left_floor_col = True

    def _build_col_map(hdr_row: List[str], start_col: int) -> Dict[int, str]:
        cmap: Dict[int, str] = {}
        for ci in range(start_col, len(hdr_row)):
            skey = map_survey_column_to_symbol(hdr_row[ci])
            if skey:
                cmap[ci] = skey
        return cmap

    if has_left_floor_col:
        # Format 2 (#3574 & 4070): Col 0 has merged/fragmented floor text, Col 1 has room name, Col 2+ has devices.
        # Floor blocks are cleanly delimited by "Total No." rows!
        data.format_name = "Multi-Floor Matrix Survey"
        col_map = _build_col_map(header, 2)

        blocks: List[List[List[str]]] = []
        cur_block: List[List[str]] = []
        for r in rows[hdr_idx + 1:]:
            first_two = " ".join(_clean(c) for c in r[:2]).lower()
            if "grand total" in first_two or "total all" in first_two:
                if cur_block:
                    blocks.append(cur_block)
                    cur_block = []
                continue
            if _is_total_row(r):
                if cur_block:
                    blocks.append(cur_block)
                    cur_block = []
                continue
            cur_block.append(r)
        if cur_block:
            blocks.append(cur_block)

        fallback_order = [("ground", "Ground Floor"), ("first", "First Floor"), ("roof", "Roof Floor"), ("landscape", "Landscape")]
        floors_out: List[SurveyFloor] = []
        for b_idx, blk in enumerate(blocks):
            # Combine ALL col-0 fragments inside this floor block (reassembles 'g ro u n d Flo o r' cleanly!)
            col0_joined = " ".join(_clean(r[0]) for r in blk if r and _clean(r[0]))
            fk, fl = normalize_floor_identity(col0_joined)
            if not fk:
                fk, fl = fallback_order[min(b_idx, len(fallback_order) - 1)]

            sf = SurveyFloor(floor_key=fk, floor_label=fl)
            for r in blk:
                room_name = _clean(r[1]) if len(r) > 1 else ""
                if not room_name:
                    continue
                devices: Dict[str, int] = {}
                lighting = 0
                for ci, skey in col_map.items():
                    if ci < len(r):
                        qty = _parse_int(r[ci])
                        if qty > 0:
                            if skey == "__lighting__":
                                lighting += qty
                            else:
                                devices[skey] = devices.get(skey, 0) + qty
                sf.rooms.append(
                    SurveyRoomEntry(
                        entry_id=new_id("sr"),
                        floor_key=fk,
                        floor_label=fl,
                        room_name=room_name,
                        room_category=classify_survey_room_category(room_name),
                        lighting_lines=lighting,
                        devices=devices,
                    )
                )
            if sf.rooms:
                floors_out.append(sf)
        data.floors = floors_out
        return

    # Formats 1 & 3 (#3537 Single Floor & 3687 Stacked Floor Tables): Col 0 is Area, Col 1+ are Devices
    data.format_name = "Stacked/Single Matrix Survey"
    col_map = _build_col_map(header, 1)

    # Check if row(s) before hdr_idx name the first floor (e.g. "... | ground floor")
    cur_fk, cur_fl = "ground", "Ground Floor"
    for pre in rows[:hdr_idx]:
        fk, fl = normalize_floor_identity(" ".join(pre))
        if fk:
            cur_fk, cur_fl = fk, fl

    floors_map: Dict[str, SurveyFloor] = {}
    for r in rows[hdr_idx + 1:]:
        c0 = _clean(r[0])
        c0_low = c0.lower()
        rest_empty = all(not _clean(c) for c in r[1:])

        # New stacked floor banner row?
        if c0 and rest_empty:
            fk, fl = normalize_floor_identity(c0)
            if fk:
                cur_fk, cur_fl = fk, fl
                continue

        # Repeated header row for next floor?
        if c0_low == "area":
            col_map = _build_col_map(r, 1)
            continue

        if _is_total_row(r) or not c0:
            continue

        devices: Dict[str, int] = {}
        lighting = 0
        for ci, skey in col_map.items():
            if ci < len(r):
                qty = _parse_int(r[ci])
                if qty > 0:
                    if skey == "__lighting__":
                        lighting += qty
                    else:
                        devices[skey] = devices.get(skey, 0) + qty

        sf = floors_map.setdefault(cur_fk, SurveyFloor(floor_key=cur_fk, floor_label=cur_fl))
        sf.rooms.append(
            SurveyRoomEntry(
                entry_id=new_id("sr"),
                floor_key=cur_fk,
                floor_label=cur_fl,
                room_name=c0,
                room_category=classify_survey_room_category(c0),
                lighting_lines=lighting,
                devices=devices,
            )
        )

    data.floors = list(floors_map.values())


def parse_survey_sheet(path: str) -> SurveySheetData:
    """Parse a NexGen Survey Sheet (.pdf or .xlsx) into deterministic per-floor, per-room device counts."""
    ext = os.path.splitext(path)[1].lower()
    data = SurveySheetData(source_path=path)

    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True)
        tables = []
        for ws in wb.worksheets:
            t = [[str(ws.cell(r, c).value or "") for c in range(1, ws.max_column + 1)] for r in range(1, ws.max_row + 1)]
            tables.append(t)
        data.format_name = "Excel Survey Sheet"
        _parse_matrix_survey(tables, data)
        return data

    with pdfplumber.open(path) as pdf:
        full_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
        _extract_metadata(full_text, data)
        all_tables = []
        for p in pdf.pages:
            all_tables.extend(p.extract_tables() or [])

    if not all_tables:
        raise ValueError("No tables found in the Survey Sheet PDF.")

    # Distinguish Spatial Survey Sheet (has 'Room Type' & 'Devices' columns) vs Matrix Survey Sheets
    first_hdr = " ".join(_clean(c).lower() for c in (all_tables[0][0] or []))
    if "room type" in first_hdr and "devices" in first_hdr:
        _parse_spatial_survey(all_tables, data)
    else:
        _parse_matrix_survey(all_tables, data)

    return data
