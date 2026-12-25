"""Builds reports/MPT_long_term_deep_dive_2026-11-22.docx from the model output.
Run:  python3 long_term_analysis/mpt_model_2026-11-22.py /tmp/mpt_model_out.json
      python3 long_term_analysis/mpt_report_2026-11-22.py /tmp/mpt_model_out.json reports/MPT_long_term_deep_dive_2026-11-22.docx
      python3 fix_docx_toc.py reports/MPT_long_term_deep_dive_2026-11-22.docx
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report_docx import Report  # noqa: E402

o = json.load(open(sys.argv[1]))
OUT = sys.argv[2]
I = o["inputs"]
P = I["PRICE"]


def d(x, n=2):
    return f"−${abs(x):,.{n}f}" if x < 0 else f"${x:,.{n}f}"


def num(x, n=0):
    return f"−{abs(x):,.{n}f}" if x < 0 else f"{x:,.{n}f}"


def chg(x):
    return f"{'−' if x < 0 else '+'}{abs(x) * 100:.0f}%"


def ps(key):            # floored per-share value
    return max(o[key]["raw_per_sh"], 0.0)


def pct(x, n=1):
    return f"{'−' if x < 0 else ''}{abs(x) * 100:.{n}f}%"


def m(x):
    return f"${x:,.0f}M"


NB, NBa, NBu = ps("nav_Bear"), ps("nav_Base"), ps("nav_Bull")
DB, DBa, DBu = ps("dcf_Bear"), ps("dcf_Base"), ps("dcf_Bull")
A = o["affo27"]
R = o["ratios"]

# ---------------- Verdict score ----------------
SC_DCF, SC_Q, SC_REL, SC_RSK = 3.0, 2 / 9 * 10, 5.0, 10 - 3 * 2
SCORE = 0.3 * SC_DCF + 0.3 * SC_Q + 0.2 * SC_REL + 0.2 * SC_RSK
F_V, F_Q, F_G = 50, 15, 20
FSC = 0.4 * F_V + 0.4 * F_Q + 0.2 * F_G

r = Report("MPT", "Medical Properties Trust", "22 Nov 2026")

WARN = [
    "Customer concentration: Circle Health = 21.9% of Q3-26 revenue (22.3% FY23 → 20.7% FY24 → 21.9% FY25); "
    "top five operators = 58.1% (Circle 21.9, Priory 11.3, Lifepoint Health 9.7, Lifepoint Behavioral 7.6, Ernest 7.6).",
    "Estimate cuts: FY2027 consensus EPS $0.05 → −$0.025 in 30 days (−150%; 2 analysts, GAAP basis); "
    "90 days ago it was $0.147.",
]
RISKS = [
    "Leverage / refinancing: net debt 8.7× EBITDAre, interest cover 1.6×, debt/gross assets 58.0% vs a 60% "
    "covenant; revolver ($383M) matures 30 Dec 2026, $1.2B due by Oct-2027; marginal secured cost 9.25%.",
    f"Dividend not covered: Q3-26 AFFO ≈ $0.063/share vs $0.09 paid; 2027E Base AFFO {d(A['Base']['per_sh'], 3)}"
    f" ({pct(A['Base']['cover'], 0)} cover). The 10-Q lists a cut or a stock dividend as a liquidity lever.",
    "Tenant credit: HSA (8.8% of assets, ~$120M/yr rent) paid no rent from September, MPT lent it $150M; "
    "Priory rent cut ~18%; behavioural coverage 1.8× → 1.4× in a year.",
    f"Equity is ~10% of EV: price implies a {pct(o['implied_cap'], 2)} cap rate on Base NOI; equity is zero at "
    f"{pct(o['zero_equity_cap'], 2)}; each 25 bp ≈ $0.49/share.",
    "UK exposure: 38.8% of revenue (Circle + Priory) depends on NHS budgets and UK CPI-linked leases.",
]
r.cover(meta=f"Ticker: MPT (NYSE) | Track: A-RE (healthcare REIT) | Price: $1.75 (close 20 Nov 2026, yfinance) | "
             f"Report date: 22 Nov 2026",
        flag="RED", verdict_header=f"VERDICT — RED (score {SCORE:.1f}/10)",
        verdict_line="F-Rating: OVERVALUED (30) | MoS Gate: NONE | Compounder: TRADE ONLY (2/9) | AI Impact: NEUTRAL",
        dcf_line=f"NAV (primary REIT anchor) Bear **$0.00** / Base **{d(NBa)}** / Bull **{d(NBu)}** per share vs "
                 f"**$1.75**: price sits 17% above Base. The Koller FCFF DCF cross-check gives $0.00 / {d(DBa)} / "
                 f"{d(DBu)} at a 9.51% WACC.",
        warnings=WARN, risks=RISKS)

r.toc()

# =========================== STEP 0 ===========================
r.h1("0. Recent Context")
r.p("Two Default Warnings fire on this report: **customer concentration** (Circle Health 21.9% of revenue, top "
    "five 58.1%) and **estimate cuts** (FY2027 consensus EPS from $0.05 to −$0.025 in 30 days). The margin warning "
    "does **not** fire, but only narrowly: normalised-FFO margin fell year-on-year in three of the last four "
    "quarters. Behind all three sits one story. Since early August the share price has fallen 63% "
    "($4.70 → $1.75), as an expensive refinancing, a tenant that stopped paying rent and a rent cut for the "
    "second-largest tenant arrived within twelve weeks of each other.")
r.callout("⚠ DEFAULT WARNINGS TRIGGERED", [
    "Customer concentration (latest annual filing + Q3-26 10-Q): Circle 22.3% (FY23) / 20.7% (FY24) / 21.9% (FY25) / "
    "21.9% (Q3-26) of revenue. 34 of 36 Circle leases are cross-defaulted, guaranteed by Circle, fixed to 2050 with "
    "two 5-year options and inflation escalators — long-term contracts, not purchase orders. Priory 12.3% / 10.2% / "
    "10.9% / 11.3%; 31 of 37 leases cross-defaulted, now extendable to 2055 at MPT's option. Top five = 58.1% of Q3 revenue.",
    "Estimate cuts (yfinance eps_trend, 22 Nov 2026): FY2027 EPS $0.147 (90d) → $0.11 (60d) → $0.05 (30d) → −$0.025 "
    "(now); current-quarter EPS $0.04 → −$0.05. Only 1–2 analysts, GAAP EPS (FFO consensus not available) — weak "
    "input, but the direction is unambiguous.",
    "Near-miss (not triggered): NFFO margin YoY — Q4-25 39.4% vs 46.5%; Q1-26 32.6% vs 36.2%; Q2-26 35.6% vs 33.8% "
    "(up); Q3-26 25.5% vs 32.5%. Three declines in four quarters, broken by Q2. Operating margin (pre-interest) is "
    "flat at ~55–56% for three quarters: the squeeze is below the operating line, in interest.",
])
r.h2("Default Warnings check — quarterly series")
r.table(["Quarter", "Revenue", "NFFO", "NFFO margin", "YoY margin (prior yr)", "Op. income / margin", "Interest exp.",
         "OCF"],
        [["Q3-25", "$237.5M", "$77.2M ($0.13)", "32.5%", "—", "$123.8M / 52.1%", "$132.4M", "$18.6M"],
         ["Q4-25", "$270.3M", "$106.6M ($0.18)", "39.4%", "↓ vs 46.5%", "$169.1M / 62.6%", "$132.5M", "$160.1M"],
         ["Q1-26", "$252.1M", "$82.2M ($0.14)", "32.6%", "↓ vs 36.2%", "$140.2M / 55.6%", "$133.3M", "−$14.3M"],
         ["Q2-26", "$259.3M", "$92.2M ($0.15)", "35.6%", "↑ vs 33.8%", "$143.9M / 55.5%", "$135.3M", "$62.4M"],
         ["Q3-26", "$250.1M", "$63.8M ($0.11)", "25.5%", "↓ vs 32.5%", "$139.4M / 55.7%", "$153.1M", "$41.1M"]],
        widths=[0.6, 0.75, 1.0, 0.75, 0.95, 1.1, 0.8, 0.7])
r.p("Sources: Q3-26, Q2-26, Q1-26 and Q4-25 releases (8-K ex99.1); yfinance quarterly statements. Cash-conversion "
    "check: 9M-26 OCF $89M vs $70M in 9M-25 (+27%) while net income swung from −$294M to +$232M — OCF rose too, so "
    "no cash-conversion break. Net income is, however, gain-driven (see Step 4).", size=8.5)

r.h2("Last reported quarter — Q3 2026 (reported 29 Oct 2026)")
r.table(["Metric", "Q3-26", "Comparison", "Change / window"],
        [["Revenue", "$250.1M", "$237.5M (Q3-25); $259.3M (Q2-26); consensus $262.5M", "+5.3% YoY; −3.5% QoQ; −4.7% vs consensus"],
         ["Rent billed (cash-type)", "$195.3M", "$181.0M (Q3-25)", "+7.9% YoY"],
         ["Straight-line rent (non-cash)", "$35.7M", "$36.4M (Q3-25)", "−1.9% YoY"],
         ["Normalised FFO", "$63.8M / $0.11", "$77.2M / $0.13 (Q3-25); $92.2M / $0.15 (Q2-26); consensus $0.13",
          "−17.4% YoY; −30.8% QoQ; miss"],
         ["NFFO 9M", "$238.3M / $0.40", "$239.7M / $0.40 (9M-25)", "−0.6% YoY (9M window)"],
         ["Net income", "$201.6M / $0.34", "−$77.7M / −$0.13 (Q3-25)", "includes $157.8M property gains + $69.5M debt-discount gain"],
         ["Interest expense", "$153.1M", "$132.4M (Q3-25); $135.3M (Q2-26)", "+15.6% YoY; +13.2% QoQ"],
         ["Total-portfolio EBITDARM rent coverage (TTM)", "2.2× (Q2-26 TTM)", "2.5× (Q2-25 TTM); 2.3× (Q1-26 TTM)", "−0.3× YoY; −0.1× QoQ"],
         ["Behavioural-health coverage", "1.4×", "1.8× (Q2-25 TTM)", "−0.4× YoY"],
         ["Adj. net debt / annualised EBITDAre", "8.7× (9.0× transaction-adj.)", "—", "company metric, supp. p.8"],
         ["Debt principal", "$9,373M", "$9,831M (31 Dec 2025)", "−4.7% YTD"],
         ["Cash", "$599M", "$541M (31 Dec 2025)", "+10.8% YTD"]],
        widths=[1.6, 1.2, 2.2, 1.6])
r.p("**Guidance.** No formal NFFO guidance. Management held its target of portfolio cash rents above $1.0B in 2027 "
    "(including the JV pro-rata share), \"even after\" the Q3 asset sales and on \"conservative assumptions\" for "
    "cash-basis tenants including HSA. The earlier 2026 target (≥ $1B annualised cash rent by year-end) is met: "
    "more than $750M was collected year to date (CEO, Q3 call).")
r.p("**Key sector metric — rent collection and coverage (management).** HSA's September rent (~$10M) was not paid. "
    "The two HSA principals ended their legal dispute; one left and the tenant entity is now \"Ardonis\", "
    "still trading as HSA. Ovation Healthcare (manages 500+ hospitals) took over operations, and collections are "
    "up 24% since August. Asked when rent resumes, the CEO said \"exactly when they'll start paying rent again, "
    "I'm not exactly sure. We certainly haven't projected it.\" Priory's rent was cut ~18% (£11M a year) in "
    "exchange for parent credit support, a variable-rent recapture and an MPT option to extend to 2055. NOR, the "
    "former Prospect California hospitals, moves from 50% to 100% of contractual rent ($45M a year) in December "
    "2026, with 2.4× coverage.")
r.p("**Cost line rising faster than revenue.** Interest expense +15.6% YoY vs revenue +5.3%. Most of it is the "
    "9.25% notes (Aug-2026) replacing 0.993% and 5.0% paper. The CFO did not answer the dividend question directly "
    "(\"we have the luxury of some time before we have to — or would consider more drastic alternatives\").")

r.h2("Recent news (last ~120 days), litigation and competitor search, price move")
r.table(["Date", "Event", "Relevance"],
        [["10 Aug 2026", "Q2 results (NFFO $0.15); $2.4B 9.25% senior secured notes due Feb-2032 (cash to repay "
          "€500M 0.993% 2026s and ~$735M of the 5% 2027s; exchange of ~$1.0B of 2027–2031 unsecured, $123M net "
          "discount captured); Infracore IPO proceeds ~$100M (+$35M); Utah JV sale (~$172M)", "Maturity wall pushed to "
          "2028, but at a 9.25% coupon: cash interest steps up ~$65M/yr. Stock −11% that week"],
         ["14 Aug 2026", "New shareholder derivative suit, SDNY (1:26-cv-06976), Prospect-related; stayed",
          "Adds to the 2023 securities class action (motion to dismiss pending since Jan 2025)"],
         ["Aug 2026", "Colombia earthquake — $23.9M impairment (three hospitals)", "Small, one-off"],
         ["1 Sep 2026", "Wells Fargo: Underweight, target $5.00 → $3.80", "Sell-side de-rating starts"],
         ["16 Sep 2026", "Two Idaho hospitals sold to Intermountain Health (investment grade) for $371M, "
          "\"sub-7%\" cap rate", "Supports private-market values for the best assets; removes ~$25M/yr of rent"],
         ["29 Oct 2026", "Q3: HSA missed September rent; Priory rent −18%; NFFO $0.11 vs $0.13 expected",
          "Stock −11.3% to $2.44 (law-firm notices cite this drop)"],
         ["30 Oct 2026", "RBC: Sector Perform → Underperform, target $4.50 → $2.00", "Explicitly on HSA/Priory and dividend"],
         ["Oct–Nov 2026", "8.6M shares repurchased after quarter-end for $18.7M (~$2.17 avg.)",
          "Buyback at 8.7× leverage while the dividend is uncovered — capital-allocation flag"],
         ["9 Nov 2026 →", "Plaintiff-firm \"investigation\" notices (Frank R. Cruz; Howard G. Smith)",
          "Not lawsuits; no new complaint found as of 22 Nov"],
         ["16–20 Nov 2026", "52-week low $1.48; close $1.50 (16 Nov) → $1.75 (20 Nov). $0.09 dividend reportedly "
          "declared 17 Nov (ex-date 11 Dec) — Benzinga data page only, not confirmed in an SEC filing",
          "No company-specific news found for the 16 Nov low; market-wide stress (VIX 35.9, SPY −10.8% in 1 month)"]],
        widths=[0.9, 3.4, 2.3])
r.p("**Competitors.** No competitor product or entry aimed at MPT's core was found. The competition is for capital, "
    "not tenants: investment-grade healthcare REITs (Welltower, Ventas, Omega, Healthpeak) fund at ~5–6%, and "
    "private sale-leaseback capital competes for the same operators. MPT's marginal cost is 9.25% secured, so it "
    "cannot win new deals on price. The 10-Q says: \"we do not expect any material new investments of real estate "
    "in the foreseeable future\".")
r.p("**Price move.** −63% since the 2 Aug weekly close ($4.70) and −65% over 12 months. Healthcare REIT peers "
    "returned −18% to +22% over the same year (OHI +7%, SBRA +16%, DOC +15%, WELL +22%, NHI −18%), so the move is "
    "company-specific. Causes found: the 9.25% refinancing (Aug), the HSA/Priory news (29 Oct) and the RBC "
    "downgrade (30 Oct). No cause was found for the leg from $1.82 (10 Nov) to $1.50 (16 Nov) beyond broad "
    "risk-off. Short interest is 33% of float (yfinance).")

r.h2("Filings — what they add (10-K FY2025 filed 26 Feb 2026; 10-Q Q3-2026 filed 6 Nov 2026; DEF 14A filed 13 Apr 2026)")
r.table(["Item", "Filing figure", "Why it matters"],
        [["Geographic revenue mix", "US 46.7% / 56.4% / 53.3% (FY23/24/25), 52.6% Q3-26; UK 40.4% / 36.2% / 38.4%, "
          "38.8% Q3-26; other 12.9% / 7.4% / 8.3%, 8.6%", "UK = NHS-budget exposure (Priory) and GBP translation"],
         ["Assets by country (Q3-26)", "US 49.6%, UK 28.1%, Germany 5.1%, Switzerland 5.0%, Spain 2.2%, other 3.4%, "
          "other intl. 6.6%", "Half the book is outside the US"],
         ["Segment / revenue type", "One reportable segment (Note 13). Q3-26: rent billed 78%, straight-line 14%, "
          "financing leases 4%, interest/other 4%", "14% of revenue is non-cash straight-line rent"],
         ["Facility type (revenue Q3-26)", "General acute 63.0%, behavioural 21.8%, post-acute 14.4%, ER 0.8%",
          "Behavioural is where coverage is weakest (1.4×)"],
         ["Customer concentration", "Circle 21.9%, Priory 11.3% (≥10% tenants); HSA 8.8% of assets, 6.2% of Q3 revenue",
          "Default Warning; HSA is cash-basis"],
         ["Backlog analogue — lease maturities", "87.4% of $1,035M base rent/interest matures after 2035; "
          "0.4% in 2027, 0.8% in 2028", "Contract length is not the risk; tenant solvency is"],
         ["Critical estimates", "Real-estate impairment (Level 3; Prospect valued at 8.25–8.5% cap rates in 2025); "
          "collectibility of straight-line receivables ($944M); fair value of operator stakes (Level 3)",
          "Cap-rate evidence for the NAV; the straight-line receivable is excluded from NAV"],
         ["Debt-like items", "Steward third-party reserve ~$15M; tenant/lease obligations $95M; JV pro-rata debt $825M "
          "(non-recourse); development funded but not yet earning $530M", "See the Legacy / debt-like items table in Step 5"],
         ["Debt and covenants", "$9,373M principal; secured $6,454M / unsecured $2,919M; dividends capped at 95% of NAFFO; "
          "total debt / asset value ≤ 60%; secured leverage ≤ 40% (new revolver to remove it); unencumbered/unsecured "
          ">180% vs 150% minimum", "Leverage 58.0% on the company's own gross-asset measure"],
         ["Liquidity (10-Q)", "$0.6B cash (4 Nov) vs $1.2B due within 12 months; options listed: new revolver, secured "
          "debt, asset sales, ATM up to $500M, \"reducing our dividend (or switching to a stock dividend)\"",
          "Dividend cut and dilution are both on the table in writing"],
         ["Legal proceedings", "SDNY securities class action (2023, Prospect disclosures; MTD pending since Jan 2025); "
          "derivative suits stayed; Maryland derivative dismissed Jun 2026", "Tail risk, not accrued"],
         ["Risk factors stressed (Item 1A)", "Tenant concentration (Circle, Priory, HSA, Swiss Medical, Lifepoint "
          "Behavioral); investments in operators; tenant insolvency; impairments; re-tenanting cost; leverage and "
          "refinancing; OBBBA Medicaid cuts; REIT status", "All live in 2026"],
         ["Workforce", "121 employees (23 Feb 2026), none unionised", "Lean platform; G&A still ~$140M incl. SBC"],
         ["Capital return", "$150M buyback authorised Oct-2025 (expires 31 Dec 2026): 1.3M shares/$6.1M in 9M-26 + "
          "8.6M/$18.7M after Q3; shares 597.2M (30 Sep) → 588.9M (4 Nov)", "Buying back while deleveraging"],
         ["Changed vs 10-K", "HSA rent stopped; Priory rent cut; 9.25% notes; Scion/Lifepoint master lease; Idaho/Utah "
          "sales; Infracore IPO (stake 70% → 48.5%)", "Everything that moved the stock is in the 10-Q"],
         ["Insider ownership (DEF 14A)", "All directors and officers 1.84% (11.3M shares, 19 Mar 2026)",
          "Founder-led, low skin in the game"]],
        widths=[1.4, 3.1, 2.1])

# =========================== STEP 1 ===========================
r.h1("1. Business Overview")
r.p("Medical Properties Trust is a self-advised REIT (founded 2003, Birmingham, Alabama) that buys hospital real "
    "estate and leases it back to operators under long-term triple-net master leases. Operators raise capital by "
    "selling their buildings; MPT collects inflation-escalated rent and the tenant pays taxes, insurance and "
    "maintenance. At 30 Sep 2026 it owned 365 properties (~37,000 licensed beds) leased to 52 operators in nine "
    "countries. Total assets were $14.4B: $8.3B general acute, $2.4B behavioural, $1.6B post-acute.")
r.p("**Segments.** One reportable segment (10-K Note 13). The economic split that matters is by tenant credit, not "
    "by segment:")
r.table(["Operator", "Properties", "Total assets", "% assets", "Q3-26 revenue", "% revenue", "TTM EBITDARM cover"],
        [["Circle Health (UK)", "36", "$2,047M", "14.2%", "$54.8M", "21.9%", "2.5× (\"International Operator 1\")"],
         ["HSA / Ardonis (US: FL, TX, LA)", "8", "$1,268M", "8.8%", "$15.5M", "6.2%", "not reported (cash basis)"],
         ["Priory Group (UK)", "37", "$1,268M", "8.8%", "$28.3M", "11.3%", "1.4×"],
         ["Lifepoint Behavioral (US)", "18", "$783M", "5.5%", "$18.9M", "7.6%", "1.2×"],
         ["Lifepoint Health (US)", "11", "$752M", "5.2%", "$24.3M", "9.7%", "1.5×"],
         ["Swiss Medical Network (JV + stake)", "19", "$706M", "4.9%", "$0.2M*", "0.1%", "2.1×"],
         ["MEDIAN (Germany, JV)", "82", "$667M", "4.6%", "$9.2M*", "3.7%", "2.3×"],
         ["Ernest Health (US post-acute)", "26", "$615M", "4.3%", "$19.1M", "7.6%", "2.5×"],
         ["NOR Healthcare (ex-Prospect, CA)", "6", "$526M", "3.7%", "$5.7M", "2.3%", "2.4× on full rent"],
         ["Ramsay Health Care", "8", "$392M", "2.7%", "$6.9M", "2.8%", "IG parent guarantee"],
         ["42 other operators", "114", "$3,293M", "22.9%", "$67.2M", "26.8%", "—"]],
        widths=[1.7, 0.6, 0.8, 0.6, 0.85, 0.65, 1.4])
r.p("*JV revenue is netted in \"earnings from equity interests\"; MPT's pro-rata JV revenue was $40.6M in Q3-26. "
    "Sources: supplemental pp.11, 14, 18.", size=8)
r.p("**Principal markets.** Revenue is 52.6% US, 38.8% UK and 8.6% other (Germany, Switzerland, Spain, Finland, "
    "Italy, Portugal, Colombia). The customers are hospital operating companies, many private-equity-backed or "
    "post-restructuring. Their revenue comes from government payers (Medicare/Medicaid in the US; the NHS for "
    "UK behavioural) and private insurers. Competitors for the capital are diversified healthcare REITs "
    "(Welltower, Ventas, Omega, Healthpeak, Sabra), hospital systems funding on their own balance sheets, and "
    "private sale-leaseback investors. MPT is the only listed REIT focused on hospitals and the largest hospital "
    "landlord by its own description; it discloses no market share.")
r.p("**TAM.** The company discloses no TAM estimate and none could be sourced from independent data without "
    "fabricating one, so penetration is not computed. Qualitatively, US hospital real estate is mostly owned by the "
    "systems themselves (non-profits in particular), so the addressable pool is the for-profit, capital-constrained "
    "operator. That is also the weakest credit pool.")

# =========================== STEP 2-3 ===========================
r.h1("2. Routing")
r.p("**A-RE (Track A, Real Estate — healthcare REIT).** Asset-heavy, contractual rents, no growth-metric story. "
    "Primary anchors per the Sector Appendix: **NAV per share and P/FFO**, with Koller DCF as cross-check. "
    "Generic P/E is not used: net income swings by hundreds of millions on impairments and gains.")
r.h1("3. Categorization (Lynch)")
r.p("**Turnaround (failed Stalwart).** NFFO per share went $1.75 (2021) → $1.82 (2022) → $1.59 (2023) → $0.80 (2024) "
    "→ $0.58 (2025) → $0.44 annualised in Q3-26. The dividend went $1.16 → $0.36 with three cuts. Two of the "
    "largest tenants went bankrupt: Steward in 2024 and Prospect in 2025. The thesis today rests on re-tenanted "
    "hospitals ramping rent (HSA, NOR, Honor, Quorum) and on refinancing the debt stack. That is a Lynch "
    "Turnaround, so PEG is not meaningful, and this framework warns against turnarounds that depend on several "
    "things going right at once.")

# =========================== STEP 4 ===========================
r.h1("4. Earnings Quality (Penman)")
r.table(["Measure", "Value", "Read"],
        [["Accrual ratio TTM = (NI − OCF) / avg. assets", "($249.1M − $249.3M) / ~$14.7B = 0.0%",
          "Neutral headline, but NI is $233M of gains (property $163M + debt discount $70M) — persistent NI is far lower"],
         ["Accrual ratio FY2025", "(−$277.0M − $230.8M) / $14.6B = −3.5%", "Impairments made NI < cash"],
         ["Non-GAAP vs cash: NFFO TTM vs OCF TTM", "$344.9M vs $249.3M = 1.38×", "**Penman flag**: NFFO includes ~$150M/yr "
          "straight-line rent that tenants have not paid in cash"],
         ["Straight-line rent receivable", "$700.8M (Dec-24) → $881.5M (Dec-25) → $944.3M (Sep-26)",
          "+34.7% in 21 months while revenue was flat (−2.4% FY25): receivables outgrowing revenue"],
         ["Persistent earnings (TTM)", "NI $249M − gains $233M + impairments ~$95M ≈ $110M",
          "Transitory items are ~55% of reported NI"],
         ["RNOA vs borrowing cost (TTM)", "Op. income + equity income ~$650M / NOA ~$13.3B = 4.9% vs net "
          "borrowing cost $554M / $8.7B = 6.4% (marginal 9.25%)", "Negative spread: leverage subtracts from ROE"],
         ["ROE", "FY25 −6.0%; TTM +5.4% (gain-driven)", "Leverage-driven and noisy"],
         ["Dilution", "Shares 600.9M (FY25 avg.) → 588.9M (4 Nov 2026), −2.0%", "None; buybacks instead"]],
        widths=[2.0, 2.3, 2.3])
r.p("**Margin trend (actual quarterly figures).** NFFO margin was 32.5% / 39.4% / 32.6% / 35.6% / 25.5% from Q3-25 "
    "to Q3-26, and the YoY comparison is down in three of four quarters (see Step 0). Operating margin before "
    "interest is stable at 55.5–55.7% for three quarters. The compression is financial, with interest at 61% of "
    "revenue in Q3-26 vs 56% a year earlier.")
r.p("**Critical estimates.** Impairment tests use Level-3 cap rates; Prospect's California assets were valued at "
    "8.25–8.5% in 2025. The straight-line receivable assumes tenants will pay escalations they are not paying in "
    "cash today, and several tenants are on cash-basis accounting (HSA, Insight, Tenor). The working capital "
    "moving faster than revenue is the $62M of net working-capital loans to HSA in 9M-26 ($12M in Q3). "
    "Management describes these as transition support secured on receivables.")
r.p("**Verdict:** the non-GAAP-vs-cash check triggers the Penman accrual flag, which caps the Compounder verdict at "
    "QUALITY. That is moot here, because the screen already gives TRADE ONLY.")

# =========================== STEP 5 ===========================
r.h1("5. Valuation — NAV (primary) + Koller DCF + Multiples Ladder")
r.h2("WACC construction")
r.table(["Input", "Value", "Source / note"],
        [["Risk-free (10Y UST)", "4.912%", "^TNX close 20 Nov 2026 (pipeline macro_regime.json)"],
         ["ERP", "5.0%", "Same as recent reports (CMI, VST) for comparability"],
         ["Beta", f"1.40 house (raw 1.551)", "yfinance 5-yr monthly; clipped to 0.7–1.4"],
         ["Cost of equity", pct(I["KE"], 2), f"raw-beta {pct(I['KE_RAW'], 2)}"],
         ["Cost of debt", "9.25% pre-tax, no tax shield", "Marginal secured coupon (Aug-2026 notes); REIT pays no US "
          "entity tax. Weighted in-place coupon is 6.82%"],
         ["Weights (market)", f"E {pct(I['E_W'])} / D {pct(I['D_W'])}", f"Market cap {m(I['MCAP'])}; debt principal $9,373M"],
         ["WACC", pct(I["WACC"], 2), f"raw-beta {pct(I['WACC_RAW'], 2)}. Above the 7% floor; inside the 8.5–11% US range"]],
        widths=[1.5, 1.6, 3.5])
r.p("Note: with equity at ~10% of capital, WACC is essentially the cost of secured debt. For a REIT this is a harsh "
    "but honest discount rate: it is what MPT pays today at the margin.", size=8.5)

r.h2("Legacy / debt-like items")
r.table(["Item", "Amount", "Treatment"],
        [["Debt principal (vs book $9,260M net of discount)", "$9,373M", "Deducted at par (going concern repays par)"],
         ["Accounts payable & accrued (incl. accrued coupons, Steward third-party reserve ~$15M)", "$398.7M", "Deducted"],
         ["Obligations to tenants / lease liabilities", "$95.4M", "Deducted (net of $19.1M rent receivable)"],
         ["JV pro-rata third-party debt (MEDIAN, Swiss Medical, Monza, HM)", "$824.5M", "Deducted inside the JV value"],
         ["Straight-line rent receivable", "$944.3M", "Excluded from NAV (non-cash asset)"],
         ["HSA working-capital loans", "$150M", "Valued at 0% / 40% / 80% (Bear/Base/Bull)"],
         ["Other loans ex HSA (incl. Prospect $64M, Insight/Tenor)", "$133M", "Valued at 50% / 75% / 100%"],
         ["Development and capital additions funded, not yet earning", "$529.9M", "Valued at 60% / 85% / 100% of cost"],
         ["Remaining development commitments (NOR ED, HSA garage, seismic)", "not quantified", "Tail risk; $150M/$100M/$50M dev capex in the DCF"],
         ["Securities class action and derivative suits", "not quantified", "Tail risk, not deducted"],
         ["Post-Q3 buyback", "$18.7M", "Deducted from cash"]],
        widths=[3.2, 1.0, 2.4])

r.h2("2027 cash rent build (consolidated, excluding JVs)")
r.table(["Step", "$M / quarter", "Note"],
        [["Q3-26 rent billed + financing-lease income", "205.4", "Excludes straight-line and interest income"],
         ["+ HSA September rent (to a full-contract quarter)", "+10.0", "HSA ~ $120M/yr contractual"],
         ["− Idaho hospitals sold mid-Sep (remaining)", "−5.2", "~$25M/yr at a sub-7% cap rate"],
         ["− Priory rent cut (£11M/yr)", "−3.6", "Effective from Q4 (assumption)"],
         ["+ NOR to 100% of $45M from Dec-26", "+5.6", "Was 50%"],
         ["= Run-rate contractual quarter", f"{I['RUN_Q']:.1f}", f"× 4 = {m(I['CONTRACT_26'])}; +escalators (Base 2.0%) for 2027"]],
        widths=[3.0, 1.0, 2.6])

r.h2("Scenarios — NAV (property cap rate on 2027 NOI; G&A + taxes capitalised; side assets at scenario values)")
nb, nba, nbu = o["nav_Bear"], o["nav_Base"], o["nav_Bull"]
r.table(["Line ($M)", "Bear", "Base", "Bull"],
        [["Contractual rent 2027 (run-rate $849M + escalator 1.5 / 2.0 / 2.5%)", f"{I['CONTRACT_26']*1.015:,.0f}", f"{I['CONTRACT_26']*1.02:,.0f}", f"{I['CONTRACT_26']*1.025:,.0f}"],
         ["HSA collection in 2027", "0%", "50%", "100%"],
         ["Other credit losses / property costs", "−60 / −40", "−15 / −30", "0 / −25"],
         ["= Property NOI 2027", f"{nb['noi']:,.0f}", f"{nba['noi']:,.0f}", f"{nbu['noi']:,.0f}"],
         ["Cap rate", "9.5%", "8.0%", "7.0%"],
         ["Property value", f"{nb['prop_val']:,.0f}", f"{nba['prop_val']:,.0f}", f"{nbu['prop_val']:,.0f}"],
         ["− G&A incl. SBC + cash taxes, capitalised (10× / 8× / 6×)", f"−{nb['corp']:,.0f}", f"−{nba['corp']:,.0f}", f"−{nbu['corp']:,.0f}"],
         ["+ JV equity (JV cap 8.5 / 7.25 / 6.5%, book $1,045M)", f"{nb['side']['jv']:,.0f}", f"{nba['side']['jv']:,.0f}", f"{nbu['side']['jv']:,.0f}"],
         ["+ Operator stakes (book $321M at 50 / 85 / 100%)", f"{nb['side']['opco']:,.0f}", f"{nba['side']['opco']:,.0f}", f"{nbu['side']['opco']:,.0f}"],
         ["+ Loans (mortgage $132M + HSA + other)", f"{nb['side']['loans']:,.0f}", f"{nba['side']['loans']:,.0f}", f"{nbu['side']['loans']:,.0f}"],
         ["+ Development at cost (60 / 85 / 100%)", f"{nb['side']['cip']:,.0f}", f"{nba['side']['cip']:,.0f}", f"{nbu['side']['cip']:,.0f}"],
         ["+ Cash", f"{I['CASH']:,.0f}"] * 1 + [f"{I['CASH']:,.0f}", f"{I['CASH']:,.0f}"],
         ["− Debt − other liabilities", f"−{I['DEBT']+I['OTHER_LIAB']:,.0f}"] + [f"−{I['DEBT']+I['OTHER_LIAB']:,.0f}"] * 2,
         ["= Equity", num(nb['equity']), num(nba['equity']), num(nbu['equity'])],
         ["**Per share (588.9M)**", f"**$0.00** (raw {d(nb['raw_per_sh'])})", f"**{d(NBa)}**", f"**{d(NBu)}**"],
         ["vs price $1.75", "−100%", chg(NBa / P - 1), chg(NBu / P - 1)]],
        widths=[3.0, 1.2, 1.2, 1.2])
r.p("**Named risks behind the Bear.** (1) HSA pays nothing in 2027–28 and is re-let in 2029 at 50% of the old rent. "
    "(2) A second behavioural-health restructuring costs ~$60M/yr (Lifepoint Behavioral at 1.2× coverage, Priory "
    "at 1.4×). (3) Assets get marked at 9.5%, the level for weak-tenant general-acute hospitals. The Bear is harsher "
    "than the mechanical haircut (Base −300 bp), so it is used. **Base**: HSA pays half of contract in 2027, "
    "rising to 85%; Base cap rate 8.0%, below the 8.25–8.5% used for Prospect's California assets in 2025 and "
    "above the \"sub-7%\" achieved on the best US assets sold to investment-grade buyers. **Bull**: full HSA rent, "
    "no further credit losses, 7.0% cap rate (where MPT's own 2026 sales cleared).")

r.h2("Koller FCFF DCF cross-check (2027–2031 explicit; 5 years = narrow-moat CAP)")
rows = []
for s in ["Bear", "Base", "Bull"]:
    dd = o[f"dcf_{s}"]
    rows.append([s, " / ".join(f"{x['fcff']:,.0f}" for x in dd["rows"]), f"{dd['ev']:,.0f}", pct(dd["tv_share"], 0),
                 d(max(dd["raw_per_sh"], 0)) + ("" if dd["raw_per_sh"] >= 0 else f" (raw {d(dd['raw_per_sh'])})")])
r.table(["Scenario", "FCFF 2027–31 ($M)", "EV (consolidated)", "TV share", "Per share"], rows,
        widths=[0.8, 2.6, 1.1, 0.8, 1.3])
r.p(f"Terminal FCFF = NOPLAT (net-lease escalators need no landlord reinvestment); g = 1.5 / 2.0 / 2.5%. WACC "
    f"{pct(I['WACC'], 2)}. Raw-beta WACC {pct(I['WACC_RAW'], 2)}: Base {d(o['dcf_wacc_raw']['Base'])}, Bull "
    f"{d(o['dcf_wacc_raw']['Bull'])}. The DCF Base ({d(DBa)}) sits 6% above the price and 24% above the NAV Base: "
    "it uses the same NOI, but its 9.51% WACC minus 2% growth works out to a 7.5% capitalisation rate on NOI net of "
    "G&A. The NAV deducts G&A at a lower multiple and applies an 8.0% property cap. Both methods put the Base "
    f"near the price. The implied WACC that equates the DCF Base to the price is {pct(o['implied_wacc'], 2)}.")

r.h2("Stress test and break-evens")
r.table(["Test", "Result"],
        [["NAV with every scenario's cap rate +100 bp", f"Bear {d(o['stress']['Bear'])} / Base {d(o['stress']['Base'])} / Bull {d(o['stress']['Bull'])} (raw)"],
         ["DCF at WACC +3 pts (12.51%)", f"Bear {d(o['dcf_wacc_p3']['Bear'])} / Base {d(o['dcf_wacc_p3']['Base'])} / Bull {d(o['dcf_wacc_p3']['Bull'])} (raw)"],
         ["Price-implied property cap rate (Base NOI, HSA 50%)", pct(o["implied_cap"], 2)],
         ["Price-implied cap rate if HSA pays 100%", pct(o["implied_cap_mgmt"], 2)],
         ["Cap rate at which equity = 0 (Base NOI)", pct(o["zero_equity_cap"], 2)],
         ["HSA collection implied by price at an 8.0% cap", pct(o["implied_hsa"], 0)],
         ["Management cost-basis NAV (undepreciated gross real estate at 1.00× / 1.23× cost)",
          f"{d(o['cost_1.00'])} / {d(o['cost_1.23'])} — the \"we sold above cost\" argument; the assets sold were the best ones"]],
        widths=[3.3, 3.3])

r.h2("Sensitivity — NAV per share, cap rate × HSA collection (Base otherwise)")
r.table(["Cap rate", "HSA 0%", "HSA 50%", "HSA 100%"],
        [[k] + [d(v) for v in vals] for k, vals in o["grid_cap_hsa"].items()], widths=[1.2, 1.2, 1.2, 1.2],
        highlight_rows=(2,))
r.h2("Sensitivity — DCF Base per share, WACC × terminal growth")
r.table(["WACC", "g 1.0%", "g 1.5%", "g 2.0%", "g 2.5%"],
        [[k] + [d(v) for v in vals] for k, vals in o["sens_wacc_g"].items()], widths=[1.1, 1.1, 1.1, 1.1, 1.1],
        highlight_rows=(2,))

r.h2("Consensus reconciliation and sanity check")
r.table(["Item", "Consensus (yfinance, 22 Nov 2026)", "Model", "Comment"],
        [["FY2026 revenue", "$1,004.8M (2 analysts; $991.6–1,018.0M)", "9M $761.5M + Q4 ≈ $245M ≈ $1,006M", "In line"],
         ["FY2027 revenue", "$1,049.1M (4 analysts; $1,025–1,073M)", f"Base ≈ {m(o['base_rev27_model'])} (HSA 50%); HSA 100% ≈ {m(o['cons_rev27_model'])}",
          "Consensus needs HSA paying in full — Base sits 7% below; consensus case shown below"],
         ["FY2026 EPS (GAAP)", "$0.34 (1 analyst)", "9M $0.39 incl. gains", "Not meaningful for a REIT"],
         ["FY2027 EPS (GAAP)", "−$0.025 (2; −$0.08 to +$0.03)", "—", "Dispersion > 2× and sign flips: estimates disagree on HSA, not arithmetic"],
         ["NFFO consensus", "not available from yfinance or the searched sources", f"2027E Base {d(A['Base']['nffo_sh'], 2)}, Bull {d(A['Bull']['nffo_sh'], 2)}", "Weakest input — flagged"],
         ["Run-rate split", "Q3-26 revenue × 4 = $1,000.6M", "Consensus FY27 +4.8% above run-rate",
          "Explained by HSA resuming (+$40M), NOR (+$22M), escalators (+$17M) less Priory (−$14M) and Idaho (−$21M)"],
         ["Revisions", "FY27 EPS 0.147 → 0.11 → 0.05 → −0.025 (90/60/30/0 days)", "—", "Falling: Base is drifting toward Bear"]],
        widths=[1.1, 1.9, 1.7, 1.9])
r.p(f"**Consensus case** (HSA 100% from 2027, Base cap rate): NAV {d(o['nav_mgmt']['raw_per_sh'])}. **80% "
    f"haircut row** (consensus-case NOI × 0.8): {d(max(o['cons80'], 0))} (raw {d(o['cons80'])}). The verdict "
    "depends on consensus being right: at 80% the equity is wiped out. Base year 1 uses the lower of consensus "
    "and the Q3 run-rate rebuild, with HSA at 50%.")

r.h2("AFFO and dividend coverage (2027E)")
r.table(["$M", "Bear", "Base", "Bull"],
        [["Property NOI", f"{nb['noi']:,.0f}", f"{nba['noi']:,.0f}", f"{nbu['noi']:,.0f}"],
         ["− Cash G&A (ex SBC) / − cash taxes", "−115 / −40", "−115 / −35", "−115 / −30"],
         [f"+ JV cash distributions / + mortgage interest", f"+{o['jv_dist']:.0f} / +11"] + [f"+{o['jv_dist']:.0f} / +11"] * 2,
         [f"− Cash interest ({m(o['cash_interest'])} run-rate + half-year of the 2027 refinancing at 9.25%)", f"−{o['cash_interest']+18.4:,.0f}"] + [f"−{o['cash_interest']+18.4:,.0f}"] * 2,
         ["= AFFO", num(A['Bear']['affo']), num(A['Base']['affo']), num(A['Bull']['affo'])],
         ["AFFO per share", d(A["Bear"]["per_sh"], 3), d(A["Base"]["per_sh"], 3), d(A["Bull"]["per_sh"], 3)],
         ["Dividend cover at $0.36/yr ($212M)", pct(A["Bear"]["cover"], 0), pct(A["Base"]["cover"], 0), pct(A["Bull"]["cover"], 0)],
         ["P/AFFO at $1.75", "n/m", f"{A['Base']['p_affo']:.0f}×", f"{A['Bull']['p_affo']:.1f}×"]],
        widths=[3.0, 1.2, 1.2, 1.2])
r.p(f"Q3-26 actual AFFO proxy: NFFO $63.8M − straight-line $39.3M + SBC $8.5M + debt-cost amortisation $4.8M = "
    f"${o['affo_q3']:.1f}M ($0.063/share) vs a $0.09 dividend, i.e. 70% cover. Q4 adds a full quarter of the 9.25% "
    "coupon and loses Idaho, Priory and (so far) HSA. Even the Bull case does not cover $0.36. A cut, or a switch to "
    "a stock dividend, is the base expectation. A 20.6% trailing yield shows the market already prices one.")

r.h2("Through-cycle and Sum-of-the-Parts")
r.p("Through-cycle valuation: **not applicable**. MPT is not a Lynch Cyclical; its margin collapse is "
    "tenant-credit-driven, not cyclical. SOTP: the NAV above already is a sum of parts (consolidated net-lease "
    "portfolio + JV real estate + operator stakes + loans + development). The UK book (38.8% of revenue) is "
    "the same business model under a different payer regime, priced through the cap-rate range rather than a "
    "separate multiple.")

r.h2("Multiples Ladder ($ per share; EUR at 1 EUR = 1.097 USD)")
lad = sorted([(v, k) for k, v in o["ladder"].items()] +
             [(NB, "Bear NAV (implied EV/adj. EBITDAre {:.1f}×, P/NFFO 0×)".format(o["impl_Bear"]["ev_ebitda"])),
              (NBa, "Base NAV (implied {:.1f}×, P/NFFO run-rate {:.1f}×)".format(o["impl_Base"]["ev_ebitda"], o["impl_Base"]["p_nffo"])),
              (NBu, "Bull NAV (implied {:.1f}×, P/NFFO {:.1f}×)".format(o["impl_Bull"]["ev_ebitda"], o["impl_Bull"]["p_nffo"])),
              (DBa, "Base DCF"),
              (P, "**Price today (20 Nov 2026): EV/adj. EBITDAre {:.1f}×, EV/cash EBITDAre {:.1f}×, P/NFFO {:.1f}× run-rate / {:.1f}× TTM**".format(
                  o["ev_ebitda_now"], o["ev_cash_ebitda_now"], o["p_nffo_rr"], o["p_nffo_ttm"]))])
r.table(["Anchor", "$ / share", "€ / share"], [[k, d(v), f"€{v/1.097:.2f}"] for v, k in lad], widths=[4.6, 1.0, 1.0])
r.p("Peers (yfinance, 22 Nov 2026; TTM EV/EBITDA): OHI 16.0×, SBRA 19.8×, CTRE 21.0×, DOC 15.9×, HR 15.6×, NHI "
    "13.8×, LTC 21.9×, CHCT 11.7×, UHT 14.0× → median 15.9×. Peer Debt/EBITDA is 3.6–7.1× against MPT's 8.7×. The P/FFO "
    "anchor is Healthpeak (DOC) at 12.6× (Sure Dividend, Aug 2026). No current Nov-2026 P/FFO was found for the "
    "other peers. The own-history row is not comparable: the portfolio shrank from $20.5B to $14.4B of assets and "
    "lost Steward and Prospect, so it is shown for completeness only.", size=8.5)
r.p("**Reading.** On trailing multiples MPT is at the bottom of every ladder: 3–4× NFFO against ~12.6× for a "
    "healthy peer, 11.4× EBITDAre against 15.9×. That cheapness has a cause. NFFO is falling (2027E Base $0.22), "
    "AFFO is collapsing ($0.05 Base, 33× price) and leverage is roughly twice the peers'. The Base NAV ($1.49) sits "
    "between the lowest-peer anchor ($2.17) and 6.1× 2027E NFFO ($1.32), inside the ladder's distressed end. The "
    "peer-median anchors ($4.35–8.59) assume MPT's tenants are as good as Omega's, which the coverage data "
    "contradict.")
r.p("**MoS Gate: NONE** (price $1.75, 20 Nov 2026). Price is above the NAV Base ($1.49) and the DCF Base ($1.85) is "
    "only 6% above price, so there is no margin of safety on the primary anchor. Price is well below the Bull "
    "($7.40), so this is not priced for perfection. It is priced as a coin-flip on HSA and the cap rate.")

# =========================== STEP 6 ===========================
r.h1("6. Mauboussin — Price-Implied Expectations")
r.table(["What the price requires", "Implied", "Evidence / base rate"],
        [["Property cap rate on Base NOI (HSA 50%)", pct(o["implied_cap"], 2), "Own sales: sub-7% (best assets, IG buyers); "
          "Prospect impairment marks 8.25–8.5%; peers' EBITDA yield ~6.3% (15.9×)"],
         ["Cap rate if HSA pays 100%", pct(o["implied_cap_mgmt"], 2), "Plausible for the portfolio average"],
         ["HSA collection at an 8.0% cap", pct(o["implied_hsa"], 0), "HSA paid 0% in Sep-Nov; Ovation in for one month"],
         ["DCF discount rate", pct(o["implied_wacc"], 2), f"House WACC {pct(I['WACC'], 2)}"],
         ["Equity wipe-out cap rate", pct(o["zero_equity_cap"], 2), "Bear cap 9.5% — the equity is out of the money there"]],
        widths=[2.2, 0.9, 3.5])
r.p(f"Re-run at the raw beta (WACC {pct(I['WACC_RAW'], 2)}): DCF Base {d(o['dcf_wacc_raw']['Base'])}, i.e. the "
    "conclusion barely moves with beta. Debt is 90% of capital, so the cost of debt drives the result, not beta.")
r.p("**What has to be true.** For $1.75 to be cheap, two things must hold together. HSA must pay at least ~60% of "
    "contract in 2027, and the market must keep valuing MPT's hospitals at under ~7.9%. On top of that, "
    "refinancing the $2.25B of 3.4–4.6% unsecured notes due 2028–2031 at today's ~9.25% must not overwhelm the "
    "escalators: at 9.25% it costs ~$120M a year more interest, about $0.20 per share. Each is a 50/50 call at "
    "best. The price needs all three.")
r.p(f"**Years of Consensus Priced In.** NFFO consensus is not available. On the model path P/NFFO is "
    f"{o['p_nffo_ttm']:.1f}× TTM, {o['p_nffo_rr']:.1f}× Q3 run-rate and {P/A['Base']['nffo_sh']:.1f}× 2027E Base. "
    "Each is below the ~12.6× peer level, so in the usual sense the market \"pays for no growth\" (≤1 year). The "
    "metric misleads here. The low multiple prices a probable dividend cut and a falling earnings base, not "
    "upside. Revisions are falling (FY27 EPS 0.147 → −0.025 in 90 days).")
r.p("**Moat and CAP.** Moat type: efficient scale and switching costs at the property level. Hospitals are "
    "mission-critical and costly to relocate, and leases are cross-defaulted master leases. But the 2023–26 "
    "record (Steward, Prospect, Priory −18%, HSA) shows the bargaining power sits with the tenant when the tenant "
    "is weak. Narrow moat, CAP 3–7 years, **not currently earned**: cash ROIC (~5.4% = cash EBITDAre $744M / "
    "invested capital $13.9B) is below the 9.51% WACC and the 9.25% marginal debt cost.")

# =========================== STEP 7-8 ===========================
r.h1("7. Fisher — Qualitative Checklist (points the data speak to)")
r.bullets([
    ("#1 Market potential: ", "negative. Capital-constrained; the 10-Q expects no material new investment."),
    ("#5/#6 Margins: ", "NFFO margin 32.5% → 25.5% YoY in Q3; interest 61% of revenue (56% a year ago). Rent cuts "
     "(Priory −18%) and unpaid rent (HSA) show margins are being given back, not defended."),
    ("#11 Competitive edge: ", "specialist hospital underwriting and an international network (Circle, MEDIAN, "
     "Swiss Medical). But the cost of capital is now the worst in the peer group: 9.25% secured vs IG peers at "
     "~5–6%."),
    ("#12 Short- vs long-term: ", "asset sales and a buyback while the dividend is uncovered favour near-term optics "
     "over balance-sheet repair."),
    ("#13 Financing need: ", "$1.2B due within 12 months; an ATM up to $500M and a stock dividend are both named "
     "liquidity options. Future dilution is likely at depressed prices."),
    ("#15 Integrity / disclosure: ", "the founder team (CEO Aldag, CFO Hamner) has run MPT since 2003 and was "
     "repeatedly positive on Steward and Prospect before both failed. A securities class action on the Prospect "
     "disclosures is pending. On the Q3 call management gave no HSA rent date and did not answer the dividend "
     "question. Insider purchases are tiny: one officer bought $9.5K at $4.15 (Aug-26); another sold $5K at $1.55 "
     "(Nov-26)."),
])
r.h1("8. Ilmanen — Factor Read")
r.table(["Factor", "Read"],
        [["Value", "Present on trailing multiples (P/B 0.22×, P/NFFO 3–4×, EV/EBITDAre 11.4× vs 15.9×); absent on NAV "
          "(price > Base) and on 2027E AFFO (33×)"],
         ["Quality", "Absent: ROIC < WACC, 8.7× leverage, 1.6× interest cover, negative ROE 3 of 5 years"],
         ["Momentum", "Strongly negative: −63% since Aug; price $1.75 vs 50-day $2.75 and 200-day $4.31"],
         ["Low beta", "Absent: beta 1.55 (5-yr monthly); 33% of float sold short"]],
        widths=[1.2, 5.4])
r.p("**No overlapping tailwind.** Value on its own, with negative quality and momentum, is the factor signature of a "
    "value trap. The 33% short interest makes short squeezes likely. That is a trading feature, not a thesis.")

# =========================== STEP 9 ===========================
r.h1("9. Quality Compounder Screen (Framework 8)")
r.table(["Criterion", "Pass / Fail", "Number"],
        [["ROIC 5-yr average > 15%", "FAIL", "GAAP ROIC 5.7% / 7.1% / −1.6% / −14.6% / 2.0% (FY21–25); cash ROIC TTM ~5.4%"],
         ["ROIC trend stable/improving", "FAIL", "Fell 2022 → 2024 (Steward, Prospect); 2025–26 recovery is gain-driven"],
         ["Operating margin > 15%", "PASS", "55.7% Q3-26 (structural to triple-net leases, not a moat signal)"],
         ["FCF / net income > 80%", "FAIL", "FY25 NI negative; TTM (OCF − dev.) $204M vs NFFO $345M = 59%"],
         ["Capex intensity < 10%", "FAIL", "Development $45M + acquisitions $61M + HSA loans $62M TTM = 16% of revenue"],
         ["Self-funded, no dilution", "PASS", "No equity issued since 2021; shares 600.9M → 588.9M"],
         ["Management ownership", "FAIL", "Founders still run it, but all D&O = 1.84% (< 3% founder threshold)"],
         ["Buyback discipline", "FAIL", "$18.7M at ~$2.17 vs NAV Base $1.49, at 8.7× leverage with an uncovered dividend"],
         ["M&A discipline", "FAIL", "Impairments $377M (2023), $1,825M (2024), $194M (2025) on Steward/Prospect/operator bets"]],
        widths=[2.0, 0.8, 3.8])
r.p("**2 / 9 → TRADE ONLY.** No structural floor; no long-term, no-stop holding is supported. Thorndike lens: "
    "reinvestment below WACC; acquisitions with recurring write-downs; buybacks when the balance sheet needs the "
    "cash; debt used to fund growth whose returns came in below its cost. All four decisions score poorly.")

# =========================== STEP 10 ===========================
r.h1("10. Sector Appendix — REITs (healthcare / hospitals)")
r.table(["Metric", "MPT (actual)", "Threshold / read"],
        [["FFO per share", "NFFO TTM $0.58; Q3 run-rate $0.44; 2027E Base ~$0.22", "Falling fast"],
         ["AFFO per share", "TTM ~$0.44; Q3 run-rate $0.25; 2027E Base $0.05", "Below the $0.36 dividend"],
         ["P/FFO", f"{o['p_nffo_ttm']:.1f}× TTM / {o['p_nffo_rr']:.1f}× run-rate", "vs ~12.6× (DOC) — distressed level"],
         ["NAV per share", f"Bear $0 / Base {d(NBa)} / Bull {d(NBu)}; P/NAV {P/NBa:.2f}× Base", "Premium to Base NAV"],
         ["Occupancy", "Vacant / re-tenanting < 1% of assets (supp. p.9)", "> 95% strong — but rent collection, not occupancy, is the issue"],
         ["WALT", "87.4% of base rent expires after 2035; Circle to 2050; Priory extendable to 2055", "> 5 yrs: strong"],
         ["Debt / EBITDA", "8.7× (adj. net debt / annualised EBITDAre)", "> 8× = overleveraged (FLAG)"],
         ["LTV", "58.0% total debt / gross assets", "> 55% aggressive (FLAG); covenant 60%"],
         ["Interest coverage", "1.6× adj. EBITDAre / interest; ~1.2× on cash EBITDAre", "< 2× = dividend risk (FLAG)"],
         ["Rate structure", "94% fixed ($8.8B) / 6% floating ($0.6B); marginal cost 9.25%", "Fixed protects; refinancing doesn't"],
         ["Tenant rent coverage (EBITDARM, TTM)", "Total 2.5× → 2.3× → 2.2×; general acute 3.0× → 2.5×; behavioural 1.8× → 1.4×",
          "Declining two quarters running"]],
        widths=[1.6, 2.8, 2.2])
r.p("Rate sensitivity: fixed-rate debt shields today's coupon, but $2.25B of 3.4–4.6% unsecured notes mature in "
    "2028–31 and $5.0B of 7.0–9.25% secured notes are due in 2032. The refinancing path is the rate exposure, and "
    "it runs the wrong way.")

# =========================== STEP 11 ===========================
r.h1("11. Five-Year Ratio Trend Analysis")
ys = [2021, 2022, 2023, 2024, 2025, "TTM"]
def row(lbl, key, f):
    return [lbl] + [("n/m" if R[str(y)][key] is None else f(R[str(y)][key])) for y in ys]
x1 = lambda v: f"{v:.1f}×"
r.table(["Metric", "FY2021", "FY2022", "FY2023", "FY2024", "FY2025", "TTM (Q3-26, price $1.75)"],
        [row("Revenue ($M)", "rev", lambda v: f"{v:,.0f}"),
         row("Revenue growth YoY", "growth", pct),
         ["Gross (property-level) margin", "n/r"] + [pct(R[str(y)]["gm"]) for y in ys[1:]],
         row("EBITDA margin (GAAP)", "ebitda_m", pct),
         row("Net margin", "net_m", pct),
         row("ROE", "roe", pct),
         row("P/E", "pe", x1),
         row("P/S", "ps", x1),
         row("P/B", "pb", lambda v: f"{v:.2f}×"),
         row("EV/Revenue", "ev_rev", x1),
         row("EV/EBITDA", "ev_ebitda", x1),
         row("Debt/Equity", "de", lambda v: f"{v:.2f}"),
         row("Net debt ($M)", "net_cash", lambda v: f"({-v:,.0f})"),
         ["FCF margin (OCF − development)", "n/r"] + [pct(R[str(y)]["fcf_m"]) for y in ys[1:]]],
        widths=[1.7, 0.75, 0.75, 0.75, 0.75, 0.75, 1.15], font=8)
r.p("TTM EBITDA and net margin include $163M of property gains and $70M of debt-discount gain; the TTM EV/EBITDA "
    "of 7.1× is flattered by them (11.4× on adjusted EBITDAre). FY2021 property cost and development capex were "
    "not retrieved from XBRL (n/r). Historical multiples use the year-end price and diluted shares.", size=8)
r.h2("Sector-specific ratios (REIT)")
r.table(["Metric", "FY2021", "FY2022", "FY2023", "FY2024", "FY2025", "TTM"],
        [row("NFFO per share", "nffo", lambda v: f"${v:.2f}"),
         row("P/NFFO (year-end price)", "p_nffo", x1),
         row("Dividend per share (declared)", "dps", lambda v: f"${v:.2f}"),
         row("Payout (DPS / NFFO)", "payout", lambda v: pct(v, 0)),
         ["EBITDA / interest", "3.9×", "3.8×", "1.7×", "2.0×", "1.6×", "1.7× adj. EBITDAre (2.5× GAAP incl. gains)"],
         ["Net debt / EBITDA (GAAP)", "7.6×", "7.4×", "14.1×", "10.1×", "11.3×", "8.7× (adj. EBITDAre)"],
         ["Rent coverage (EBITDARM, total)", "n/r", "n/r", "n/r", "2.4×", "2.6× (TTM 2025)", "2.2× (Q2-26 TTM)"],
         ["Circle % revenue", "n/r", "n/r", "22.3%", "20.7%", "21.9%", "21.9% (Q3)"],
         ["US / UK % revenue", "n/r", "n/r", "46.7 / 40.4", "56.4 / 36.2", "53.3 / 38.4", "52.6 / 38.8 (Q3)"],
         ["Total assets ($B)", "20.5", "19.7", "18.3", "14.3", "15.0", "14.4"]],
        widths=[1.7, 0.75, 0.75, 0.75, 0.75, 0.85, 1.05], font=8)
r.p("**Interpretation.**", size=10)
r.bullets([
    "The NFFO line ($1.82 → $0.58, −68% in three years) is the hard number behind the Turnaround label and behind "
    "Fisher #5/#6. The payout ratio stayed at 55–64% only because the dividend was cut three times alongside it.",
    "P/NFFO compressed from 13.5× to 3.0× while NFFO fell, so the multiple fell faster than the earnings. That is "
    "the market pricing the 2027 drop that the AFFO table quantifies (Mauboussin, Step 6), not a static bargain.",
    "EBITDA/interest fell from 3.9× to 1.6× and net debt/EBITDA rose from 7.4× to 11.3× (8.7× adjusted). Leverage "
    "rose because the business shrank faster than the debt. This is the hard number behind RSK-5 and the "
    "negative RNOA spread in Step 4.",
    "Share count is flat (590 → 589M): MPT protected per-share dilution and paid with balance-sheet risk instead. "
    "That is the trade-off Fisher #13 now inverts, with an ATM and a stock dividend on the table.",
])

# =========================== STEP 12 ===========================
r.h1("12. Final Verdict")
r.callout("⚠ DEFAULT WARNINGS TRIGGERED", WARN + ["Margin: not triggered (NFFO margin down YoY in 3 of 4 quarters, "
                                                 "not consecutive)."])
r.table(["TICKER", "Track", "Category", "F-Score", "F-Rating", "NAV/DCF Bear-Base-Bull", "MoS Gate", "Compounder",
         "AI Impact", "Horizon", "Thesis Invalidation"],
        [["MPT", "A-RE", "Turnaround", f"{FSC:.0f}", "Overvalued", f"$0 / {d(NBa)} / {d(NBu)} (DCF $0 / {d(DBa)} / {d(DBu)})",
          "NONE", "TRADE ONLY (2/9)", "NEUTRAL", "n/a — event-driven 6–18 mo.",
          "HSA unpaid past Q2-27; revolver not replaced by 30 Dec 2026; leverage > 60% covenant; asset sales > 8.5% cap; "
          "another major rent cut"]], font=7.5,
        widths=[0.45, 0.45, 0.6, 0.45, 0.6, 1.0, 0.45, 0.6, 0.5, 0.6, 1.3])
r.table(["Verdict Score component", "Weight", "Score (0–10)", "Why"],
        [["DCF / MoS Gate", "3", f"{SC_DCF:.1f}", "Price between NAV Base ($1.49) and Bull ($7.40)"],
         ["Business quality (Framework 8)", "3", f"{SC_Q:.1f}", "2 / 9 passes"],
         ["Relative value", "2", f"{SC_REL:.1f}", "Bottom of the ladder on trailing multiples, top on 2027E AFFO (33×) → middle"],
         ["Risks (Default Warnings)", "2", f"{SC_RSK:.1f}", "Two warnings triggered (−3 each)"],
         ["**Total**", "", f"**{SCORE:.2f}**", "**RED (< 4.0)**; TRADE ONLY also rules out GREEN"]],
        widths=[1.9, 0.6, 0.9, 3.2])
r.p(f"F-Score (Track A: Value 40 / Quality 40 / Growth 20): Value {F_V} (cheap on multiples, not on NAV or forward "
    f"AFFO), Quality {F_Q} (ROIC < WACC, 8.7× leverage, Penman flag), Growth {F_G} (revenue +10.5% TTM from "
    f"re-tenanting, NFFO/share −28% in 2025 and falling) → **{FSC:.0f}, Overvalued**. Here \"Overvalued\" "
    "means fundamentally weak on the track's metrics, not expensive on book value. Did the warnings change the "
    "colour? No: the score is below 4.0 even before the risk component, and TRADE ONLY independently rules out "
    "GREEN.", size=9)
r.p("**Summary.** In my opinion, this is the profile of a value trap with a real option attached. Two Default "
    "Warnings fire (customer concentration: Circle 21.9%, top five 58%; FY27 estimates cut from $0.05 to −$0.025 "
    "in 30 days), and the margin squeeze sits just below the trigger. At $1.75 the shares trade 17% above a Base "
    f"NAV of {d(NBa)} that already assumes HSA pays half its rent and hospitals are worth an 8% cap rate. Equity is "
    "worth zero at 8.8%, and around $7 only if HSA pays in full, credit losses stop and assets clear at 7%. For the "
    "thesis to work, HSA must resume rent under Ovation, the new revolver and the 2027 refinancing must close "
    "without another step-up in cost, and asset sales must keep clearing at or below ~7.5% so that 9.25% secured "
    "debt can be repaid. The single event most likely to change the verdict is HSA paying full contractual rent "
    f"for two consecutive quarters together with the step-two refinancing closing. That moves the Base NAV to "
    f"~{d(o['nav_mgmt']['raw_per_sh'])} and dividend coverage toward the Bull case. Until then the dividend is "
    "funded by asset sales, and a cut or a stock dividend is the base expectation. TRADE ONLY: this belongs to the "
    "short-term toolkit, not to a no-stop long-term position. This is not a financial advice, just my view.")

# =========================== STEP 13 ===========================
r.h1("13. Investment Checklist Scorecard (side output — not a gate)")
CL = {
 "Pre-investimento": [
  ("PRE-1", "Research done (calls, deck, 10-K)", "✓", "10-K FY25, 10-Q Q3-26, Q3 call transcript, supplemental, DEF 14A read (Step 0)"),
  ("PRE-2", "Bear case / pre-mortem", "✓", "Named-risk Bear: HSA 0%, behavioural restructuring, 9.5% cap → equity $0 (Step 5)"),
  ("PRE-3", "Key drivers understood", "✓", "Rent collection, cap rate, cost of debt; each 25 bp ≈ $0.49/share (Step 5)"),
  ("PRE-4", "Differentiated view", "✗", "Base NAV $1.49 ≈ price; implied cap 7.87% ≈ Base 8.0% — no edge vs market"),
  ("PRE-5", "Favourable risk-reward (probabilistic)", "✗", "Bear $0 / Base $1.49 / Bull $7.40: a ~1-in-3 wipe-out against a low-probability multi-bagger"),
  ("PRE-6", "Catalyst identified", "✓", "New revolver (by 30 Dec 2026), HSA rent, 2027 refinancing, dividend decision"),
  ("PRE-7", "Disconfirming information known", "✓", "Thesis Invalidation list (Step 12)"),
  ("PRE-8", "Better than adding to holdings", "✗", "TRADE ONLY (2/9) — no long-term case"),
  ("PRE-9", "Would buy after a −50% drop", "✗", "A further −50% would most likely signal equity impairment, not opportunity"),
  ("PRE-10", "Not a value trap / improbable turnaround", "✗", "P/NFFO 3–4× with NFFO $1.82 → $0.58 → ~$0.22E; turnaround-dependent"),
 ],
 "Business Model ed Economics": [
  ("BM-1", "Target customer & value proposition", "✓", "Capital-constrained hospital operators; sale-leaseback liquidity (Step 1)"),
  ("BM-2", "Revenue model & mix", "✓", "Rent 78%, straight-line 14%, fin. leases 4%, interest 4%; US 52.6 / UK 38.8% (Step 0)"),
  ("BM-3", "Granular cost structure", "✓", "Q3: interest 61% of revenue, D&A 28%, G&A 12%, property 5%"),
  ("BM-4", "Operating leverage", "✓", "Fixed interest + G&A: $10M of rent = ~$0.017/share AFFO; highly levered to collections"),
  ("BM-5", "Go-to-market", "✓", "Direct sale-leaseback/acquisition financing with operators and sponsors; head of global acquisitions"),
  ("BM-6", "Unused pricing power", "✗", "Rents being cut (Priory −18%), HSA unpaid; coverage 2.5× → 2.2×"),
  ("BM-7", "Strategic partners & resources", "✓", "JV partners (MEDIAN 50%, Swiss Medical 48.5%, Monza 50%, HM 45%); Ovation at HSA"),
 ],
 "Unit Economics e KPI": [
  ("UE-1", "Unit economics good & improving", "✗", "Tenant coverage falling: total 2.5× → 2.2×, behavioural 1.8× → 1.4×"),
  ("UE-2", "3–4 KPIs trended", "✓", "Cash rent, EBITDARM coverage, net debt/EBITDAre, NFFO/share (Steps 0, 10, 11)"),
  ("UE-3", "Cash-flow cycle", "✓", "OCF TTM $249M vs dividends $212M vs cash interest $537M; straight-line $150M non-cash"),
  ("UE-4", "ROIC / ROIIC high & rising", "✗", "Cash ROIC ~5.4% vs WACC 9.51%; new debt at 9.25% > asset yields"),
  ("UE-5", "Capital intensity", "✓", "Analysed: dev. + acquisitions + tenant loans ≈ 16% of revenue (Step 9)"),
  ("UE-6", "Incremental margins", "✗", "Q3 YoY: revenue +$12.6M vs interest +$20.7M → negative incremental NFFO"),
  ("UE-7", "Gross profit vs marketing growth", "N/A", "No marketing spend in a net-lease REIT"),
 ],
 "Strategia e Risorse": [
  ("STR-1", "Strategy understood", "✓", "Deleverage via asset sales and secured refinancing; no new investment"),
  ("STR-2", "Value chain researched", "✓", "Landlord → operator → payers (Medicare/Medicaid, NHS, insurers)"),
  ("STR-3", "Value-chain evolution", "?", "No evidence found"),
  ("STR-4", "Vertical integration", "✓", "Owns stakes in operators ($321M) and lends to tenants ($283M) — partial integration"),
  ("STR-5", "Industry key success factors", "✓", "Tenant underwriting + cost of capital; MPT's 9.25% vs peers' ~5–6% is a disadvantage"),
  ("STR-6", "Monopoly / structure with high returns", "✗", "Competitive capital market; returns below WACC"),
  ("STR-7", "Rational conduct of players", "?", "Not evidenced"),
  ("STR-8", "High barriers to entry", "✗", "Any capital provider can do sale-leasebacks; MPT's specialism is not a barrier"),
  ("STR-9", "Five forces favourable", "✗", "Tenant bargaining power high (rent cuts); substitutes = private capital"),
  ("STR-10", "Highest-value resources", "✓", "Hospital real estate, international operator network, IG buyers paying sub-7% for best assets"),
 ],
 "Power Dynamics": [
  ("PD-1", "Strategic inflection", "✓", "Refinancing to 2028, HSA under Ovation, dividend decision pending"),
  ("PD-2", "Life-cycle stage", "✓", "Mature / shrinking: assets $20.5B (2021) → $14.4B"),
  ("PD-3", "Competitor set", "✓", "OHI, WELL, VTR, DOC, SBRA, CTRE + private sale-leaseback capital"),
  ("PD-4", "Why not a commodity", "✗", "Capital is a commodity; only niche hospital expertise differentiates"),
  ("PD-5", "Powers analysed (benefit + barrier)", "✓", "Analysed: none identified (Step 6)"),
  ("PD-6", "Main Power identified", "✗", "None"),
  ("PD-7", "Cost structure & pricing vs competitors", "✓", "Marginal debt 9.25% vs IG peers; Debt/EBITDA 8.7× vs 3.6–7.1×"),
  ("PD-8", "Moat analysed with contrary evidence", "✓", "Claimed mission-critical moat contradicted by Steward/Prospect/Priory/HSA outcomes"),
  ("PD-9", "Multi-business corporate strategy", "N/A", "Single segment"),
 ],
 "Check dei Poteri": [
  ("POW-1", "Unique resources", "✗", "None exclusive"),
  ("POW-2", "Counter-positioning", "✗", "None"),
  ("POW-3", "Switching costs", "✗", "Hospitals are costly to move, yet tenants still won rent cuts — no landlord power"),
  ("POW-4", "Network economies", "✗", "None"),
  ("POW-5", "Scale economies", "✗", "Largest hospital landlord, but the highest cost of capital in the group"),
  ("POW-6", "Branding", "✗", "None"),
  ("POW-7", "Process power", "✗", "Underwriting record (Steward, Prospect, HSA) argues against it"),
 ],
 "Valutazione": [
  ("VAL-1", "TAM researched", "?", "No company or sourced independent TAM"),
  ("VAL-2", "Market share", "?", "Not disclosed"),
  ("VAL-3", "Implications of assumptions (invert)", "✓", "Price implies a 7.87% cap / 60% HSA collection (Step 6)"),
  ("VAL-4", "Base rates checked", "✓", "NFFO/share −68% FY22–25; three dividend cuts since 2023"),
  ("VAL-5", "Organic vs acquired growth", "✓", "9M revenue +8.5% from re-tenanting ramps, not acquisitions"),
  ("VAL-6", "Reason revenue keeps growing", "✗", "2% escalators offset by asset sales and rent cuts; FY27 consensus needs HSA"),
  ("VAL-7", "Costs analysed incl. future dynamics", "✓", "Interest +15.6% YoY; refinancing adds ~$37M (2027s) and ~$120M (2028–31)"),
  ("VAL-8", "Working-capital/capex efficiency can improve", "✗", "Tenant loans rising ($62M to HSA in 9M-26)"),
  ("VAL-9", "IRR / intrinsic value estimated", "✓", "NAV $0 / $1.49 / $7.40; DCF $0 / $1.85 / $5.29"),
  ("VAL-10", "Common errors avoided", "✓", "TV discounted; g < WACC; straight-line excluded; JV debt netted; debt at par"),
  ("VAL-11", "Value possible, plausible, probable", "✗", "Bull needs a 7% cap + full HSA + zero losses at once: possible, not probable"),
 ],
 "Opzionalità": [
  ("OPT-1", "Resources enable expansion", "✗", "10-Q: no material new investments foreseeable"),
  ("OPT-2", "Comparable products researched", "?", "Not applicable / not found"),
  ("OPT-3", "Differentiated competence for new lines", "✗", "None evidenced"),
  ("OPT-4", "Hidden value lines", "✓", "Listed stakes: Infracore (48.5% JV + equity), Aevis ($72.6M marked to market)"),
  ("OPT-5", "Traction of launched options", "✓", "Infracore IPO (Jul-26) returned ~$135M to MPT"),
 ],
 "Management e Governance": [
  ("MGT-1", "Organisation & key roles", "✓", "Founder CEO Aldag and co-founder CFO Hamner since 2003; 121 employees"),
  ("MGT-2", "DEF 14A incentives reviewed", "✓", "EBITDA/strategic-transaction awards with TSR modifier; stock-price awards unearned; large Jan-26 grants (CEO 2.1M shares)"),
  ("MGT-3", "Clean governance / low turnover", "✗", "Securities class action (Prospect) pending; derivative suits"),
  ("MGT-4", "Founder-led / aligned skin in the game", "✗", "Founder-led, but all D&O own 1.84%"),
  ("MGT-5", "Interviews / integrity", "?", "Not reviewed beyond the Q3 call"),
  ("MGT-6", "Culture (Glassdoor/Reddit)", "?", "Not checked"),
  ("MGT-7", "Unionised workforce", "✓", "None under collective bargaining (10-K)"),
  ("MGT-8", "Long-term behaviour", "✗", "Buyback at 8.7× leverage; dividend kept via asset sales"),
  ("MGT-9", "Operational excellence", "✗", "Steward, Prospect, HSA failures; $2.4B impairments 2023–25"),
  ("MGT-10", "Takes innovative competitors seriously", "?", "No evidence either way"),
  ("MGT-11", "Value-creating capital allocation", "✗", "Operator investments and loans written down repeatedly"),
 ],
 "Rischi": [
  ("RSK-1", "Risk factors read", "✓", "10-K summary risk factors (Step 0)"),
  ("RSK-2", "No excessive concentration", "✗", "Circle 21.9%, top five 58.1%; UK 38.8% of revenue on NHS budgets"),
  ("RSK-3", "Cyclicality / seasonality understood", "✓", "Not cyclical; credit-driven; no seasonality"),
  ("RSK-4", "No accounting red flags", "✗", "Straight-line receivable +34.7% in 21 months; NFFO 1.38× OCF"),
  ("RSK-5", "Leverage manageable", "✗", "8.7× net debt/EBITDAre; 1.6× interest cover; 58% debt/gross assets"),
  ("RSK-6", "Goodwill moderate, acquisitions worked", "✗", "No goodwill, but $2.4B of impairments on failed tenant bets"),
  ("RSK-7", "Not a fad", "✓", "Hospital demand is durable"),
  ("RSK-8", "No tech debt (tech companies)", "N/A", "Not a tech company"),
  ("RSK-9", "No bureaucratic entropy", "?", "121 employees; no evidence of entropy"),
 ],
}
tot = {"✓": 0, "✗": 0, "?": 0, "N/A": 0}
summary = []
for cat, items in CL.items():
    c = {"✓": 0, "✗": 0, "?": 0, "N/A": 0}
    for it in items:
        c[it[2]] += 1
    for k in tot:
        tot[k] += c[k]
    summary.append([cat, c["✓"], c["✗"], c["?"], c["N/A"], f"{c['✓']}/{len(items)}"])
n_items = sum(len(v) for v in CL.values())
summary.append(["**Totale**", tot["✓"], tot["✗"], tot["?"], tot["N/A"], f"**{tot['✓']}/{n_items}**"])
r.table(["Categoria", "✓", "✗", "?", "N/A", "Score"], summary, widths=[2.4, 0.6, 0.6, 0.6, 0.6, 0.9])
cov = (tot["✓"] + tot["✗"]) / (n_items - tot["N/A"])
r.p(f"Coverage = (✓ + ✗) / (86 − N/A) = {tot['✓'] + tot['✗']} / {n_items - tot['N/A']} = {pct(cov, 0)}. Coverage is "
    "high, so the low score reflects the company, not missing information.", size=9)
for cat, items in CL.items():
    r.h2(cat)
    r.table(["ID", "Check", "Mark", "Evidence"], [list(x) for x in items], widths=[0.6, 1.9, 0.5, 3.6], font=8)
worst = max(CL.items(), key=lambda kv: sum(1 for x in kv[1] if x[2] == "✗"))
pre_rsk_x = [x[0] for k in ("Pre-investimento", "Rischi") for x in CL[k] if x[2] == "✗"]
pows = [x[0] for x in CL["Check dei Poteri"] if x[2] == "✓"]
r.p(f"**Weakest category:** {worst[0]} ({sum(1 for x in worst[1] if x[2] == '✗')} ✗).")
r.p(f"**✗ in PRE and RSK:** {', '.join(pre_rsk_x)}.")
r.p(f"**Powers present:** {', '.join(pows) if pows else 'none identified'}.")

r.save(OUT)
print("saved", OUT, "| score", round(SCORE, 2), "| checklist", tot, "coverage", round(cov, 3))
