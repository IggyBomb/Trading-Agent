#!/usr/bin/env python3
"""
Turn the analyst's spec JSON files into the colour-coded PDF trade reports.

Usage (from the repo root):
    python picks_report/render_report.py                    # every *_spec.json in today's folder
    python picks_report/render_report.py --date 2026-12-04  # another day's folder
    python picks_report/render_report.py path/to/X_spec.json

Each spec is checked first (validate_spec); a bad spec is reported and skipped, the
others still render. Output: <TICKER>_trade_report_<date>.pdf next to the spec.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from report_lib import render_spec, validate_spec  # noqa: E402

OUT_ROOT = HERE.parent / "data" / "picks daily report"


def pdf_name(spec_path, spec):
    safe = spec["ticker"].split(".")[0].replace("^", "")
    return spec_path.parent / f"{safe}_trade_report_{spec['report_date']}.pdf"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("specs", nargs="*")
    ap.add_argument("--date", default=date.today().isoformat())
    a = ap.parse_args(argv)
    paths = [Path(p) for p in a.specs] or sorted((OUT_ROOT / a.date).glob("*_spec.json"))
    if not paths:
        print(f"No spec files in {OUT_ROOT / a.date}")
        return 1
    bad = 0
    for p in paths:
        spec = json.loads(p.read_text(encoding="utf-8"))
        errs = validate_spec(spec)
        if errs:
            bad += 1
            print(f"SKIPPED {p.name}:\n  " + "\n  ".join(errs))
            continue
        out = pdf_name(p, spec)
        render_spec(spec, str(out))
        pages = ""
        try:
            import pypdfium2 as pdfium
            pages = f" ({len(pdfium.PdfDocument(str(out)))} pages)"
        except Exception:
            pass
        print(f"OK {out}{pages}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
