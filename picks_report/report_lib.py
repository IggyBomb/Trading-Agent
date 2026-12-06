"""Colour-coded trade report: banner, 1 buy snapshot, 2 trade type + what happened, 3 current handling.

Layout only. The picks-report analyst writes a spec JSON (see SPEC_EXAMPLE in render_report.py)
and render_spec() turns it into the PDF, always in the same order.
"""
import json
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, CondPageBreak
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.fonts import addMapping

pdfmetrics.registerFont(TTFont("Arial", "C:/Windows/Fonts/arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", "C:/Windows/Fonts/arialbd.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", "C:/Windows/Fonts/ariali.ttf"))
pdfmetrics.registerFont(TTFont("Sym", "C:/Windows/Fonts/seguisym.ttf"))
addMapping("Arial", 0, 0, "Arial"); addMapping("Arial", 1, 0, "Arial-Bold"); addMapping("Arial", 0, 1, "Arial-Italic")

NAVY = colors.HexColor("#1F3A5F"); GREY = colors.HexColor("#F2F4F7"); LINE = colors.HexColor("#C9D1DC")
STRONG = {"GREEN": colors.HexColor("#1E8E3E"), "YELLOW": colors.HexColor("#E8A100"), "RED": colors.HexColor("#C5221F"),
          "GREY": colors.HexColor("#6B7280")}
LIGHT = {"GREEN": colors.HexColor("#E6F4EA"), "YELLOW": colors.HexColor("#FEF7E0"), "RED": colors.HexColor("#FCE8E6"),
         "GREY": colors.HexColor("#F2F4F7")}

ss = getSampleStyleSheet()
base = ParagraphStyle("b", parent=ss["Normal"], fontName="Arial", fontSize=9.5, leading=13.5)
small = ParagraphStyle("s", parent=base, fontSize=8.5, leading=11.5)
h1 = ParagraphStyle("h1", parent=base, fontName="Arial-Bold", fontSize=19, leading=23, textColor=NAVY, spaceAfter=2)
sub = ParagraphStyle("sub", parent=base, fontSize=9.5, textColor=colors.HexColor("#555555"), spaceAfter=8)
h2 = ParagraphStyle("h2", parent=base, fontName="Arial-Bold", fontSize=13, leading=17, textColor=colors.white)
h3 = ParagraphStyle("h3", parent=base, fontName="Arial-Bold", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=3, keepWithNext=1)
bul = ParagraphStyle("bul", parent=base, leftIndent=12, bulletIndent=2)
cell = ParagraphStyle("c", parent=base, fontSize=8.5, leading=10.5)
cellb = ParagraphStyle("cb", parent=cell, fontName="Arial-Bold")
chip = ParagraphStyle("chip", parent=cell, fontName="Arial-Bold", textColor=colors.white, alignment=1)
banner_big = ParagraphStyle("bb", parent=base, fontName="Arial-Bold", fontSize=20, leading=24, textColor=colors.white)
banner_txt = ParagraphStyle("bt", parent=base, fontSize=10, leading=14, textColor=colors.white)

def fx(t): return t.replace("S&P", "S&amp;P").replace("S&amp;amp;P", "S&amp;P").replace("⚠", '<font name="Sym">⚠</font>')
def P(t, s=base): return Paragraph(fx(t), s)
def B(t): return Paragraph(fx(t), bul, bulletText="•")

def banner(color, label, lines):
    t = Table([[P(label, banner_big)]] + [[P(x, banner_txt)] for x in lines], colWidths=[174*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), STRONG[color]),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, 0), 8), ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
                           ("TOPPADDING", (0, 1), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -2), 1)]))
    return t

def legend():
    rows = [[P("GREEN", chip), P("Calm trade - no big run-up, rules say let it run", cell),
             P("YELLOW", chip), P("Stretched or late-tailwind trade - manage tightly", cell),
             P("RED", chip), P("⚠ HIGH RISK - stretched + rated cheap; strictest handling", cell)]]
    t = Table(rows, colWidths=[15*mm, 43*mm, 15*mm, 43*mm, 15*mm, 43*mm])
    st = [("BACKGROUND", (0, 0), (0, 0), STRONG["GREEN"]), ("BACKGROUND", (2, 0), (2, 0), STRONG["YELLOW"]),
          ("BACKGROUND", (4, 0), (4, 0), STRONG["RED"]), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("BOX", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    t.setStyle(TableStyle(st)); return t

def section(color, title):
    t = Table([[P(color, chip), P(title, h2)]], colWidths=[18*mm, 156*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), STRONG[color]), ("BACKGROUND", (1, 0), (1, 0), NAVY),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 6)]))
    return t

