"""Medical Properties Trust (MPT) — NAV (primary REIT anchor), Koller FCFF DCF cross-check, AFFO / dividend
coverage, multiples ladder, PIE, 5-yr ratios.
Inputs: 10-K FY2025 (filed 26 Feb 2026), 10-Q Q3-2026 (filed 6 Nov 2026), Q3-26 release + supplemental (8-K 29 Oct 2026,
ex99.1/99.2), Q1/Q2-26 and Q4-25 releases, Q3-26 call transcript (FactSet, 29 Oct 2026), DEF 14A (13 Apr 2026),
SEC XBRL companyfacts, yfinance 22 Nov 2026 (last close 20 Nov 2026 = $1.75). $ millions unless stated.
Run:  python3 long_term_analysis/mpt_model_2026-11-22.py [out.json]
"""
import json
import sys

PRICE = 1.75                      # 20 Nov 2026 close (yfinance); 52w range 1.48-6.47
SH = 588.9                        # 10-Q cover: shares outstanding 4 Nov 2026 (after 8.6M post-Q3 buyback)
MCAP = PRICE * SH
GBPUSD, EURUSD = 1.3086, 1.097    # 20 Nov 2026

# ---- Balance sheet, 30 Sep 2026 (10-Q / supplemental p.8, p.18) ----
DEBT = 9372.9                     # principal (excl. $112.7M net discount / issue costs)
CASH = 599.3 - 18.7               # 30 Sep cash less post-Q3 buyback ($18.7M); 10-Q: "~$0.6B at 4 Nov 2026"
OTHER_LIAB = 398.7 + 95.4 - 19.1  # AP & accrued (incl. accrued coupons, Steward reserve ~$15M) + tenant/lease obligations - rent receivable
CIP_COST = 529.9                  # cash funded for development / capital additions not yet earning (supp. p.19)
JV_NOI_Q = 40.630 - 1.731 - 0.734 - 1.256   # MPT pro-rata JV revenue - property - G&A - taxes, Q3-26 (supp. p.18)
JV_NET_OTHER = 72.4 + 113.8 - 824.5 - 161.1  # JV cash + other assets - third-party debt - other liabilities (pro rata)
JV_BOOK = 1045.5
OPCO_BOOK = 320.7                 # Swiss Medical Network 187.3, Aevis 72.6, Priory 44.9, Aspris 15.9
MORTGAGE_LOANS = 131.7
HSA_LOANS = 150.0                 # working-capital loans to HSA (call: "about $150 million")
OTHER_LOANS_EX_HSA = 283.0 - HSA_LOANS

# ---- 2027 contractual cash rent, consolidated (ex JV) -------------------------------------------
# Q3-26 rent billed 195.3 + financing-lease income 10.1 = 205.4
# + HSA September rent not paid (~$10M), - Idaho sold mid-Sep (~$25M/yr at sub-7% cap; Q3 already lost 1.1)
# - Priory rent cut GBP 11M/yr from Q4 (agreed in Q3), + NOR to 100% of $45M from Dec-26 (was 50%)
RUN_Q = 205.4 + 10.0 - (25.0 / 4 - 1.1) - 11.0 * GBPUSD / 4 + 45.0 / 2 / 4
CONTRACT_26 = RUN_Q * 4
HSA_RENT = 120.0                  # ~$10M per month (10-Q: September rent ~ $10M)
YEARS = [2027, 2028, 2029, 2030, 2031]

