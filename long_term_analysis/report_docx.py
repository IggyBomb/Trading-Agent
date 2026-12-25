"""Reusable python-docx builder for long-term Deep-Dive reports (Equity.ie styling per long-term-analyst.md).

Usage (see mpt_report_2026-11-22.py):
    from report_docx import Report
    r = Report(ticker="MPT", company="Medical Properties Trust", date="22 Nov 2026")
    r.cover(meta=..., flag="RED", grade=None, verdict_line=..., dcf_line=..., warnings=[...], risks=[...])
    r.toc(); r.h1("0. Recent Context"); r.p("text"); r.table(["A","B"], [[1,2]]); r.save(path)
Then run:  python3 fix_docx_toc.py <path>
"""
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Inches, RGBColor

GREEN_D, GREEN_M, GREY_G, GREY_F = "33503F", "4F6E5C", "8A9690", "D7DBD5"
CREAM, BAND, GOLD, RED = "D8D9CE", "EFF0EA", "A89870", "C62828"
FLAGS = {"GREEN": ("2E7D32", "E8F5E9", "FFFFFF"), "GREEN-STRONG": ("1B5E20", "E8F5E9", "FFFFFF"),
         "GREEN-MODERATE": ("2E7D32", "F1F8E9", "FFFFFF"), "GREEN-WEAK": ("689F38", "F9FBE7", "FFFFFF"),
         "YELLOW": ("F9A825", "FFF8E1", "333333"), "RED": ("C62828", "FFEBEE", "FFFFFF")}
DISCLAIMER = ("Personal analysis for research purposes only - not financial advice. DCF and NAV values are "
              "illustrative scenario modelling, not price targets.")

# OOXML child order (Word rejects out-of-order children)
ORDER = {
    qn("w:tblPr"): ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
                    "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar",
                    "tblLook"],
    qn("w:tcPr"): ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar",
                   "textDirection", "tcFitText", "vAlign", "hideMark"],
    qn("w:pPr"): ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
                  "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
                  "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
                  "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
                  "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
                  "sectPr", "pPrChange"],
}


def _el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(f"w:{k}"), str(v))
    return e


def _shade(tcpr_or_ppr, fill):
    for old in tcpr_or_ppr.findall(qn("w:shd")):
        tcpr_or_ppr.remove(old)
    tcpr_or_ppr.append(_el("w:shd", val="clear", color="auto", fill=fill))


def _borders(parent, tag, spec):
    b = parent.find(qn(tag))
    if b is None:
        b = OxmlElement(tag); parent.append(b)
    for side, (val, sz, color) in spec.items():
        old = b.find(qn(f"w:{side}"))
        if old is not None:
            b.remove(old)
        b.append(_el(f"w:{side}", val=val, sz=sz, space=0, color=color))
    return b


def normalise(root):
    for parent_tag, order in ORDER.items():
        for parent in root.iter(parent_tag):
            kids = list(parent)
            rank = {qn(f"w:{n}"): i for i, n in enumerate(order)}
            kids.sort(key=lambda k: rank.get(k.tag, len(order)))
            for k in kids:
                parent.remove(k)
            for k in kids:
                parent.append(k)
    # border children order inside tblBorders/tcBorders/pBdr
    for tag, order in [(qn("w:tblBorders"), ["top", "left", "start", "bottom", "right", "end", "insideH", "insideV"]),
                       (qn("w:tcBorders"), ["top", "left", "start", "bottom", "right", "end", "insideH", "insideV",
                                            "tl2br", "tr2bl"]),
                       (qn("w:pBdr"), ["top", "left", "bottom", "right", "between", "bar"])]:
        for parent in root.iter(tag):
            kids = list(parent); rank = {qn(f"w:{n}"): i for i, n in enumerate(order)}
            kids.sort(key=lambda k: rank.get(k.tag, 99))
            for k in kids:
                parent.remove(k)
            for k in kids:
                parent.append(k)


