"""Entry point for NexGen CAD Automation Mapper (standalone or launched from main app via subprocess.Popen)."""
from __future__ import annotations
import sys
import os
import argparse

# Ensure local module imports resolve when run as script or PyInstaller executable
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from PyQt6.QtWidgets import QApplication
from main_window import NexGenCadMapperWindow


def main() -> int:
    parser = argparse.ArgumentParser(description="NexGen CAD Automation Mapper")
    parser.add_argument("--theme", choices=["dark", "light"], default="dark", help="UI theme mode")
    parser.add_argument("--quote", default="", help="Optional quotation PDF to preload")
    parser.add_argument("--plan", default="", help="Optional floor plan (.dwg/.dxf/.pdf) to preload on Floor 1")
    parser.add_argument("--survey", default="", help="Optional NexGen Survey Sheet (.pdf/.xlsx) to preload")
    args, qt_args = parser.parse_known_args()

    app = QApplication([sys.argv[0]] + qt_args)
    app.setApplicationName("NexGen CAD Automation Mapper")

    win = NexGenCadMapperWindow(theme=args.theme)
    win.show()

    if args.quote and os.path.isfile(args.quote):
        from quote_parser import parse_quotation_pdf
        try:
            meta, items = parse_quotation_pdf(args.quote)
            win.quote_items = items
            if meta.project_name:
                win.txt_project.setText(meta.project_name)
            if meta.quotation_number:
                win.txt_quote_no.setText(meta.quotation_number)
            win.refresh_bom_table()
        except Exception:
            pass

    if args.plan and os.path.isfile(args.plan):
        v = win.active_view()
        if v:
            win._load_plan_into_view(v, args.plan, run_detect=True)

    if args.survey and os.path.isfile(args.survey):
        from survey_parser import parse_survey_sheet
        try:
            win.survey_data = parse_survey_sheet(args.survey)
            win.refresh_survey_ui()
        except Exception:
            pass

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