SCEN = {
    # escalator, HSA collection path, other credit loss (yr1, $M), property cost, G&A incl. SBC, cash taxes,
    # property cap rate, JV cap rate, opco %, HSA-loan %, other loans %, CIP %, G&A capitalisation multiple, g
    "Bear": dict(esc=0.015, hsa=[0.0, 0.0, 0.5, 0.5, 0.5], credit=60, prop=40, ga=150, tax=40, cap=0.095,
                 jvcap=0.085, opco=0.5, hsa_loan=0.0, oth_loan=0.5, cip=0.6, ga_mult=10, g=0.015,
                 dev=[150, 100, 50, 50, 50]),
    "Base": dict(esc=0.020, hsa=[0.5, 0.75, 0.85, 0.85, 0.85], credit=15, prop=30, ga=140, tax=35, cap=0.080,
                 jvcap=0.0725, opco=0.85, hsa_loan=0.4, oth_loan=0.75, cip=0.85, ga_mult=8, g=0.020,
                 dev=[150, 100, 50, 50, 50]),
    "Bull": dict(esc=0.025, hsa=[1.0, 1.0, 1.0, 1.0, 1.0], credit=0, prop=25, ga=125, tax=30, cap=0.070,
                 jvcap=0.065, opco=1.0, hsa_loan=0.8, oth_loan=1.0, cip=1.0, ga_mult=6, g=0.025,
                 dev=[150, 100, 50, 50, 50]),
}
JV_CASH_FACTOR = 0.90             # JV revenue includes straight-line rent; haircut to cash


def side_assets(s, jvcap=None):
    jvcap = s["jvcap"] if jvcap is None else jvcap
    jv = JV_NOI_Q * 4 * JV_CASH_FACTOR / jvcap + JV_NET_OTHER
    return dict(jv=jv, opco=OPCO_BOOK * s["opco"],
                loans=MORTGAGE_LOANS + HSA_LOANS * s["hsa_loan"] + OTHER_LOANS_EX_HSA * s["oth_loan"],
                cip=CIP_COST * s["cip"], cash=CASH)


def noi27(s, hsa=None):
    rent = CONTRACT_26 * (1 + s["esc"])
    h = s["hsa"][0] if hsa is None else hsa
    return rent - HSA_RENT * (1 + s["esc"]) * (1 - h) - s["credit"] - s["prop"]


def nav(name, cap=None, hsa=None, ga_mult=None, jvcap=None):
    s = SCEN[name]
    cap = s["cap"] if cap is None else cap
    gm = s["ga_mult"] if ga_mult is None else ga_mult
    n = noi27(s, hsa)
    prop_val = n / cap
    corp = (s["ga"] + s["tax"]) * gm
    sa = side_assets(s, jvcap)
    eq = prop_val - corp + sum(sa.values()) - DEBT - OTHER_LIAB
    return dict(noi=n, prop_val=prop_val, corp=corp, side=sa, equity=eq, per_sh=max(eq, 0) / SH, raw_per_sh=eq / SH)


# ---- WACC (house rule: beta clipped 0.7-1.4) ----
RF, ERP = 4.912, 5.0              # ^TNX 20 Nov 2026 (pipeline macro_regime.json); ERP as in prior reports
BETA_RAW = 1.551                  # yfinance 5y monthly
BETA = min(max(BETA_RAW, 0.7), 1.4)
KE = (RF + BETA * ERP) / 100
KD = 0.0925                       # marginal secured cost: 9.25% senior secured notes due 2032, Aug 2026
TAX = 0.0                         # REIT: no entity-level US tax shield (foreign taxes are in the cash flows)
V = MCAP + DEBT
WACC = MCAP / V * KE + DEBT / V * KD * (1 - TAX)
KE_RAW = (RF + BETA_RAW * ERP) / 100
WACC_RAW = MCAP / V * KE_RAW + DEBT / V * KD


def dcf(name, wacc=None, g=None, esc=None):
    """Koller FCFF on consolidated net-lease cash flow; JV / opco / loans / CIP / cash added at scenario values.
    Net-lease escalators need no landlord reinvestment, so terminal FCFF = NOPLAT (development funded separately
    in explicit years at an 8% initial yield)."""
    s = dict(SCEN[name])
    if esc is not None:
        s["esc"] = esc
    wacc = WACC if wacc is None else wacc
    g = s["g"] if g is None else g
    pv, rows, dev_noi = 0.0, [], 0.0
    rent = CONTRACT_26
    for i, y in enumerate(YEARS):
        rent = rent * (1 + s["esc"])
        hsa_cash = HSA_RENT * (1 + s["esc"]) ** (i + 1) * s["hsa"][i]
        hsa_contract = HSA_RENT * (1 + s["esc"]) ** (i + 1)
        credit = s["credit"] * (1 + s["esc"]) ** i
        noi = rent - hsa_contract + hsa_cash - credit - s["prop"] + dev_noi
        ga = (s["ga"] + s["tax"]) * (1.02 ** i)
        f = noi - ga - s["dev"][i]
        pv += f / (1 + wacc) ** (i + 1)
        rows.append(dict(year=y, noi=noi, corp=ga, dev=s["dev"][i], fcff=f))
        dev_noi += s["dev"][i] * 0.08
    f_t = (rows[-1]["noi"] * (1 + g) - rows[-1]["corp"] * (1 + g))
    tv = f_t / (wacc - g)
    pv_tv = tv / (1 + wacc) ** len(YEARS)
    ev = pv + pv_tv
    sa = side_assets(s)
    eq = ev + sum(sa.values()) - DEBT - OTHER_LIAB
    return dict(rows=rows, ev=ev, tv_share=pv_tv / ev, equity=eq, per_sh=max(eq, 0) / SH, raw_per_sh=eq / SH,
                implied_cap=rows[0]["noi"] / ev)