class Report:
    def __init__(self, ticker, company, date):
        self.ticker, self.company, self.date = ticker, company, date
        self.d = Document()
        st = self.d.styles
        st["Normal"].font.name = "Calibri"; st["Normal"].font.size = Pt(10)
        st["Normal"].paragraph_format.space_after = Pt(4)
        for name, size, color in [("Heading 1", 15, GREEN_D), ("Heading 2", 12, GREEN_M), ("Heading 3", 10.5, GREEN_M)]:
            s = st[name]; s.font.name = "Cambria"; s.font.size = Pt(size); s.font.bold = True
            s.font.color.rgb = RGBColor.from_string(color)
            rpr = s.element.get_or_add_rPr(); rf = rpr.find(qn("w:rFonts"))
            if rf is None:
                rf = OxmlElement("w:rFonts"); rpr.append(rf)
            for a in ("ascii", "hAnsi", "eastAsia", "cs"):
                rf.set(qn(f"w:{a}"), "Cambria")
            s.paragraph_format.space_before = Pt(10 if name == "Heading 1" else 8)
            s.paragraph_format.space_after = Pt(4)
        h1ppr = st["Heading 1"].element.get_or_add_pPr()
        _borders(h1ppr, "w:pBdr", {"bottom": ("single", 6, GREEN_D)})
        h1ppr.find(qn("w:pBdr")).find(qn("w:bottom")).set(qn("w:space"), "4")
        for name in ("List Bullet",):
            st[name].font.name = "Calibri"; st[name].font.size = Pt(10)
        sec = self.d.sections[0]
        for m in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(sec, m, Inches(1))
        sec.different_first_page_header_footer = True
        self._header_footer(sec)
        self._first_h1 = True

    # ---------- running elements ----------
    def _field(self, par, instr, bold=False, color=GOLD, size=8):
        def run(tag_type=None, text=None):
            r = par.add_run(text or ""); r.font.size = Pt(size); r.bold = bold
            r.font.color.rgb = RGBColor.from_string(color)
            if tag_type:
                fc = _el("w:fldChar", fldCharType=tag_type); r._r.append(fc)
            return r
        run("begin")
        r = par.add_run(); it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = instr
        r._r.append(it)
        run("separate"); run(text="1"); run("end")

    def _tabbed(self, par):
        ppr = par._p.get_or_add_pPr(); tabs = OxmlElement("w:tabs")
        tabs.append(_el("w:tab", val="right", pos=9360)); ppr.append(tabs)

    def _header_footer(self, sec):
        hp = sec.header.paragraphs[0]; self._tabbed(hp)
        r = hp.add_run(f"{self.company.upper()} ({self.ticker}) — Long-Term Deep-Dive Report")
        r.font.size = Pt(8); r.font.color.rgb = RGBColor.from_string(GREY_G)
        r = hp.add_run("\t" + self.date); r.font.size = Pt(8); r.font.color.rgb = RGBColor.from_string(GOLD)
        _borders(hp._p.get_or_add_pPr(), "w:pBdr", {"bottom": ("single", 4, GREY_G)})
        fp = sec.footer.paragraphs[0]; self._tabbed(fp)
        _borders(fp._p.get_or_add_pPr(), "w:pBdr", {"top": ("single", 4, GREY_G)})
        r = fp.add_run("Personal analysis — not financial advice."); r.italic = True; r.font.size = Pt(7.5)
        r.font.color.rgb = RGBColor.from_string("808080")
        r = fp.add_run("\tPage "); r.font.size = Pt(8); r.font.color.rgb = RGBColor.from_string(GREY_G)
        self._field(fp, "PAGE", bold=True)
        r = fp.add_run(" of "); r.font.size = Pt(8); r.font.color.rgb = RGBColor.from_string(GREY_G)
        self._field(fp, "NUMPAGES", bold=True)

    # ---------- text ----------
    def h1(self, text):
        if not self._first_h1:
            self.page_break()
        self._first_h1 = False
        return self.d.add_heading(text, level=1)

    def h2(self, text):
        return self.d.add_heading(text, level=2)

    def h3(self, text):
        return self.d.add_heading(text, level=3)

    def p(self, text="", bold_lead=None, italic=False, size=None, color=None, align=None):
        par = self.d.add_paragraph()
        if bold_lead:
            r = par.add_run(bold_lead); r.bold = True
            if size: r.font.size = Pt(size)
        self._rich(par, text, italic=italic, size=size, color=color)
        if align == "center":
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return par

    def _rich(self, par, text, italic=False, size=None, color=None):
        # **bold** segments
        parts = text.split("**")
        for i, seg in enumerate(parts):
            if not seg:
                continue
            r = par.add_run(seg); r.bold = (i % 2 == 1); r.italic = italic
            if size: r.font.size = Pt(size)
            if color: r.font.color.rgb = RGBColor.from_string(color)

    def bullets(self, items):
        for it in items:
            par = self.d.add_paragraph(style="List Bullet")
            if isinstance(it, tuple):
                r = par.add_run(it[0]); r.bold = True; self._rich(par, it[1])
            else:
                self._rich(par, it)

    def page_break(self):
        self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---------- tables ----------
    def table(self, headers, rows, widths=None, font=8.5, bold_first_col=False, highlight_rows=()):
        t = self.d.add_table(rows=1 + len(rows), cols=len(headers))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        tblpr = t._tbl.tblPr
        _borders(tblpr, "w:tblBorders", {"top": ("single", 6, GREY_G), "bottom": ("single", 6, GREY_G),
                                          "left": ("nil", 0, "auto"), "right": ("nil", 0, "auto"),
                                          "insideH": ("single", 2, GREY_F), "insideV": ("nil", 0, "auto")})
        for ci, h in enumerate(headers):
            c = t.rows[0].cells[ci]; c.text = ""
            r = c.paragraphs[0].add_run(str(h)); r.bold = True; r.font.size = Pt(font)
            _shade(c._tc.get_or_add_tcPr(), CREAM)
        for ri, row in enumerate(rows, 1):
            for ci, v in enumerate(row):
                c = t.rows[ri].cells[ci]; c.text = ""
                self._rich(c.paragraphs[0], "" if v is None else str(v), size=font)
                if bold_first_col and ci == 0:
                    for r in c.paragraphs[0].runs:
                        r.bold = True
                fill = "FFF3CD" if (ri - 1) in highlight_rows else (BAND if (len(rows) > 2 and ri % 2 == 0) else None)
                if fill:
                    _shade(c._tc.get_or_add_tcPr(), fill)
        for row in t.rows:
            for c in row.cells:
                for par in c.paragraphs:
                    par.paragraph_format.space_after = Pt(1); par.paragraph_format.space_before = Pt(1)
        if widths:
            for row in t.rows:
                for ci, w in enumerate(widths):
                    row.cells[ci].width = Inches(w)
        self.d.add_paragraph().paragraph_format.space_after = Pt(2)
        return t

    def callout(self, title, lines, border=RED, fill="FFEBEE"):
        t = self.d.add_table(rows=1, cols=1)
        _borders(t._tbl.tblPr, "w:tblBorders", {s: ("single", 12, border) for s in ("top", "left", "bottom", "right")})
        c = t.rows[0].cells[0]; _shade(c._tc.get_or_add_tcPr(), fill)
        par = c.paragraphs[0]; r = par.add_run(title); r.bold = True; r.font.color.rgb = RGBColor.from_string(border)
        r.font.size = Pt(10)
        for ln in lines:
            pp = c.add_paragraph(); self._rich(pp, "• " + ln, size=9)
            pp.paragraph_format.space_after = Pt(1)
        self.d.add_paragraph().paragraph_format.space_after = Pt(2)

    # ---------- cover ----------
    def cover(self, meta, flag, verdict_header, verdict_line, dcf_line, warnings, risks, title_pt=24):
        for _ in range(5):
            self.d.add_paragraph()
        name = f"{self.company} ({self.ticker})"
        size = title_pt
        while len(name) * size * 0.55 > 6.5 * 72 and size > 16:   # keep on one line
            size -= 2
        par = self.d.add_paragraph(); par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = par.add_run(name); r.bold = True; r.font.size = Pt(size); r.font.name = "Cambria"
        r.font.color.rgb = RGBColor.from_string(GREEN_D)
        par = self.d.add_paragraph(); par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = par.add_run("Long-Term Conviction Report — Deep-Dive Mode"); r.font.size = Pt(14); r.font.name = "Cambria"
        r.font.color.rgb = RGBColor.from_string(GREEN_M)
        par = self.d.add_paragraph(); par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = par.add_run(meta); r.italic = True; r.font.size = Pt(10); r.font.color.rgb = RGBColor.from_string(GOLD)
        self.d.add_paragraph()
        head, body, htxt = FLAGS[flag]
        t = self.d.add_table(rows=2, cols=1)
        _borders(t._tbl.tblPr, "w:tblBorders", {s: ("single", 12, GREEN_D) for s in ("top", "left", "bottom", "right")}
                 | {"insideH": ("single", 4, GREEN_D)})
        c0 = t.rows[0].cells[0]; _shade(c0._tc.get_or_add_tcPr(), head)
        r = c0.paragraphs[0].add_run(verdict_header); r.bold = True; r.font.size = Pt(12)
        r.font.color.rgb = RGBColor.from_string(htxt); c0.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        c1 = t.rows[1].cells[0]; _shade(c1._tc.get_or_add_tcPr(), body)
        pp = c1.paragraphs[0]; r = pp.add_run(verdict_line); r.bold = True; r.font.size = Pt(10)
        pp = c1.add_paragraph(); self._rich(pp, dcf_line, size=9)
        if warnings:
            pp = c1.add_paragraph(); r = pp.add_run("⚠ WARNING:"); r.bold = True; r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor.from_string(RED)
            for w in warnings:
                pp = c1.add_paragraph(); self._rich(pp, "• " + w, size=8.5, color=RED)
                pp.paragraph_format.space_after = Pt(0)
        pp = c1.add_paragraph(); r = pp.add_run("Main risks to the thesis:"); r.bold = True; r.font.size = Pt(9)
        for rk in risks:
            pp = c1.add_paragraph(); self._rich(pp, "• " + rk, size=8.5); pp.paragraph_format.space_after = Pt(0)
        self.d.add_paragraph()
        par = self.d.add_paragraph(); r = par.add_run(DISCLAIMER + " In my Opinion framing applies to every view "
                                                       "expressed: this is not a financial advice, just my view.")
        r.italic = True; r.font.size = Pt(9); r.font.color.rgb = RGBColor.from_string("808080")
        self.page_break()

    def toc(self):
        self.d.add_heading("Contents", level=1)
        self._first_h1 = False
        par = self.d.add_paragraph()
        r = par.add_run(); r._r.append(_el("w:fldChar", fldCharType="begin"))
        r = par.add_run(); it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve")
        it.text = 'TOC \\o "1-2" \\h \\z \\u'; r._r.append(it)
        r = par.add_run(); r._r.append(_el("w:fldChar", fldCharType="separate"))
        par.add_run("Right-click to update the table of contents.")
        r = par.add_run(); r._r.append(_el("w:fldChar", fldCharType="end"))
        p2 = self.d.add_paragraph(); r = p2.add_run("(Right-click → Update Field to refresh page numbers.)")
        r.italic = True; r.font.size = Pt(8)

    def save(self, path):
        normalise(self.d.element.body)
        for s in self.d.sections:
            for part in (s.header, s.footer, s.first_page_header, s.first_page_footer):
                normalise(part._element)
        normalise(self.d.styles.element)
        self.d.save(path)
