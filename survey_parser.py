"""Universal Arc Survey Sheet Parser (Deterministic Mode, v2.0.0).

Supports all real Survey Sheet PDF layouts plus Excel (.xlsx):
  1) Single-Floor Matrix Table
  2) Multi-Floor Matrix Table with vertical/merged Floor column (e.g. #4166 Villa)
  3) Stacked Floor / Multi-Apartment Matrix Tables (e.g. #4041 Apt 01 + Apt 02)
  4) Spatial Survey Sheet numbered device list format

v2.0.0 Fixes:
  - Distinct indexed unit keys for multi-apartment sheets (`apartment_01`, `apartment_02`, ...)
  - Fuzzy typo handling (`totla all villa`, `first flloor`, `loppy`, `intrcom`, `bedrooom`)
  - Maps `cctv indoor`, `cctv out door`, `sound system`, and `sound system stand alone`
  - Distinguishes paired `speaker` columns: Central (`speaker`) vs. Standalone (`speaker_standalone`)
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
    """Normalize messy/fragmented floor & apartment strings into distinct (unit_key, clean_label)."""
    raw_s = raw or ""
    low = raw_s.lower()
    # Explicit indexed apartments/units MUST preserve their index (Apartment 01 vs Apartment 02!)
    m_apt = re.search(r"\b(apartment|apt|unit|flat)\s*0*(\d+)\b", low)
    if m_apt:
        num = int(m_apt.group(2))
        return (f"apartment_{num:02d}", f"Apartment {num:02d}")
    m_apt_ar = re.search(r"(?:شقة|وحدة)\s*(\d+)", raw_s)
    if m_apt_ar:
        num = int(m_apt_ar.group(1))
        return (f"apartment_{num:02d}", f"Apartment {num:02d}")

    compact = re.sub(r"[^a-z0-9\u0600-\u06FF]+", "", low)
    if not compact:
        return ("", "")
    if "basement" in compact or compact == "l1" or "l-1" in low or "بدروم" in compact:
        return ("basement", "Basement")
    if "ground" in compact or "gronud" in compact or "l0" in compact or "ارضي" in compact or "أرضي" in compact:
        return ("ground", "Ground Floor")
    if "first" in compact or "flloor" in compact and "first" in compact or "1st" in compact or "(l1)" in low or "اول" in compact or "أول" in compact:
        return ("first", "First Floor")
    if "second" in compact or "2nd" in compact or "ثاني" in compact:
        return ("second", "Second Floor")
    if "third" in compact or "3rd" in compact:
        return ("third", "Third Floor")
    if "roof" in compact or "penthouse" in compact or "(l2)" in low or "روف" in compact or "سطح" in compact:
        return ("roof", "Roof Floor")
    if "landscape" in compact or "garden" in compact or "لاندسكيب" in compact:
        return ("landscape", "Landscape")
    if "apartment" in compact or "flat" in compact or "شقة" in compact:
        return ("apartment_01", "Apartment 01")
    return ("", "")


def classify_survey_room_category(room_name: str) -> str:
    low = _clean(room_name).lower()
    if any(k in low for k in ("master bed", "master room", "m.bed", "master suite", "master bedro")):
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
    if any(k in low for k in ("corridor", "corridoor", "lobby", "loppy", "loby", "foyer", "hall", "passage", "طرقة", "ممر", "لوبي")):
        return "corridor"
    if any(k in low for k in ("office", "study", "مكتب")):
        return "office"
    if any(k in low for k in ("entrance", "entry", "مدخل")):
        return "entrance"
    if any(k in low for k in ("terrace", "trrace", "balcony", "out door", "outdoor", "seating", "sating", "pool", "lanscape", "landscape")):
        return "balcony"
    if any(k in low for k in ("stair", "سلم")):
        return "circulation"
    if any(k in low for k in ("laundry", "lundry", "storage", "store", "maid", "nanny", "service", "gym")):
        return "utility"
    return "other"


def map_survey_column_to_symbol(header: str, in_standalone_audio_ctx: bool = False) -> Optional[str]:
    """Map a survey column header or spatial list device string to a SYMBOL_CATALOG key or '__lighting__'."""
    h = re.sub(r"\s+", " ", (header or "").lower()).strip()
    if not h or h in ("area", "room", "room type", "floor", "#", "no", "no."):
        return None
    if any(k in h for k in ("light", "lighting")):
        return "__lighting__"

    # Screens (check 12, 10, 8, 4 in descending size order; handle OCR typos)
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

    # Sound System: Central vs Standalone
    if "sound system" in h and ("stand alone" in h or "standalone" in h):
        return "amp_standalone"
    if "sound system" in h:
        return "amplifier"
    if "outdoor" in h and "speaker" in h:
        return "outdoor_speaker"
    if "speaker" in h:
        if "stand alone" in h or "standalone" in h or in_standalone_audio_ctx:
            return "speaker_standalone"
        return "speaker"
    if "amplifier" in h or h == "amp":
        return "amp_standalone" if ("stand alone" in h or "standalone" in h) else "amplifier"

    # CCTV (Indoor / Outdoor / Generic)
    if "cctv" in h:
        if "out door" in h or "outdoor" in h or "bullet" in h:
            return "cctv_outdoor"
        return "cctv_indoor"

    if "access" in h or "wifi" in h or "wi-fi" in h:
        return "access_point"
    if any(k in h for k in ("intercom", "intrcom", "intercome", "door phone")):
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
    if "water" in h and "valve" in h:
        return "water_valve"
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
    """Catch standard and typo'd total rows (e.g. 'Total', 'Grand Total', 'totla all villa')."""
    first_two = " ".join(_clean(c) for c in row[:2]).lower()
    return bool(re.search(r"\b(total|totla|totoal|toatl|grand\s*total|total\s*all|totla\s*all|total\s*no)\b", first_two))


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