def solve(fn, lo, hi, target, increasing=True, n=90):
    for _ in range(n):
        mid = (lo + hi) / 2
        if (fn(mid) > target) == increasing:
            hi = mid
        else:
            lo = mid
    return mid


out = {"inputs": dict(PRICE=PRICE, SH=SH, MCAP=MCAP, DEBT=DEBT, CASH=CASH, OTHER_LIAB=OTHER_LIAB, RUN_Q=RUN_Q,
                      CONTRACT_26=CONTRACT_26, KE=KE, WACC=WACC, BETA=BETA, BETA_RAW=BETA_RAW, KD=KD,
                      E_W=MCAP / V, D_W=DEBT / V, KE_RAW=KE_RAW, WACC_RAW=WACC_RAW, JV_NOI=JV_NOI_Q * 4,
                      EV_MKT=MCAP + DEBT - CASH)}
print(f"Mcap {MCAP:,.0f} | debt {DEBT:,.0f} | cash {CASH:,.0f} | 2026 run-rate contractual rent {CONTRACT_26:,.0f}")
print(f"Ke {KE:.2%} (beta {BETA}) | WACC {WACC:.2%} (E {MCAP/V:.1%}) | raw-beta WACC {WACC_RAW:.2%}")

for s in SCEN:
    n = nav(s); d = dcf(s)
    out[f"nav_{s}"] = n; out[f"dcf_{s}"] = d
    print(f"\n== {s}: NOI27 {n['noi']:,.0f} -> prop {n['prop_val']:,.0f} - corp {n['corp']:,.0f} "
          f"+ side {sum(n['side'].values()):,.0f} => equity {n['equity']:,.0f} = ${n['raw_per_sh']:.2f}")
    print(f"   DCF EV {d['ev']:,.0f} (TV {d['tv_share']:.0%}) equity {d['equity']:,.0f} = ${d['raw_per_sh']:.2f}")
    for r in d["rows"]:
        print(f"   {r['year']} NOI {r['noi']:,.0f} corp {r['corp']:,.0f} dev {r['dev']} FCFF {r['fcff']:,.0f}")

# Consensus-style case: management's ">$1.0B portfolio cash rent in 2027" (incl. JV pro rata) with HSA paying in full
out["nav_mgmt"] = nav("Base", hsa=1.0)
print(f"\nManagement case (HSA 100%, base cap): ${out['nav_mgmt']['raw_per_sh']:.2f}")

# Cost-basis NAV (management's "sold above cost" argument): undepreciated gross real estate at 1.0x / 1.23x
GROSS_RE = 12437.2
for k, mult in [("cost_1.00", 1.0), ("cost_1.23", 1.23)]:
    eq = GROSS_RE * mult + JV_BOOK + OPCO_BOOK + 283.0 + CASH - DEBT - OTHER_LIAB - (SCEN["Base"]["ga"] + SCEN["Base"]["tax"]) * 8
    out[k] = eq / SH
print(f"Cost-basis NAV: 1.00x ${out['cost_1.00']:.2f} | 1.23x ${out['cost_1.23']:.2f}")

