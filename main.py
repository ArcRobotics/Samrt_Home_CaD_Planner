"""Entry point for Arc CAD Automation Mapper v2.0.0 (standalone or launched via subprocess.Popen)."""
from __future__ import annotations
import sys
import os
import argparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from PyQt6.QtWidgets import QApplication
from main_window import ArcCadMapperWindow


def main() -> int:
    parser = argparse.ArgumentParser(description="Arc CAD Automation Mapper")
    parser.add_argument("--theme", choices=["dark", "light"], default="dark", help="UI theme mode")
    parser.add_argument("--quote", default="", help="Optional quotation PDF to preload")
    parser.add_argument("--plan", default="", help="Optional floor plan (.dwg/.dxf/.pdf) to preload")
    parser.add_argument("--survey", default="", help="Optional Arc Survey Sheet (.pdf/.xlsx) to preload")
    args, qt_args = parser.parse_known_args()

    app = QApplication([sys.argv[0]] + qt_args)
    app.setApplicationName("Arc CAD Automation Mapper")

    win = ArcCadMapperWindow(theme=args.theme)
    win.show()

    if args.quote and os.path.isfile(args.quote):
        try:
            win.load_quotation_file(args.quote)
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
