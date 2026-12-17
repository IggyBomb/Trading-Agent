#!/usr/bin/env python3
"""
publishing/publish_dashboard.py - build the static copy of the dashboard for S3 + CloudFront.

The hosted dashboard is read only, so nothing has to run on AWS to serve a page: this script
renders the replies UI/dashboard/server.py would give and writes them as flat files. See
docs/AWS_HOSTING.md for the whole design.

What it writes (into build/dashboard/ by default):

    index.html              the dashboard, with window.__STATIC__ injected
    login.html              the sign-in page (its button needs the cognito config)
    privacy.html            the GDPR notice the sign-in page links to
    api/data.json           {"portfolio": [...], "report_files": {...}}
    api/report/<name>.json  the newest report of each OPEN position (what the page shows)
    api/perf.json           only with --with-perf: the Trades tab's performance chart (the nightly
                            upload, UI/aws_loaders/load_site.py --build, passes it since 2026-12-15)
    api/macro.json          the latest daily macro report (Macro tab; the static page shows only the latest)
    api/regime.json         the pipeline's regime files (Market regime tab)

It writes a STAGING DIRECTORY and never syncs the repo, because .env, secrets/ and
RISK.local.md sit next to the data and must not be reachable by an allowlist mistake.

Only what the page actually reads is published. The current index.html uses D.error and
D.portfolio and nothing else, so the scans, certificates, institutional scores and market
context that /api/data also carries are left out: ~20 KB instead of ~600 KB, and none of it
leaves the laptop. If a tab is ever added that needs one of them, add the key in
build_data() below and it will be published too.

Usage (from the repo root):
    python publishing/publish_dashboard.py
    python publishing/publish_dashboard.py --out build/dashboard --with-perf

Then check it locally before it ever reaches AWS:
    cd build/dashboard && python -m http.server 8111
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from html import escape
from urllib.parse import quote
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "UI" / "dashboard"))  # server.py is not importable by package path

# server.py chdir()s to the repo root and puts pipeline/, scan/, trades/ etc. on the path.
# Importing it is the point: these are the same functions the local dashboard serves.
from server import portfolio_payload, report_index  # noqa: E402

sys.path.insert(0, str(ROOT / "portfolio_human"))
from portfolio_human import is_complete  # noqa: E402  (is today's daily bar final yet?)

INDEX_SRC = ROOT / "UI" / "dashboard" / "index.html"
PAGES_SRC = ROOT / "UI" / "dashboard" / "pages"     # login.html, privacy.html
AWS_CONFIG = ROOT / "secrets" / "aws.json"          # not in git; holds no credentials


def slug(path: str) -> str:
    """A flat filename for a report spec: readable, and unique even if two day folders hold a
    report with the same basename. The page never computes this - it reads report_files."""
    stem = Path(path).stem
    return f"{stem}-{hashlib.sha1(path.encode()).hexdigest()[:8]}"


def build_reports(out: Path, rows) -> dict:
    """Write one JSON per report the page can actually open, and no more.

    index.html shows a single report per OPEN position: its newest one with a spec (see
    latestReport() there; r["reports"] arrives newest first). Earlier reports for the same
    ticker, and every report belonging to a closed position, are unreachable in the UI, so
    publishing them would only put analysis in the bucket that nobody can read - 38 of 44
    files when this was last measured.

    Each run writes a fresh set and the swap in main() drops the previous one, so the
    published reports follow the open book from day to day without accumulating.

    Returns {pdf path: served path}, which data.json carries as report_files.
    """
    wanted = set()
    for r in rows:
        if r.get("status") != "OPEN":
            continue
        newest = next((x for x in (r.get("reports") or []) if x.get("spec")), None)
        if newest:
            wanted.add(newest["path"])
    index = {x["path"]: x for x in report_index()}
    (out / "api" / "report").mkdir(parents=True, exist_ok=True)
    files, missing = {}, []
    for path in sorted(wanted):
        hit = index.get(path)
        if not hit:
            missing.append(path)
            continue
        src = ROOT / Path(path).parent / f"{hit['base']}_spec.json"
        try:
            spec = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            missing.append(f"{path} ({e})")
            continue
        name = f"api/report/{slug(path)}.json"
        (out / name).write_text(json.dumps(spec, default=str), encoding="utf-8")
        files[path] = name
    for m in missing:
        print(f"  ! skipped (no readable spec): {m}")
    return files


def build_data(out: Path) -> int:
    rows = portfolio_payload()
    newest = max((r["last_date"] for r in rows if r.get("last_date")), default=None)
    payload = {
        "portfolio": rows,
        "report_files": build_reports(out, rows),
        # with the UTC offset, so each browser shows the time in its own time zone
        "served": datetime.now().astimezone().isoformat(timespec="seconds"),
        # True while today's bar is still forming: the page then shows a time, not "close"
        "intraday": bool(newest) and not is_complete(newest),
        # Add here if a tab starts reading it: "scan", "scan_history", "old", "certs",
        # "institutional", "market". See the module docstring.
    }
    (out / "api" / "data.json").write_text(json.dumps(payload, default=str), encoding="utf-8")
    return len(rows)


def build_perf(out: Path) -> None:
    """The Trades tab's performance chart (Andrea's page, merged 2026-12-15): every trade vs the
    S&P 500 and MSCI World. Fetches from Yahoo and takes about a minute, so it is off by default
    and the nightly upload turns it on."""
    from server import portfolio_perf
    (out / "api" / "perf.json").write_text(
        json.dumps(portfolio_perf(force=True), default=str), encoding="utf-8")


def build_macro_regime(out: Path) -> None:
    """Macro and Market regime tabs (added 2026-12-12): the same replies as /api/macro (latest
    report, other dates dropped because the static page cannot ask for them) and /api/regime."""
    from server import macro_payload, regime_payload
    m = macro_payload()
    m["dates"] = [m["date"]] if m.get("date") else []
    (out / "api" / "macro.json").write_text(json.dumps(m, default=str), encoding="utf-8")
    (out / "api" / "regime.json").write_text(json.dumps(regime_payload(), default=str), encoding="utf-8")


def build_pages(out: Path) -> list:
    """Copy login.html and privacy.html, filling in the bits that depend on configuration.

    They are built here, rather than uploaded by hand, for one blunt reason: load_site.py
    syncs with --delete, so anything in the bucket that the build does not produce is removed
    on the next nightly run. The build has to be the whole definition of the site.

    Both placeholders degrade honestly when secrets/aws.json has no cognito block yet: the
    sign-in button is disabled and says so, rather than linking somewhere broken.
    """
    cfg = {}
    if AWS_CONFIG.is_file():
        try:
            cfg = json.loads(AWS_CONFIG.read_text(encoding="utf-8"))
        except ValueError:
            pass
    cog, warnings = cfg.get("cognito") or {}, []

    need = ("domain", "client_id", "redirect_uri")
    if all(cog.get(k) for k in need):
        url = (cog["domain"].rstrip("/") + "/oauth2/authorize"
               + "?client_id=" + quote(cog["client_id"], safe="")
               + "&response_type=code&scope=" + quote("openid email profile")
               + "&redirect_uri=" + quote(cog["redirect_uri"], safe="")
               + "&identity_provider=Google")
        button = f'<a class="btn" href="{escape(url, quote=True)}">Continue with Google</a>'
    else:
        missing = ", ".join(k for k in need if not cog.get(k))
        button = ('<span class="btn off">Continue with Google</span>'
                  '<p class="note">Sign-in is not configured yet.</p>')
        warnings.append(f"login.html: sign-in button disabled (cognito {missing} not set "
                        f"in {AWS_CONFIG.name})")

    contact = cfg.get("privacy_contact")
    if contact:
        block = (f'<p>This dashboard is run by {escape(contact.get("name", ""))}. For anything '
                 f'about your data, write to <a href="mailto:{escape(contact["email"], quote=True)}">'
                 f'{escape(contact["email"])}</a>.</p>')
    else:
        block = ('<p>This dashboard is run privately. Contact details for data requests have '
                 'not been filled in yet.</p>')
        warnings.append(f"privacy.html: no privacy_contact in {AWS_CONFIG.name} - the notice "
                        f"has no address for data requests, which GDPR requires")

    written = []
    for name, marker, value in (("login.html", "<!--LOGIN_BUTTON-->", button),
                                ("privacy.html", "<!--CONTACT-->", block)):
        html = (PAGES_SRC / name).read_text(encoding="utf-8")
        (out / name).write_text(html.replace(marker, value, 1), encoding="utf-8")
        written.append(name)
    for w in warnings:
        print(f"  ! {w}")
    return written


def build_index(out: Path) -> None:
    """The same index.html, with the static flag set before the page script runs."""
    html = INDEX_SRC.read_text(encoding="utf-8")
    flag = "<script>window.__STATIC__ = true;</script>\n</head>"
    if "</head>" not in html:
        raise SystemExit("index.html has no </head>: cannot inject the static flag")
    # An unfinished git merge leaves <<<<<<< / >>>>>>> lines in the page, which break its whole
    # script (tabs stuck on the first one). That reached the website on 2026-12-15: refuse instead,
    # so the build fails and the upload keeps the last good page.
    if re.search(r"^(<{7}|>{7}) ", html, re.M):
        raise SystemExit("index.html has git merge-conflict markers (<<<<<<< / >>>>>>>): "
                         "finish the merge before publishing")
    (out / "index.html").write_text(html.replace("</head>", flag, 1), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="build/dashboard", help="staging directory (default: %(default)s)")
    ap.add_argument("--with-perf", action="store_true", help="also publish api/perf.json (slow)")
    a = ap.parse_args(argv)

    out = (ROOT / a.out).resolve()
    if out == ROOT or ROOT not in out.parents:
        raise SystemExit(f"refusing to build into {out}: pick a directory inside the repo")
    # Build into a temporary directory and swap it in only once every step has succeeded, so a
    # failure leaves the previous good build untouched rather than half deleted. The swap clears
    # the CONTENTS of the output directory instead of removing the directory itself, because
    # Windows refuses to delete a folder that a terminal or `python -m http.server` is sitting in.
    tmp = out.parent / (out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "api").mkdir(parents=True)

    n = build_data(tmp)
    build_macro_regime(tmp)
    if a.with_perf:
        build_perf(tmp)
    build_index(tmp)
    build_pages(tmp)

    out.mkdir(parents=True, exist_ok=True)
    for child in out.iterdir():     # a stale file must never be published
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    for child in tmp.iterdir():
        shutil.move(str(child), str(out / child.name))
    tmp.rmdir()

    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    count = sum(1 for f in out.rglob("*") if f.is_file())
    rel = out.relative_to(ROOT).as_posix()
    print(f"\n{count} files, {size / 1024:.0f} KB in {rel}/   ({n} portfolio rows)")
    print("")
    print("Check it before AWS:")
    print(f"    cd {out}")
    print("    python -m http.server 8111")
    print("")
    print("Then, once the bucket exists:")
    print(f'    aws s3 sync {rel}/ s3://<bucket>/ --delete --cache-control "public,max-age=60"')


if __name__ == "__main__":
    main()