# Stress + break-evens
out["stress"] = {s: nav(s, cap=SCEN[s]["cap"] + 0.01)["raw_per_sh"] for s in SCEN}
out["implied_cap"] = solve(lambda c: nav("Base", cap=c)["equity"], 0.05, 0.12, MCAP, increasing=False)
out["implied_cap_mgmt"] = solve(lambda c: nav("Base", cap=c, hsa=1.0)["equity"], 0.05, 0.12, MCAP, increasing=False)
out["implied_hsa"] = solve(lambda h: nav("Base", hsa=h)["equity"], -3, 3, MCAP)
out["zero_equity_cap"] = solve(lambda c: nav("Base", cap=c)["equity"], 0.05, 0.12, 0, increasing=False)
out["implied_wacc"] = solve(lambda w: dcf("Base", wacc=w)["equity"], 0.06, 0.14, MCAP, increasing=False)
out["dcf_wacc_raw"] = {s: dcf(s, wacc=WACC_RAW)["raw_per_sh"] for s in SCEN}
out["dcf_wacc_p1"] = {s: dcf(s, wacc=WACC + 0.01)["raw_per_sh"] for s in SCEN}
out["dcf_wacc_p3"] = {s: dcf(s, wacc=WACC + 0.03)["raw_per_sh"] for s in SCEN}
print(f"Price-implied cap rate (Base NOI): {out['implied_cap']:.2%} | (HSA 100%): {out['implied_cap_mgmt']:.2%} "
      f"| zero-equity cap {out['zero_equity_cap']:.2%} | implied HSA collection at 8% cap {out['implied_hsa']:.0%}"
      f" | DCF implied WACC {out['implied_wacc']:.2%}")

# Sensitivity: NAV per share, cap rate x HSA collection
grid = {}
for c in [0.070, 0.075, 0.080, 0.085, 0.090, 0.095]:
    grid[f"{c:.2%}"] = [round(nav("Base", cap=c, hsa=h)["raw_per_sh"], 2) for h in [0.0, 0.5, 1.0]]
out["grid_cap_hsa"] = grid
sens = {}
for w in [0.085, 0.09, WACC, 0.10, 0.105, 0.11]:
    sens[f"{w:.2%}"] = [round(dcf("Base", wacc=w, g=g)["raw_per_sh"], 2) for g in [0.01, 0.015, 0.02, 0.025]]
out["sens_wacc_g"] = sens
print("NAV grid cap x HSA(0/50/100%)"); [print(" ", k, v) for k, v in grid.items()]
print("DCF Base WACC x g (1/1.5/2/2.5%)"); [print(" ", k, v) for k, v in sens.items()]

# ---- Cash interest run-rate (coupon x principal, 30 Sep 2026) ----
SOFR_PLUS = 0.041 + 0.0225
DEBT_TBL = [("Secured revolver (SOFR+225, Dec-26/Jun-27)", 383.3, SOFR_PLUS),
            ("Secured term loan (Jun-27)", 200.0, SOFR_PLUS),
            ("GBP secured term loan 2034 (rate assumed)", 837.5, 0.065),
            ("5.000% unsecured 2027", 665.4, 0.05), ("3.692% GBP unsecured 2028", 596.3, 0.03692),
            ("4.625% unsecured 2029", 581.2, 0.04625), ("3.375% GBP unsecured 2030", 388.7, 0.03375),
            ("3.500% unsecured 2031", 687.5, 0.035), ("7.000% EUR secured 2032", 1133.0, 0.07),
            ("8.500% secured 2032", 1500.0, 0.085), ("9.250% secured 2032", 2400.0, 0.0925)]
INT = sum(p * r for _, p, r in DEBT_TBL)
out["debt_tbl"] = DEBT_TBL; out["cash_interest"] = INT
REFI_27 = (665.4 + 200.0) * (0.0925 - 0.05)    # step two at the Aug-26 secured coupon
print(f"Cash coupon run-rate {INT:,.0f} ({INT/DEBT:.2%}); refi of 2027s at 9.25% adds ~{REFI_27:,.0f}")