def kv(rows, widths=(48, 126)):
    data = [[P(a, cellb), P(b, cell)] for a, b in rows]
    t = Table(data, colWidths=[w*mm for w in widths])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (0, -1), GREY), ("LEFTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return t

def rules(rows, header=("Rule / check", "This stock", "What our rule says")):
    """rows: (color, check, stock-specific fact, rule text) -> table with a colour chip per row."""
    data = [[P("", cellb), P(header[0], cellb), P(header[1], cellb), P(header[2], cellb)]]
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("BACKGROUND", (0, 0), (-1, 0), GREY), ("LEFTPADDING", (0, 0), (-1, -1), 4),
          ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    for i, (col, a, b, c) in enumerate(rows, start=1):
        data.append([P(col, chip), P(a, cellb), P(b, cell), P(c, cell)])
        st += [("BACKGROUND", (0, i), (0, i), STRONG[col]), ("BACKGROUND", (1, i), (-1, i), LIGHT[col])]
    t = Table(data, colWidths=[17*mm, 38*mm, 62*mm, 57*mm], repeatRows=1)
    t.setStyle(TableStyle(st)); return t

def timeline(rows):
    """rows: [colour, date, what happened, rule signal] or, with a level,
    [colour, date, what happened, close vs level, rule signal]."""
    five = len(rows[0]) == 5
    head = ["", "Date", "What happened"] + (["Close vs level"] if five else []) + ["Rule signal"]
    data = [[P(h, cellb) for h in head]]
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("BACKGROUND", (0, 0), (-1, 0), GREY), ("LEFTPADDING", (0, 0), (-1, -1), 4),
          ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    for i, r in enumerate(rows, start=1):
        col = r[0]
        cells = [P(col, chip), P(r[1], cellb), P(r[2], cell)]
        if five:
            cells.append(P(f"<b>{r[3]}</b>", cell))
        cells.append(P(r[-1], cell))
        data.append(cells)
        st += [("BACKGROUND", (0, i), (0, i), STRONG[col]), ("BACKGROUND", (1, i), (-1, i), LIGHT[col])]
    widths = [17, 24, 62, 22, 49] if five else [17, 26, 70, 61]
    t = Table(data, colWidths=[w*mm for w in widths], repeatRows=1)
    t.setStyle(TableStyle(st)); return t

def levels(rows):
    """Key levels box, two levels per line: [level name, price (EUR), latest close vs this level]."""
    kh = ParagraphStyle("kh", parent=cellb, textColor=colors.white)
    tiny = ParagraphStyle("kt", parent=cell, fontSize=8, leading=10)
    head = [P("Key level", kh), P("Price", kh), P("Latest close vs it", kh)]
    data = [head + head]
    cells = [[P(a, cellb), P(b, tiny), P(c, tiny)] for a, b, c in rows]
    if len(cells) % 2:
        cells.append([P("", cell)] * 3)
    half = len(cells) // 2
    data += [cells[k] + cells[k + half] for k in range(half)]
    t = Table(data, colWidths=[w*mm for w in (24, 30, 33, 24, 30, 33)])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("BACKGROUND", (0, 1), (0, -1), GREY),
                           ("BACKGROUND", (3, 1), (3, -1), GREY), ("LINEBEFORE", (3, 0), (3, -1), 1.2, NAVY),
                           ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return t

def trend(rows, head=("", "1 day", "5 days", "20 days", "50 days")):
    """Sector trend grid: [name, [colour, text] x 4]; each period cell is coloured on its own."""
    data = [[P(h, cellb) for h in head]]
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("BACKGROUND", (0, 0), (-1, 0), GREY), ("BACKGROUND", (0, 1), (0, -1), GREY),
          ("LEFTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    for i, r in enumerate(rows, start=1):
        data.append([P(r[0], cellb)] + [P(c[1], cell) for c in r[1:]])
        for j, c in enumerate(r[1:], start=1):
            st += [("BACKGROUND", (j, i), (j, i), LIGHT[c[0]]), ("LINEBEFORE", (j, i), (j, i), 3, STRONG[c[0]])]
    t = Table(data, colWidths=[w*mm for w in (46, 32, 32, 32, 32)], repeatRows=1)
    t.setStyle(TableStyle(st)); return t

def callout(color, head, lines):
    t = Table([[[P(f"<b>{head}</b>", base), Spacer(1, 2)] + [B(x) for x in lines]]], colWidths=[174*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), LIGHT[color]), ("LINEBEFORE", (0, 0), (0, -1), 4, STRONG[color]),
                           ("BOX", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t

def keep_next(flows):
    for f in flows:
        f.keepWithNext = True
    return flows

def build(out, title, sections):
    story = []
    for item in sections:
        kind = item[0]
        if kind == "title": story += [P(item[1], h1), P(item[2], sub)]
        elif kind == "banner": story.append(banner(item[1], item[2], item[3]))
        elif kind == "legend": story += [Spacer(1, 4), legend()]
        # a heading never ends a page: new page if less than ~35 mm is left; tables may still split
        elif kind == "section": story += [CondPageBreak(60*mm), Spacer(1, 10), section(item[1], item[2]), Spacer(1, 4)]
        elif kind == "h3": story += [CondPageBreak(30*mm), P(item[1], h3)]
        elif kind == "kv": story.append(kv(item[1]))
        elif kind == "rules": story.append(rules(item[1]))
        elif kind == "timeline": story.append(timeline(item[1]))
        elif kind == "levels": story += [Spacer(1, 6), levels(item[1])]
        elif kind == "trend": story.append(trend(item[1]))
        elif kind == "callout": story += [Spacer(1, 5), callout(item[1], item[2], item[3])]
        elif kind == "p": story.append(P(item[1]))
        elif kind == "small": story += [Spacer(1, 3), P(item[1], small)]
    def foot(c, d):
        c.saveState(); c.setFont("Arial", 7.5); c.setFillColor(colors.HexColor("#777777"))
        c.drawString(18*mm, 10*mm, f"{title} - research notes based on our tested rules, not personal financial advice")
        c.drawRightString(192*mm, 10*mm, f"Page {d.page}"); c.restoreState()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm, topMargin=12*mm, bottomMargin=15*mm,
                      title=title, author="Trading Agent").build(story, onFirstPage=foot, onLaterPages=foot)
    return out


# ---------------------------------------------------------------- spec -> PDF
COLOURS = ("GREEN", "YELLOW", "RED", "GREY")


def _rows4(rows, where, errs, sizes=(4,)):
    for i, r in enumerate(rows or []):
        if not isinstance(r, (list, tuple)) or len(r) not in sizes:
            errs.append(f"{where}[{i}]: need {' or '.join(str(n) for n in sizes)} items, colour first")
        elif r[0] not in COLOURS:
            errs.append(f"{where}[{i}]: colour '{r[0]}' not in {COLOURS}")


def validate_spec(s):
    """List of problems (empty = ok). Keeps every report in the same shape."""
    errs = []
    for k in ("ticker", "report_date", "title", "subtitle", "banner", "section1", "section2", "section3"):
        if k not in s:
            errs.append(f"missing '{k}'")
    if errs:
        return errs
    b, s1, s2, s3 = s["banner"], s["section1"], s["section2"], s["section3"]
    for name, part in (("banner", b), ("section1", s1), ("section2", s2), ("section3", s3)):
        if part.get("color") not in COLOURS:
            errs.append(f"{name}.color must be one of {COLOURS}")
    if not b.get("label") or not b.get("lines"):
        errs.append("banner needs 'label' and 'lines'")
    if not str(b.get("label", "")).startswith(b.get("color", "?")):
        errs.append("banner.label must start with its colour word, e.g. 'YELLOW  -  ...'")
    if s1.get("color") != b.get("color") or s2.get("color") != b.get("color"):
        errs.append("section1 and section2 colour = banner colour (how the trade was bought)")
    for name, part, n in (("section1", s1, "1."), ("section2", s2, "2."), ("section3", s3, "3.")):
        if not str(part.get("title", "")).startswith(n):
            errs.append(f"{name}.title must start with '{n}'")
    if not s1.get("rows"):
        errs.append("section1.rows (snapshot key/value rows) is empty")
    for i, r in enumerate(s1.get("rows", [])):
        if not isinstance(r, (list, tuple)) or len(r) != 2:
            errs.append(f"section1.rows[{i}]: need [label, text]")
    _rows4(s2.get("rules_at_buy"), "section2.rules_at_buy", errs)
    _rows4(s2.get("timeline"), "section2.timeline", errs, sizes=(4, 5))
    if len({len(r) for r in s2.get("timeline") or []}) > 1:
        errs.append("section2.timeline: every row needs the same number of items")
    kl = (s.get("key_levels") or {}).get("rows")
    if not kl:
        errs.append("key_levels.rows is missing: list the level, deep break, entry, stop, target, latest close")
    for i, r in enumerate(kl or []):
        if not isinstance(r, (list, tuple)) or len(r) != 3:
            errs.append(f"key_levels.rows[{i}]: need [level name, price, latest close vs this level]")
    _rows4(s3.get("rules_now"), "section3.rules_now", errs)
    labels = [r[1] for r in s3.get("rules_now") or [] if isinstance(r, (list, tuple)) and len(r) > 1]
    for need in ("Stock and sector today", "Macro now"):
        if need not in labels:
            errs.append(f"section3.rules_now needs a '{need}' row (from facts.sector_trend)")
    for name, part, key in (("section2", s2, "recommendation_at_buy"), ("section3", s3, "recommendation_now")):
        rec = part.get(key) or {}
        if rec.get("color") not in COLOURS or not rec.get("lines"):
            errs.append(f"{name}.{key} needs 'color' and 'lines'")
    mt = s.get("macro_trend")  # required since 2026-12-05: sector trend section (1 / 5 / 20 / 50 days)
    if not mt:
        errs.append("macro_trend is missing: copy facts.sector_trend into the 'Macro - sector trend' section")
    else:
        if mt.get("color") not in COLOURS or not mt.get("title") or not mt.get("rows"):
            errs.append("macro_trend needs 'color', 'title' and 'rows'")
        for i, r in enumerate(mt.get("rows") or []):
            if (not isinstance(r, (list, tuple)) or len(r) != 5
                    or any(not isinstance(c, (list, tuple)) or len(c) != 2 or c[0] not in COLOURS for c in r[1:])):
                errs.append(f"macro_trend.rows[{i}]: need [name, [colour, text] x 4]")
    if not s2.get("rules_at_buy") or not s2.get("timeline") or not s3.get("rules_now"):
        errs.append("rules_at_buy, timeline and rules_now must not be empty")
    return errs


def render_spec(spec, out):
    """Build the PDF from a validated spec dict. Raises ValueError on a bad spec."""
    errs = validate_spec(spec)
    if errs:
        raise ValueError("bad report spec:\n  " + "\n  ".join(errs))
    b, s1, s2, s3 = spec["banner"], spec["section1"], spec["section2"], spec["section3"]
    r2, r3 = s2["recommendation_at_buy"], s3["recommendation_now"]
    items = [("title", spec["title"], spec["subtitle"]),
             ("banner", b["color"], b["label"], b["lines"]),
             ("legend",),
             ("levels", spec["key_levels"]["rows"]),
             ("section", s1["color"], s1["title"]), ("kv", s1["rows"]),
             ("section", s2["color"], s2["title"]),
             ("h3", "What our rules said at the buy"), ("rules", s2["rules_at_buy"]),
             ("callout", r2["color"], r2.get("head", "Recommendation at the buy (our rules)"), r2["lines"]),
             ("h3", "What happened"), ("timeline", s2["timeline"])]
    mt = spec.get("macro_trend")
    if mt:
        items += [("section", mt["color"], mt["title"]), ("trend", mt["rows"])]
        if mt.get("lines"):
            items.append(("callout", mt["color"], mt.get("head", "What the sector trend says"), mt["lines"]))
        if mt.get("note"):
            items.append(("small", mt["note"]))
    items += [("section", s3["color"], s3["title"]), ("rules", s3["rules_now"]),
             ("callout", r3["color"], r3.get("head", "Recommendation now"), r3["lines"])]
    if s3.get("note"):
        items.append(("small", s3["note"]))
    return build(out, spec["title"], items)


def render_file(spec_path, out=None):
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    out = out or str(spec_path).replace("_spec.json", ".pdf")
    return render_spec(spec, out)