def _build_col_map(hdr_row: List[str], start_col: int) -> Dict[int, str]:
    """Map header columns cleanly, tracking standalone-audio context across adjacent Speaker columns."""
    cmap: Dict[int, str] = {}
    in_standalone = False
    for ci in range(start_col, len(hdr_row)):
        raw_h = _clean(hdr_row[ci]).lower()
        if "sound system" in raw_h:
            in_standalone = ("stand alone" in raw_h or "standalone" in raw_h)
        skey = map_survey_column_to_symbol(raw_h, in_standalone_audio_ctx=in_standalone)
        if skey:
            cmap[ci] = skey
    return cmap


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


def _parse_matrix_survey(
    all_tables: List[List[List[Optional[str]]]],
    data: SurveySheetData,
    page_texts: Optional[List[str]] = None,
) -> None:
    """Formats 1, 2, 3: Single-floor, Merged-Floor-Column, and Stacked-Floor/Multi-Apartment sheets."""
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
    has_left_floor_col = False
    if len(header) >= 3 and _clean(header[0]).lower() == "area" and _clean(header[1]) == "":
        has_left_floor_col = True
    elif len(header) >= 3 and _clean(header[1]).lower() == "area":
        has_left_floor_col = True

    if has_left_floor_col:
        # Format 2 (#4166): Col 0 has merged/fragmented floor text, Col 1 has room name, Col 2+ has devices.
        data.format_name = "Multi-Floor Matrix Survey"
        col_map = _build_col_map(header, 2)

        blocks: List[List[List[str]]] = []
        cur_block: List[List[str]] = []
        for r in rows[hdr_idx + 1:]:
            first_two = " ".join(_clean(c) for c in r[:2]).lower()
            if "grand total" in first_two or "total all" in first_two or "totla all" in first_two:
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

        fallback_order = [
            ("ground", "Ground Floor"),
            ("first", "First Floor"),
            ("roof", "Roof Floor"),
            ("landscape", "Landscape"),
        ]
        floors_out: List[SurveyFloor] = []
        for b_idx, blk in enumerate(blocks):
            col0_joined = " ".join(_clean(r[0]) for r in blk if r and _clean(r[0]))
            fk, fl = normalize_floor_identity(col0_joined)
            if not fk:
                fk, fl = fallback_order[min(b_idx, len(fallback_order) - 1)]

            sf = SurveyFloor(floor_key=fk, floor_label=fl)
            for r in blk:
                room_name = _clean(r[1]) if len(r) > 1 else ""
                if not room_name or _is_total_row([room_name]):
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

    # Formats 1 & 3 (Single-Floor OR Multi-Apartment stacked tables where banner may sit OUTSIDE pdfplumber tables!)
    # Check full page text for explicit unit banners like "Apartment 01", "Apartment 02"
    banner_matches: List[Tuple[str, str]] = []
    if page_texts:
        full_joined = "\n".join(page_texts)
        for m in re.finditer(r"(?m)^\s*(Apartment|Apt|Unit)\s*0*(\d+)\s*$", full_joined, re.I):
            num = int(m.group(2))
            tup = (f"apartment_{num:02d}", f"Apartment {num:02d}")
            if tup not in banner_matches:
                banner_matches.append(tup)

    col_map = _build_col_map(header, 1)
    # Track blocks delimited by repeated headers or Total rows when multiple external banners exist
    blocks_by_hdr: List[Tuple[str, str, List[List[str]]]] = []
    cur_fk, cur_fl = "ground", "Ground Floor"
    if banner_matches:
        cur_fk, cur_fl = banner_matches[0]
    else:
        for pre in rows[:hdr_idx]:
            fk, fl = normalize_floor_identity(" ".join(pre))
            if fk:
                cur_fk, cur_fl = fk, fl

    block_idx = 0
    cur_rows: List[List[str]] = []
    saw_total_in_block = False

    def _flush_block() -> None:
        nonlocal cur_rows, saw_total_in_block
        if cur_rows:
            blocks_by_hdr.append((cur_fk, cur_fl, cur_rows))
            cur_rows = []
            saw_total_in_block = False

    for r in rows[hdr_idx + 1:]:
        c0 = _clean(r[0])
        c0_low = c0.lower()
        rest_empty = all(not _clean(c) for c in r[1:])

        # Explicit stacked banner row inside table
        if c0 and rest_empty:
            fk, fl = normalize_floor_identity(c0)
            if fk:
                _flush_block()
                cur_fk, cur_fl = fk, fl
                continue

        # Repeated header row (e.g. Apartment 02 table header or page-break repeat)
        if c0_low == "area":
            col_map = _build_col_map(r, 1)
            # Only advance to next external unit banner if the previous block ENDED with a Total row
            if saw_total_in_block and cur_rows:
                _flush_block()
                block_idx += 1
                if block_idx < len(banner_matches):
                    cur_fk, cur_fl = banner_matches[block_idx]
            continue

        if _is_total_row(r):
            saw_total_in_block = True
            continue
        if not c0:
            continue

        cur_rows.append(r)

    _flush_block()

    data.format_name = "Multi-Unit Matrix Survey" if len(blocks_by_hdr) > 1 else "Stacked/Single Matrix Survey"
    floors_map: Dict[str, SurveyFloor] = {}
    for fk, fl, blk_rows in blocks_by_hdr:
        sf = floors_map.setdefault(fk, SurveyFloor(floor_key=fk, floor_label=fl))
        for r in blk_rows:
            c0 = _clean(r[0])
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
                    room_name=c0,
                    room_category=classify_survey_room_category(c0),
                    lighting_lines=lighting,
                    devices=devices,
                )
            )

    data.floors = list(floors_map.values())


def parse_survey_sheet(path: str) -> SurveySheetData:
    """Parse an Arc Survey Sheet (.pdf or .xlsx) into deterministic per-unit/floor, per-room device counts."""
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

    page_texts: List[str] = []
    with pdfplumber.open(path) as pdf:
        all_tables = []
        for p in pdf.pages:
            page_texts.append(p.extract_text() or "")
            all_tables.extend(p.extract_tables() or [])
        _extract_metadata("\n".join(page_texts), data)

    if not all_tables:
        raise ValueError("No tables found in the Survey Sheet PDF.")

    first_hdr = " ".join(_clean(c).lower() for c in (all_tables[0][0] or []))
    if "room type" in first_hdr and "devices" in first_hdr:
        _parse_spatial_survey(all_tables, data)
    else:
        _parse_matrix_survey(all_tables, data, page_texts=page_texts)

    return data