# ---- AFFO / dividend coverage, 2027E ----
JV_DIST = (JV_NOI_Q * 4 * JV_CASH_FACTOR) - 824.5 * 0.0778   # JV interest 16.0/q on 824.5 ~ 7.8%
INT_INC = MORTGAGE_LOANS * 0.08
GA_CASH = 115.0                   # G&A ex share-based comp (Q1-Q3 26 cash G&A ~$29-31M/q)
DIV = 0.36 * SH
affo = {}
for s in SCEN:
    sc = SCEN[s]
    a = noi27(sc) - GA_CASH - sc["tax"] + JV_DIST + INT_INC - (INT + REFI_27 * 0.5)
    affo[s] = dict(affo=a, per_sh=a / SH, cover=a / DIV)
out["affo27"] = affo; out["jv_dist"] = JV_DIST; out["div_total"] = DIV
# NFFO-equivalent 2027E (adds back straight-line rent, deducts normalised SBC and debt-cost amortisation)
for s in SCEN:
    affo[s]["nffo_sh"] = (affo[s]["affo"] + 150.0 - 34.0 - 20.0) / SH
    affo[s]["p_affo"] = PRICE / affo[s]["per_sh"] if affo[s]["per_sh"] > 0 else None
# Consensus case = HSA paying 100% (consensus FY27 revenue $1,049M needs it); 80% haircut on that NOI
mg = SCEN["Base"]
out["cons80"] = (noi27(mg, 1.0) * 0.8 / mg["cap"] - (mg["ga"] + mg["tax"]) * mg["ga_mult"]
                 + sum(side_assets(mg).values()) - DEBT - OTHER_LIAB) / SH
out["cons_rev27_model"] = noi27(mg, 1.0) + mg["prop"] + 150.0 + 36.0
out["base_rev27_model"] = noi27(mg) + mg["prop"] + 150.0 + 36.0
print(f"Consensus @80% NOI: ${out['cons80']:.2f} | model FY27 revenue base {out['base_rev27_model']:,.0f} "
      f"/ HSA-100% {out['cons_rev27_model']:,.0f} vs consensus 1,049")
# Q3-26 actual AFFO proxy: NFFO 63.8 - straight-line 39.3 + SBC 8.5 + debt-cost amortisation 4.8
out["affo_q3"] = 63.816 - 39.252 + 8.457 + 4.814
print("AFFO 2027E:", {k: (round(v['affo']), round(v['per_sh'], 3), f"{v['cover']:.0%}") for k, v in affo.items()},
      f"| Q3-26 AFFO proxy {out['affo_q3']:.1f} (${out['affo_q3']/597.2:.3f}/sh vs $0.09 dividend)")

# ---- Multiples ladder (per share) ----
EBITDARE_TA = 901.1               # transaction-adjusted annualised EBITDAre Q3-26 (supp. p.19), incl. straight-line
SL_ANNUAL = 39.252 * 4
NFFO_RR = 0.11 * 4                # Q3-26 run rate (HSA September missing)
NFFO_TTM = 0.18 + 0.40
peers = {"OHI": 16.0, "SBRA": 19.8, "CTRE": 21.0, "DOC": 15.9, "HR": 15.6, "NHI": 13.8, "LTC": 21.9,
         "CHCT": 11.7, "UHT": 14.0}
