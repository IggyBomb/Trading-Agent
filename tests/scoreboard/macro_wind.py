#!/usr/bin/env python3
"""
macro_wind.py -- the MACRO SECTOR STANCE of a stock on a given day. Added 2026-12-15.

Used by the scoreboard (tests/scoreboard/scoreboard.py) to split every test's results by what
that day's macro report said about the stock's sector:
  TAILWIND / NEUTRAL / HEADWIND   the sector is named in that list of the report's
                                  "Macro Bias" box
  NOT LISTED                      the report does not name the sector
  MIXED                           the same keyword sits in two lists (rare)

How it works (fixed on 2026-12-15, keyword matching, so it is approximate):
  - each data/daily_macro_report/macro_report_<date>.md is read; the text of the "Macro Bias"
    box is split into its Tailwind / Neutral / Headwind parts
  - the stock's sector (and industry, region) gives an ordered keyword list, most specific
    first: semis vs software vs other tech; EU banks vs US banks vs other financials; defence
    and builders inside industrials; homebuilders inside consumer cyclical
  - the first keyword found decides the stance
First look (2026-12-15, pool 9 Oct - 14 Dec): 89% of TAILWIND rows were already stretched;
CALM names in NOT LISTED sectors did best (+2.80 vs S&P, both halves positive).
"""
import glob
import re
from pathlib import Path

EU_SUFFIX = (".MI", ".DE", ".PA", ".AS", ".MC", ".BR", ".LS", ".HE", ".VI", ".IR", ".L",
             ".SW", ".CO", ".ST", ".OL")
WINDS = ("TAILWIND", "NEUTRAL", "HEADWIND")


def parse_box(text):
    """Text of a macro report -> {'tailwind': str, 'neutral': str, 'headwind': str} (lower case),
    or None when the report has no Macro Bias box."""
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if "Macro Bias" in l), None)
    if start is None:
        return None
    box = []
    for l in lines[start:start + 40]:
        s = l.strip()
        if box and (s.startswith("├") or s.startswith("└")):
            break
        box.append(l.replace("│", " ").replace("Macro Bias", " "))
    t = " ".join(x.strip() for x in box)
    t = re.sub(r"-\s+", "-", t).lower()          # re-join words broken over two lines
    out = {}
    for m in re.finditer(r"(tailwind|neutral|headwind)\s*[—–-]\s*(.*?)(?=(?:tailwind|neutral|headwind)\s*[—–-]|$)", t):
        out[m.group(1)] = out.get(m.group(1), "") + " " + m.group(2)
    return out or None


def load_reports(folder):
    """{date: parsed box} for every macro report in folder."""
    out = {}
    for f in sorted(glob.glob(str(Path(folder) / "macro_report_*.md"))):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", f)
        b = parse_box(Path(f).read_text(encoding="utf-8")) if m else None
        if b:
            out[m.group(1)] = b
    return out


def keywords(sector, industry, region):
    """Ordered keyword list for a stock: most specific first."""
    ind = (industry or "").lower()
    if sector == "Technology":
        if "semiconductor" in ind:
            return ["semis", "semiconductor", "semi-cap", "memory", "ai hardware", "smh", "tech broadly", "technology"]
        if "software" in ind:
            return ["software", "igv", "tech broadly", "technology"]
        return ["ai hardware", "optics", "hardware", "tech broadly", "technology", "xlk"]
    if sector == "Financial Services":
        if "bank" in ind:
            return (["eu banks", "italian banks", "banks"] if region == "EU"
                    else ["regional banks", "financials (us)", "banks", "financials"])
        return ["financials ex-banks", "financials (us)", "financials", "xlf"]
    if sector == "Industrials":
        if "aerospace" in ind or "defense" in ind:
            return ["aero/defense", "defense", "defence", "aerospace", "industrials"]
        if "engineering" in ind or "construction" in ind:
            return ["dc builders", "builders", "industrials", "xli"]
        return ["industrials", "xli"]
    if sector == "Consumer Cyclical":
        if "residential" in ind:
            return ["homebuilders", "home-builders", "consumer disc", "discretionary"]
        return ["consumer disc", "discretionary", "xly"]
    return {
        "Healthcare": ["healthcare", "health care", "xlv", "pharma"],
        "Consumer Defensive": ["staples", "xlp"],
        "Utilities": ["utilities", "xlu", "rate-sensitive"],
        "Real Estate": ["reit", "real estate", "xlre", "rate-sensitive"],
        "Energy": ["energy", "xle", "o&g", "crude-linked"],
        "Communication Services": ["comm. svcs", "comm svcs", "communication", "xlc"],
        "Basic Materials": ["materials", "metals", "xlb"],
    }.get(sector, [])


def stance(box, kws):
    """Parsed box + keyword list -> TAILWIND / NEUTRAL / HEADWIND / MIXED / NOT LISTED."""
    for k in kws:
        hits = [w for w, txt in box.items() if k in txt]
        if len(hits) == 1:
            return hits[0].upper()
        if len(hits) > 1:
            return "MIXED"
    return "NOT LISTED"


def report_for(dates, day, same_day=True):
    """Latest report date on (same_day) or strictly before `day`; dates sorted ascending."""
    ok = [d for d in dates if (d <= day if same_day else d < day)]
    return ok[-1] if ok else None
