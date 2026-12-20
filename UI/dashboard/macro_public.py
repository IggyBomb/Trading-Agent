"""What readers of the dashboard may see of our macro work: the daily report (Macro tab, "Download full
report") and the pipeline's readings (Market regime tab).

data/daily_macro_report/macro_report_<date>.md is written for the desk: next to the analysis it holds
file names, notes on our own rules and, at times, a word on what we hold. public_report() keeps the
eleven sections and the sources and leaves the rest on this computer. server.macro_payload() sends only
its result, so neither the page nor the website's api/macro.json ever carries the raw file.

A section or a line has to earn its place: whatever is not under "1." to "11." or "Sources" is dropped.
public_regime() works the same way: it copies the listed fields and nothing else, so a score, a penalty or a
scan candidate added to a data file later does not reach the website by itself.
"""
import re

SECTION = re.compile(r"^#{2,3}\s*(\d{1,2})\.\s*(.+?)\s*$")
SOURCES = re.compile(r"^#{1,4}\s*Sources\b", re.I)
SUBSECTION = re.compile(r"^\*\*(10[a-g])\.?\s+(.+?)\.?\*\*\s*(.*)$")        # "**10c Minsky — 6/7 High.** text"
BULLET = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")

# our files, tools and rules. Plain words that also have a market meaning ("IPO pipeline", "feeds into") are
# matched only in the form the desk uses them.
INTERNAL = re.compile(
    r"\.(?:json|py|db)\b|\b(?:macro|gold)_regime\b|\bsector_rotation\b|\bregime file\b|\bbubble[- ]watch file\b"
    r"|\branker\b|\branked group\b|\bcrowded-sector\b|\bpipeline(?:/| (?:ran|runs?|map|files?|inputs?)\b)"
    r"|\b(?:in the|local) feeds?\b|\byfinance\b|\brerun\b|\bFULL_DIVERGENCE\b|\bNO LOCAL DATA\b|\bspread note\b"
    r"|\bcycle override\b|\brule-driven\b|\bthe rules map\b|\bauthori[sz]ed for shorts\b"
    r"|\bpermission to (?:look|screen|short)\b|\breduce size\b|\bsizing\b"
    r"|/(?:private|Users|home)/|\b[A-Z]:\\", re.I)
# what we, or the reader, hold: the line goes, and so does the list under it
PRIVATE = re.compile(r"\b(?:your|our|my) (?:own )?(?:holdings?|portfolio|positions?|cert(?:ificate)?s?|account)\b"
                     r"|\bcerts?\b|\bTrade Republic\b|\bDEGIRO\b", re.I)


def _clean(text):
    """`text` without its internal parts: first a bracket, then a tail (", so the ranker ..."), then the
    whole sentence. Returns "" when nothing is left."""
    if not INTERNAL.search(text):
        return text
    text = re.sub(r"\s*\([^()]*\)", lambda m: "" if INTERNAL.search(m[0]) else m[0], text)
    text = re.sub(r"\s*(?:→|[,;—–]\s*(?:so|which|and)\b)[^.;→]*",
                  lambda m: "" if INTERNAL.search(m[0]) else m[0], text)
    if INTERNAL.search(text):
        keep, dropped = [], False
        for s in re.split(r"(?:(?<=[.!?])|(?<=[.!?]\*\*))\s+(?=[A-Z*\[(])", text):
            if INTERNAL.search(s) or (dropped and re.match(r"(?:This|That|It)\b", s)):
                dropped = True
                continue
            keep.append(s)
            dropped = False
        text = " ".join(keep)
    if text.count("**") % 2:
        text = text.replace("**", "")
    text = re.sub(r"\s+([.,;:])", r"\1", text).strip()
    return text if re.search(r"\w", text) else ""