pm = sorted(peers.values()); peer_med = pm[len(pm) // 2]
claims = DEBT - CASH + OTHER_LIAB
lad = {
    "Peer median EV/EBITDA 15.9x x adj. EBITDAre (incl. straight-line)": (peer_med * EBITDARE_TA - claims) / SH,
    "Lowest peer CHCT 11.7x x adj. EBITDAre": (11.7 * EBITDARE_TA - claims) / SH,
    "Peer median 15.9x x cash EBITDAre (ex straight-line)": (peer_med * (EBITDARE_TA - SL_ANNUAL) - claims) / SH,
    "Own 5-yr avg EV/EBITDA 15.2x (FY21-25, GAAP EBITDA) x adj. EBITDAre": (15.2 * EBITDARE_TA - claims) / SH,
    "Healthcare REIT P/FFO ~12.6x (DOC, Aug-26) x run-rate NFFO": 12.6 * NFFO_RR,
    "Own 5-yr median P/NFFO 6.1x (FY21-25 year-end) x run-rate NFFO": 6.1 * NFFO_RR,
    "Own 5-yr median P/NFFO 6.1x x 2027E Base NFFO $0.22": 6.1 * 0.216,
    "Book value ex straight-line receivable": (4621.4 - 944.3) / SH,
}
out["ladder"] = lad; out["peer_med"] = peer_med; out["peers"] = peers
out["ev_ebitda_now"] = (MCAP + claims) / EBITDARE_TA
out["ev_cash_ebitda_now"] = (MCAP + claims) / (EBITDARE_TA - SL_ANNUAL)
out["p_nffo_rr"] = PRICE / NFFO_RR; out["p_nffo_ttm"] = PRICE / NFFO_TTM
print("Ladder:", {k: round(v, 2) for k, v in lad.items()})
print(f"EV/adj EBITDAre {out['ev_ebitda_now']:.1f}x | EV/cash EBITDAre {out['ev_cash_ebitda_now']:.1f}x | "
      f"P/NFFO run-rate {out['p_nffo_rr']:.1f}x TTM {out['p_nffo_ttm']:.1f}x")
for s in SCEN:   # multiples implied by the scenario values
    v = out[f"nav_{s}"]["raw_per_sh"]
    out[f"impl_{s}"] = dict(ev_ebitda=(max(v, 0) * SH + claims) / EBITDARE_TA, p_nffo=max(v, 0) / NFFO_RR)

# ---- 5-year ratio table ----
FY = {  # rev, property cost, EBITDA (NI+int+D&A+tax), NI, equity, debt (carrying), cash, OCF, dev capex, YE price, sh, NFFO/sh, DPS, interest
    2021: (1544.7, None, 656.0 + 367.4 + 333.8 + 73.9, 656.0, 8440.2, 11282.8, 459.2, 811.7, None, 23.63, 590.1, 1.75, 1.12, 367.4),
    2022: (1542.9, 45.7, 1349.3, 902.6, 8592.8, 10268.4, 235.7, 739.0, 109.2, 11.14, 598.8, 1.82, 1.16, 359.0),
    2023: (871.8, 41.6, 697.4, -556.5, 7631.6, 10064.2, 250.0, 505.8, 114.4, 4.91, 598.5, 1.59, 0.88, 411.2),
    2024: (995.5, 27.3, 840.6, -2410.3, 4832.7, 8848.1, 332.3, 245.5, 79.8, 3.95, 600.2, 0.80, 0.46, 417.8),
    2025: (972.0, 36.4, 812.6, -277.0, 4606.2, 9697.8, 540.9, 230.8, 80.0, 5.00, 600.9, 0.58, 0.33, 510.4),
    "TTM": (270.3 + 761.5, 9.5 + 9.9 + 11.2 + 11.4, 495.0 + 207.0 + 216.7 + 439.7, 17.3 + 231.8, 4621.4, 9260.3,
            599.3, 160.1 - 14.3 + 62.4 + 41.1, 19.3 + 12.7 + 7.5 + 5.4, PRICE, SH, 0.58, 0.36,
            132.5 + 133.3 + 135.3 + 153.1),
}
ratios, prev = {}, {2021: 1249.2, 2022: 1544.7, 2023: 1542.9, 2024: 871.8, 2025: 995.5, "TTM": 231.8 + 701.7}
for y, (rev, pc, eb, ni, eq, debt, cash, ocf, dev, px, sh, nffo, dps, intr) in FY.items():
    mc = px * sh; ev = mc + debt - cash
    ratios[y] = dict(rev=rev, growth=rev / prev[y] - 1, gm=None if pc is None else 1 - pc / rev, ebitda_m=eb / rev,
                     net_m=ni / rev, roe=ni / eq, pe=mc / ni if ni > 0 else None, ps=mc / rev, pb=mc / eq,
                     ev_rev=ev / rev, ev_ebitda=ev / eb, de=debt / eq, net_cash=cash - debt,
                     fcf_m=None if dev is None else (ocf - dev) / rev, nffo=nffo, p_nffo=px / nffo, dps=dps,
                     payout=dps / nffo, cover=eb / intr, ocf=ocf, div_paid=None)
out["ratios"] = ratios
for y, r in ratios.items():
    print(y, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})

json.dump(out, open(sys.argv[1] if len(sys.argv) > 1 else "mpt_model_out.json", "w"), default=float, indent=1)