def public_report(raw):
    """The report's Markdown with sections 1-11 and the sources only."""
    out, section, fence, skip_list, skip_under = [], None, False, False, None
    for line in raw.splitlines():
        if line.strip().startswith("```"):           # the verdict box: the page has it as data already
            fence = not fence
            continue
        if fence:
            continue
        s = line.strip()
        if m := SECTION.match(s):
            section = int(m[1]) if 1 <= int(m[1]) <= 11 else None
            skip_list, skip_under = False, None
            if section:
                title = re.sub(r"\s*\(live [^)]*\)", "", m[2])
                out += ["", f"## {section}. {title}", ""]
            continue
        if SOURCES.match(s):
            section, skip_list, skip_under = "sources", False, None
            out += ["", "## Sources", ""]
            continue
        if re.match(r"^#{1,3}\s", s):                # any other heading: desk notes, addenda, ...
            section = None
            continue
        if re.match(r"^-{3,}$", s):                  # the rule under section 11 closes the report
            section = None if section == 11 else section
            continue
        if section is None or not s:
            if section is not None:
                out.append("")
            continue

        if section == 11 and (m := re.match(r"^Sources:\s*(.+)$", s)):   # sources on one line
            out += ["", "## Sources", ""] + [f"- {x.strip()}" for x in m[1].rstrip(".").split("; ") if x.strip()]
            continue
        if s.startswith("|"):
            cells = [_clean(c.strip()) for c in re.split(r"(?<!\\)\|", s.strip("|"))]
            if not PRIVATE.search(s):
                out.append("| " + " | ".join(cells) + " |")
            continue
        if m := BULLET.match(line):
            indent = len(m[1])
            if skip_list or (skip_under is not None and indent > skip_under):
                continue
            body = "" if PRIVATE.search(m[3]) else _clean(m[3])
            skip_under = None if body else indent
            if body:
                out.append(f"{m[1]}{m[2]} {body}")
            continue
        skip_under = None
        skip_list = bool(PRIVATE.search(s))
        if skip_list:
            continue
        if m := SUBSECTION.match(s):
            out += ["", f"### {m[1]}. {m[2]}", ""]
            s = m[3]
        elif m := re.match(r"^#{4,}\s*(.+)$", s):
            out += ["", f"### {m[1]}", ""]
            continue
        if s := _clean(s):
            out += ["", s, ""]                       # one line = one paragraph, as the reports are written
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


ETF = ("name", "rank", "ret_1d", "ret_5d", "ret_1m", "ret_3m", "above_ma50", "above_ma200")


def _pick(d, keys):
    return {k: (d or {}).get(k) for k in keys}


def public_regime(files):
    """The Market regime tab's data from the pipeline's files ({"regime": {...}, "rotation": {...}, ...})."""
    r, rot, g, b, s = (files.get(k) or {} for k in ("regime", "rotation", "gold", "bubble_watch", "sentiment"))
    return {
        "regime": _pick(r, ("generated_at", "regime", "inflation_level", "cpi_yoy", "cpi_month")) | {
            "sector_cross_check": [_pick(x, ("sector", "status", "ret_1m")) for x in r.get("sector_cross_check") or []]},
        "rotation": {"generated_at": rot.get("generated_at")} | {
            k: {t: _pick(x, ETF) for t, x in (rot.get(k) or {}).items()}
            for k in ("benchmarks", "us_sectors", "us_industries", "eu_sectors")},
        "gold": {"regime": g.get("regime"), "inputs": _pick(g.get("inputs"), (
            "real_yield_10y", "real_yield_chg_3m_bp", "dxy_ret_3m_pct", "gld_above_ma200"))},
        "bubble_watch": {"generated_at": b.get("generated_at"), "entries": {
            t: _pick(x, ("stage", "confirmed", "theme")) for t, x in (b.get("entries") or {}).items()}},
        "sentiment": {"composite_label": s.get("composite_label"),
                      "cnn_fear_greed": _pick(s.get("cnn_fear_greed"), ("score", "prev_1_week")),
                      "vix": _pick(s.get("vix"), ("spot", "label", "percentile_1y")),
                      "put_call": _pick(s.get("put_call"), ("ratio",)),
                      "safe_haven": _pick(s.get("safe_haven"), ("interpretation",)),
                      "credit": _pick(s.get("credit"), ("interpretation",))},
    }
