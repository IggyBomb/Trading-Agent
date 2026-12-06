#!/usr/bin/env python3
"""
fetch_history.py: standalone fetch of up to 10 years of annual financials from SEC EDGAR,
turned into full-cycle metrics for the sector-comparison workbook (sheets "History Inputs"
and "Compare (ciclo)", Sector Benchmark V4).

Reads the ticker universe from data/fundamental_data.json (read-only) and writes two files:
    sector_comparison/history_cycle.csv   one row per ticker  -> paste into History Inputs, cell A4
    sector_comparison/history_raw.csv     one row per ticker and fiscal year (audit trail)
Imports nothing from the rest of the repo and changes nothing in it. Raw EDGAR responses are
cached outside the repo, in ~/.cache/edgar_companyfacts/.

Sources
  SEC EDGAR companyfacts API (free, no key). The SEC asks every client to send a User-Agent
  with a name and an e-mail address and to stay under 10 requests per second:
      https://www.sec.gov/files/company_tickers.json                 ticker -> CIK
      https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json   every XBRL fact filed
  yfinance (optional, only for the P/B history): split-adjusted weekly closes and the split list.

Coverage
  Only US-GAAP filers with values in USD. Tickers with an exchange suffix (.L .DE .PA .MI .AS ...)
  get status "non-US: no EDGAR" and no values; IFRS filers get "no US-GAAP facts".
  Fiscal years are anchored on the revenue facts of 10-K filings (duration 340-380 days). When a
  later 10-K restates a year, the latest filing wins. Fiscal-year ends less than 60 days apart
  are one year (52/53-week drift: CIEN 2018-10-31 / 2018-11-03): the latest filing is kept.
  Ends 60-300 days apart are overlapping 12-month periods around a fiscal-year change (KDP,
  LHX): the end off the current fiscal-year convention is dropped. Both noted.
  TTM is not used: "last" = last fiscal year.

Per ticker, over the last --years fiscal years (default 10):
  fiscal_years, first_fy, last_fy      how much history was found (FY = calendar year of the FY end)
  revenue_last_mn                      revenue of the last fiscal year, USD millions. Per year the
                                       LARGEST of Revenues, RevenueFromContract...ExcludingAssessedTax,
                                       SalesRevenueNet, SalesRevenueGoodsNet, RevenuesNetOfInterest-
                                       Expense, RegulatedAndUnregulatedOperatingRevenue (utilities:
                                       DTE) ("Revenues" can be a sub-total: GIS JV revenue); the
                                       excise-gross ...IncludingAssessedTax only if none exists; then
                                       the REIT rent tags OperatingLeaseLeaseIncome, OperatingLeases-
                                       IncomeStatementLeaseRevenue, RealEstateRevenueNet where larger
                                       (CPT), only in years that already have a value: non-REIT
                                       lessor income (WYNN, CPRT, DTE, MPC) adds no year and does
                                       not block the excise-gross fallback
  revenue_cagr                         (revenue last / revenue first) ^ (1 / (years - 1)) - 1
  avg_net_income_mn                    mean net income over the window, USD millions
  avg_fcf_mn                           mean (operating cash flow - capex), USD millions
  avg_ebitda_minus_capex_mn            mean (operating income + D&A - capex), USD millions. A year's
                                       D&A above 10x (positive) revenue AND above 10x the median D&A
                                       of the other years is a scale error in the filing (COHR
                                       FY2023: 681.7 bn on 5.2 bn revenue, 132x) and is treated as
                                       missing (noted); D&A merely above revenue can be real (ASTS
                                       FY2024: new satellites)
  avg / min / max / last_op_margin     operating income / revenue
  op_margin_pct_own_history            share of the earlier years with a lower margin than the last
                                       year (ties count half): 1.0 = highest margin of the window
  max_margin_drop                      largest fall in operating margin from an earlier year to a
                                       later one (0.30 = 30 points). Same rule as the long-term
                                       analyst's cyclical test: a one-way ramp gives 0.
  avg_roic                             mean NOPAT / invested capital. NOPAT = operating income x
                                       (1 - effective tax rate, clamped 0-35%, 21% if missing);
                                       invested capital = shareholders' equity + financial debt +
                                       lease liabilities (finance + operating; operating leases are
                                       on the balance sheet only from 2019, ASC 842), average of
                                       start and end of year; years with invested capital <= 0 or
                                       < 2% of total assets are skipped (noted; not a revenue test:
                                       drug distributors such as MCK / CAH / COR run negative working
                                       capital, invested capital 1-3% of revenue). Equity: when
                                       StockholdersEquity < 1% of equity incl. NCI (pre-merger shell,
                                       SW FY2022) the NCI-inclusive total is used. Financial debt =
                                       the largest of LongTermDebt,
                                       LongTermDebtNoncurrent + LongTermDebtCurrent and
                                       DebtLongtermAndShorttermCombinedAmount and
                                       DebtAndCapitalLeaseObligations minus finance leases and
                                       LongTermDebtAndCapitalLeaseObligations (+ ...Current) minus
                                       finance leases (KMB, HLT); DebtInstrumentCarryingAmount only
                                       when none of these exists (it can be face value), plus
                                       short-term borrowings / commercial paper (not added to the
                                       combined tag). Finance (pre-2019: capital) leases sit in the
                                       lease bucket, never in financial debt, so nothing is counted twice. Used instead of ROE because buybacks
                                       can push book equity near zero or below (e.g. STX), which makes
                                       ROE explode or flip sign. The notes say in which years ROE
                                       would not have been meaningful (equity <= 0 or < 5% of assets).
                                       avg_roic is the MEAN: every year counts and one-off charges
                                       are real costs, so it is the right figure for a full cycle
  roic_median                          median yearly ROIC (bank track: ROE): the normal year, ignores
                                       both extremes (e.g. a cyclical at its peak)
  roic_trimmed                         mean without the best and the worst year (5+ years): drops one
                                       single event but keeps repeated troughs
                                       Notes flag when the three tell different stories: last 3 years
                                       10+ points from the median (returns have changed), or mean 5+
                                       points above / below the median (high / low years)
  avg_fcf_margin                       mean (operating cash flow - capex) / revenue
  revenue_vs_trend                     last revenue vs the log-linear trend of the window
                                       (0.25 = 25% above trend); needs 4+ years
  inventory_days_last / _avg           inventory / cost of revenue x 365
  capex_to_revenue_last / _avg         capex / revenue
  ni_growth_normalized                 growth from the mean net income of the first 3 years to the
                                       mean of the last 3, annualised; needs 6+ years, both > 0
  pb_now                               price at the fetch date x shares now / latest equity (any
                                       filing). NB: the workbook's other sheets use 30 Oct prices.
                                       <= 0 (partial multi-class share count: BRK-B, FOX) -> empty, noted
  pb_median / min / max_history        P/B at each fiscal year end: weekly close on or before the
                                       FY end x shares on that 10-K's cover (split-adjusted) / equity
  pb_pct_own_history                   share of the fiscal-year P/B values below pb_now; needs 4+
  status                               ok (5+ years) | short history (n FY) | yahoo (n FY) |
                                       non-US: no EDGAR | not in SEC ticker list | no US-GAAP facts |
                                       no USD revenue | error: ...
                                       "yahoo (n FY)": non-US listing (exchange suffix), or an EDGAR
                                       filer with "no US-GAAP facts" / "no USD revenue" (IFRS 20-F
                                       filers, APA's custom revenue tags), filled from
                                       Yahoo's annual statements, ~4 FY; _mn fields in USD at the
                                       fetch-date rate, P/B in the reporting currency (see notes)
  notes                                missing series, years where ROE is not meaningful, revenue
                                       breaks (spin-off / restatement), ROIC and P/B issues
  cost_of_risk_avg / _max / _last      banks only: provisions / average gross loans (3+ years for
                                       avg / max)
  efficiency_ratio_avg                 banks only: noninterest expense / revenue
  sector_track                         "bank" or ""

Financial track (industry "Capital Markets" or "Credit Services"): same as the bank track below
(ROE, no ROIC / FCF, sector_track "bank" so the workbook shows the ROE banner), but revenue =
RevenuesNetOfInterestExpense, else NII + NoninterestIncome, else reported revenue when NII >= 20%
of it (SCHW, HOOD). Filers with none of these (V, MA, PYPL: asset-light payments) keep the
industrial track, noted.
XOM: the SEC ticker list points at ExxonMobil Holdings Corp (no 10-K income statement yet); when
that CIK has no USD revenue the predecessor in PREDECESSOR_CIK (Exxon Mobil Corp, 34088) is used.

Bank track (industry in fundamental_data.json starting with "Banks"):
  revenue      net interest income + noninterest income (InterestIncomeExpenseNet + NoninterestIncome)
  op_income    pre-tax income (the two pretax tags, else net income + tax), so the margin columns
               are pre-tax margins and provisions drive the cycle
  provisions   ProvisionForLoanLeaseAndOtherLosses / ...AndLeaseLosses / ...LossesExpensed, else
               InterestIncomeExpenseNet - InterestIncomeExpenseAfterProvisionForLoanLoss
  gross loans  gross tags first, net-of-allowance tags as a fallback (noted)
  common eq.   equity - preferred (PreferredStockValue, then the APIC-inclusive and outstanding-value
               tags used by JPM / BAC / RF; 0 if none). P/B for banks uses common equity.
  avg_roic     holds the average ROE on common equity (net income to common / avg common equity)
  left empty   avg_fcf_mn, avg_ebitda_minus_capex_mn, avg_fcf_margin, inventory_*, capex_*
  Yahoo banks  revenue = Total Revenue, pre-tax income, Operating Expense for efficiency, Common
               Stock Equity; Yahoo has no provision or loan lines, so cost of risk stays empty

Usage (from the repo root):
  # once: add SEC_USER_AGENT=Name Surname name@email.com to the repo's .env (gitignored);
  # a SEC_USER_AGENT exported in the shell takes precedence
  python sector_comparison/fetch_history.py --tickers MU,SNDK,WDC,STX,MSFT   # smoke test first
  python sector_comparison/fetch_history.py                                  # full universe
  python sector_comparison/fetch_history.py --resume                         # retry errors only
  python sector_comparison/fetch_history.py --no-prices                      # skip the P/B history
"""
import argparse, csv, json, math, os, random, sys, time, urllib.error, urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
DEFAULT_SRC = HERE.parent / "data" / "fundamental_data.json"
DEFAULT_OUT = HERE / "history_cycle.csv"
DEFAULT_RAW = HERE / "history_raw.csv"
CACHE = Path.home() / ".cache" / "edgar_companyfacts"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SEC_PAUSE = 0.15          # seconds between SEC requests: about 6-7 per second, under the 10/s limit
PRICE_PAUSE = 0.4         # seconds between yfinance calls (jittered)
RETRIES = 2
ANNUAL_FORMS = {"10-K", "10-K/A"}
ALL_FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A"}

# XBRL tags, in priority order. A year takes the first tag that has a value for it, so a company
# that switched tag (e.g. SalesRevenueNet -> RevenueFromContract... with ASC 606 in 2018) still
# gets one continuous series. Exception: revenue takes the LARGEST of the "revenue" tags per year,
# because "Revenues" can hold a sub-total (GIS FY2019-24: 2.0 bn of JV revenue vs ~19 bn of
# contract revenue); the excise-gross tag in "revenue_gross" only when none of them exists.
TAGS = {
    "revenue":    ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                   "SalesRevenueNet", "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense",
                   "RegulatedAndUnregulatedOperatingRevenue"],     # utilities (DTE from FY2018)
    "revenue_gross": ["RevenueFromContractWithCustomerIncludingAssessedTax"],
    # REITs: rent is lease income, not contract revenue (CPT: ~8 mn of contract revenue vs
    # ~1.5 bn of lease income). Competes in the largest-of only in years that already have a
    # revenue value: non-REITs tag small lessor income too (WYNN, CPRT, DTE, MPC: 17-270 mn),
    # which must neither block the excise-gross fallback nor add lease-only years
    "revenue_lease": ["OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue",
                      "RealEstateRevenueNet"],
    # financial track (Capital Markets / Credit Services): net revenue as reported
    "rev_net_int": ["RevenuesNetOfInterestExpense"],
    "op_income":  ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "da":         ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                   "DepreciationAndAmortization"],
    # fallback when no full D&A tag: depreciation of PP&E + amortization of intangibles
    "dep_only":   ["Depreciation"],
    "amort":      ["AmortizationOfIntangibleAssets"],
    "tax":        ["IncomeTaxExpenseBenefit"],
    "pretax":     ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                   "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "cfo":        ["NetCashProvidedByUsedInOperatingActivities",
                   "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex":      ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "cogs":       ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
    "diluted_sh": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
    # bank track (industry "Banks*"): revenue = net interest income + noninterest income
    "nii":        ["InterestIncomeExpenseNet"],
    "nonint_inc": ["NoninterestIncome"],
    "nonint_exp": ["NoninterestExpense"],
    "provision":  ["ProvisionForLoanLeaseAndOtherLosses", "ProvisionForLoanAndLeaseLosses",
                   "ProvisionForLoanLossesExpensed"],
    "nii_after_prov": ["InterestIncomeExpenseAfterProvisionForLoanLoss"],
    "ni_common":  ["NetIncomeLossAvailableToCommonStockholdersBasic"],
}
INSTANT_TAGS = {
    "equity":     ["StockholdersEquity",
                   "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "equity_nci": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "inventory":  ["InventoryNet"],
    "assets":     ["Assets"],
    # financial debt: total long-term debt (incl. current maturities) if reported, otherwise
    # non-current + current portion; short-term borrowings / commercial paper added on top
    "debt_total":      ["LongTermDebt"],
    "debt_noncurrent": ["LongTermDebtNoncurrent"],
    "debt_current":    ["LongTermDebtCurrent"],      # not DebtCurrent: some filers (MU) put leases there
    "debt_combined":   ["DebtLongtermAndShorttermCombinedAmount"],
    "short_borrow":    ["ShortTermBorrowings"],
    "comm_paper":      ["CommercialPaper"],
    "debt_cap_lease":  ["DebtAndCapitalLeaseObligations"],   # total incl. finance/capital leases
    "ltd_cap_lease":   ["LongTermDebtAndCapitalLeaseObligations"],          # non-current, incl. finance leases
    "ltd_cap_lease_c": ["LongTermDebtAndCapitalLeaseObligationsCurrent"],   # KMB, HLT, GIS FY2023-24
    # last resort only: can be face value rather than carrying value (MSFT FY2026 46.1 vs 40.3 bn)
    "debt_instrument": ["DebtInstrumentCarryingAmount"],
    "fin_lease":       ["FinanceLeaseLiability", "CapitalLeaseObligations"],   # capital lease = pre-2019 name
    "fin_lease_nc":    ["FinanceLeaseLiabilityNoncurrent"],
    "fin_lease_c":     ["FinanceLeaseLiabilityCurrent"],
    "op_lease":        ["OperatingLeaseLiability"],
    "op_lease_nc":     ["OperatingLeaseLiabilityNoncurrent"],
    "op_lease_c":      ["OperatingLeaseLiabilityCurrent"],
    # bank track: gross loans first, net-of-allowance tags only as a fallback
    "loans_gross":     ["FinancingReceivableExcludingAccruedInterestBeforeAllowanceForCreditLoss",
                        "LoansAndLeasesReceivableNetOfDeferredIncome",
                        "LoansAndLeasesReceivableGrossCarryingAmount"],
    "loans_net":       ["LoansAndLeasesReceivableNetReportedAmount",
                        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss"],
    # PreferredStockValue first; JPM/BAC tag the carrying value incl. APIC, RF the outstanding value
    "preferred":       ["PreferredStockValue", "PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount",
                        "PreferredStockIncludingAdditionalPaidInCapital", "PreferredStockValueOutstanding"],
}
BANK_NOTE = "bank: ROE used, deposits are operating funding, not invested capital"
FIN_INDUSTRIES = {"Capital Markets", "Credit Services"}    # ROE track like banks (GS, SYF, ...)
FIN_NOTE = ("financial track ({}): ROE used, no ROIC / FCF (client funding and balance-sheet "
            "leverage are operating, not invested capital)")
# The SEC ticker list can point at a new holding company that has not filed a 10-K income
# statement yet; when that CIK has no USD revenue, the operating predecessor is tried.
PREDECESSOR_CIK = {"XOM": 34088}   # ExxonMobil Holdings Corp (2115436) -> Exxon Mobil Corp

# Fiscal-year ends closer than FY_DRIFT_DAYS are one year under two dates (52/53-week drift:
# CIEN, ONTO, 2-3 days): the latest filing wins. Ends closer than FY_OVERLAP_DAYS come from a
# fiscal-year change with overlapping 12-month periods (KDP: Keurig Sep years inside DPS calendar
# years; LHX: Jun -> Dec): the end off the current convention is dropped. Real consecutive years
# are 336+ days apart (ABF.L Sep -> Aug change).
FY_DRIFT_DAYS, FY_OVERLAP_DAYS = 60, 300

PB_ZERO_NOTE = "pb_now <= 0 left empty: cover share count looks partial (multi-class share counts?)"

FIELDS = ["ticker", "status", "fiscal_years", "first_fy", "last_fy", "revenue_last_mn",
          "revenue_cagr", "avg_net_income_mn", "avg_fcf_mn", "avg_ebitda_minus_capex_mn",
          "avg_op_margin", "min_op_margin", "max_op_margin", "last_op_margin",
          "op_margin_pct_own_history", "max_margin_drop", "avg_roic", "avg_fcf_margin",
          "revenue_vs_trend", "inventory_days_last", "inventory_days_avg",
          "capex_to_revenue_last", "capex_to_revenue_avg", "ni_growth_normalized",
          "pb_now", "pb_median_history", "pb_min_history", "pb_max_history",
          "pb_pct_own_history", "fetched_at", "notes",
          "cost_of_risk_avg", "cost_of_risk_max", "cost_of_risk_last", "efficiency_ratio_avg",
          "sector_track", "roic_median", "roic_trimmed"]
RAW_FIELDS = ["ticker", "fy_end", "revenue", "op_income", "net_income", "da", "cfo", "capex",
              "cogs", "equity", "assets", "debt", "debt_source", "finance_leases", "operating_leases",
              "ic_financial", "ic_total", "tax_rate", "nopat", "roe", "roic_financial", "roic_total",
              "inventory", "shares_used", "shares_source", "price_fy_end", "pb",
              "nii", "nonint_inc", "nonint_exp", "provisions", "provisions_source", "gross_loans",
              "loans_source", "preferred", "common_equity", "cost_of_risk"]


# ── small helpers ────────────────────────────────────────────────────────────
def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def d(s):
    return date.fromisoformat(s[:10])


def num(x):
    try:
        v = float(x)
        return None if math.isnan(v) or math.isinf(v) else v
    except (TypeError, ValueError):
        return None


def rnd(x, k=4):
    return None if x is None else round(x, k)


def mn(x):
    return None if x is None else round(x / 1e6, 1)


def pct_rank(value, others):
    """Share of `others` below `value`, ties count half. None if nothing to compare with."""
    others = [o for o in others if o is not None]
    if value is None or not others:
        return None
    below = sum(1 for o in others if o < value) + 0.5 * sum(1 for o in others if o == value)
    return below / len(others)


# ── SEC access ───────────────────────────────────────────────────────────────
class Sec:
    def __init__(self, user_agent, max_age_days):
        self.ua, self.max_age = user_agent, max_age_days
        self._last = 0.0
        CACHE.mkdir(parents=True, exist_ok=True)

    def _get(self, url):
        for attempt in range(RETRIES + 1):
            wait = SEC_PAUSE - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            req = urllib.request.Request(url, headers={"User-Agent": self.ua})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code in (403, 429, 500, 502, 503) and attempt < RETRIES:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise
            except urllib.error.URLError:
                if attempt < RETRIES:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise

    def _cached(self, name, url):
        p = CACHE / name
        if p.exists() and (time.time() - p.stat().st_mtime) < self.max_age * 86400:
            return json.loads(p.read_text())
        data = self._get(url)
        if data is not None:
            p.write_text(json.dumps(data))
        return data

    def ticker_map(self):
        raw = self._cached("company_tickers.json", TICKERS_URL) or {}
        return {str(v["ticker"]).upper(): int(v["cik_str"]) for v in raw.values()}

    def facts(self, cik):
        return self._cached(f"CIK{cik:010d}.json", FACTS_URL.format(cik=cik))


# ── EDGAR parsing ────────────────────────────────────────────────────────────
def _entries(facts, tag, unit, taxonomy="us-gaap"):
    return facts.get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {}).get(unit, [])


def annual_series(facts, tags, unit="USD"):
    """{fy_end: (value, tag)} from 10-K duration facts of about one year. Highest-priority tag
    wins; within a tag the latest filing wins (restatements)."""
    best = {}
    for prio, tag in enumerate(tags):
        for e in _entries(facts, tag, unit):
            if e.get("form") not in ANNUAL_FORMS or not e.get("start") or not e.get("end"):
                continue
            if not 340 <= (d(e["end"]) - d(e["start"])).days <= 380:
                continue
            v = num(e.get("val"))
            if v is None:
                continue
            key, cand = e["end"][:10], (prio, e.get("filed", ""), v, tag)
            cur = best.get(key)
            if cur is None or prio < cur[0] or (prio == cur[0] and cand[1] > cur[1]):
                best[key] = cand
    return {k: (c[2], c[3]) for k, c in best.items()}


def revenue_series(facts):
    """{fy_end: (value, tag)}: per fiscal year the largest of TAGS["revenue"] (latest filing
    within each tag); the excise-gross tag only for years where none of them has a value; then
    the REIT lease tags (TAGS["revenue_lease"]) win where they are larger, in years that
    already have a value (they never add a year)."""
    out = {}
    for tag in TAGS["revenue"]:
        for k, (v, _) in annual_series(facts, [tag]).items():
            if k not in out or v > out[k][0]:
                out[k] = (v, tag)
    for k, c in annual_series(facts, TAGS["revenue_gross"]).items():
        out.setdefault(k, c)
    for tag in TAGS["revenue_lease"]:
        for k, (v, _) in annual_series(facts, [tag]).items():
            if k in out and v > out[k][0]:
                out[k] = (v, tag)
    return out


def fin_revenue_years(facts):
    """{fy_end: value} of financial-track revenue: RevenuesNetOfInterestExpense, else NII +
    noninterest income, else the reported total revenue when NII is at least 20% of it (brokers
    such as SCHW / HOOD tag NII but no NoninterestIncome; their "Revenues" is already net).
    Empty = no bank-style revenue (card networks, payment processors: V, MA, PYPL), and the
    filer stays on the industrial track."""
    rni = annual_series(facts, TAGS["rev_net_int"])
    nii, nonint = annual_series(facts, TAGS["nii"]), annual_series(facts, TAGS["nonint_inc"])
    out = {k: v[0] for k, v in rni.items()}
    for k in set(nii) & set(nonint):
        out.setdefault(k, nii[k][0] + nonint[k][0])
    general = revenue_series(facts)
    for k in set(nii) & set(general):
        if general[k][0] > 0 and nii[k][0] >= 0.2 * general[k][0]:
            out.setdefault(k, general[k][0])
    return out


def filed_by_end(facts, tags):
    """{fy_end: latest filing date} over the 10-K facts of about one year of `tags`."""
    out = {}
    for tag in tags:
        for e in _entries(facts, tag, "USD"):
            if e.get("form") not in ANNUAL_FORMS or not e.get("start") or not e.get("end"):
                continue
            if 340 <= (d(e["end"]) - d(e["start"])).days <= 380:
                k = e["end"][:10]
                out[k] = max(out.get(k, ""), e.get("filed", ""))
    return out


def merge_close_ends(ends, filed):
    """Sorted fiscal-year ends with duplicates removed. Returns (ends, [(dropped, kept, why)]).
    1. ends < FY_DRIFT_DAYS apart are one year (52/53-week drift): the latest filing wins,
       the later end on a tie.
    2. ends < FY_OVERLAP_DAYS apart are overlapping 12-month periods around a fiscal-year
       change: the end whose calendar position is further from the last fiscal-year end
       (the current convention) is dropped, so the old convention's years go, not a year."""
    out, merged = [], []
    for e in sorted(ends):
        if out and (d(e) - d(out[-1])).days < FY_DRIFT_DAYS:
            prev = out[-1]
            keep = e if filed.get(e, "") >= filed.get(prev, "") else prev
            merged.append((prev if keep == e else e, keep, "52/53-week drift"))
            out[-1] = keep
        else:
            out.append(e)
    if out:
        last = d(out[-1]).timetuple().tm_yday
        def off(x):                           # circular distance from the current FY-end position
            k = abs(d(x).timetuple().tm_yday - last)
            return min(k, 365 - k)
        i = 0
        while i < len(out) - 1:
            a, b = out[i], out[i + 1]
            if (d(b) - d(a)).days < FY_OVERLAP_DAYS:
                drop, keep = (a, b) if off(a) >= off(b) else (b, a)
                merged.append((drop, keep, "fiscal-year change"))
                out.remove(drop)
                i = max(i - 1, 0)
            else:
                i += 1
    return out, merged


def instant_series(facts, tags, ends, unit="USD", tol_days=10):
    """{fy_end: value} for balance-sheet facts dated within tol_days of each fiscal-year end."""
    out = {}
    for fy_end in ends:
        target, best = d(fy_end), None
        for prio, tag in enumerate(tags):
            for e in _entries(facts, tag, unit):
                if e.get("start") or not e.get("end") or e.get("form") not in ALL_FORMS:
                    continue
                if abs((d(e["end"]) - target).days) > tol_days:
                    continue
                v = num(e.get("val"))
                if v is None:
                    continue
                cand = (prio, 0 if e["form"].startswith("10-K") else 1, e.get("filed", ""), v)
                # priority tag first, then a 10-K over a 10-Q, then the latest filing
                if best is None or (cand[0], cand[1]) < (best[0], best[1]) or \
                        ((cand[0], cand[1]) == (best[0], best[1]) and cand[2] > best[2]):
                    best = cand
            if best is not None:
                break
        if best is not None:
            out[fy_end] = best[3]
    return out


def latest_instant(facts, tags, unit="USD"):
    """(date, value) of the most recent balance-sheet fact in any 10-K/10-Q."""
    best = None
    for tag in tags:
        for e in _entries(facts, tag, unit):
            if e.get("start") or not e.get("end") or e.get("form") not in ALL_FORMS:
                continue
            v = num(e.get("val"))
            if v is None:
                continue
            cand = (e["end"][:10], e.get("filed", ""), v)
            if best is None or cand[:2] > best[:2]:
                best = cand
        if best is not None:
            return best[0], best[2]
    return None


def cover_shares(facts):
    """[(as_of_date, shares, form)] from dei:EntityCommonStockSharesOutstanding (cover page of
    each 10-K / 10-Q). Point-in-time values, never restated for later splits."""
    rows = {}
    for e in _entries(facts, "EntityCommonStockSharesOutstanding", "shares", taxonomy="dei"):
        v = num(e.get("val"))
        if v is None or not e.get("end") or e.get("form") not in ALL_FORMS:
            continue
        key = (e["end"][:10], e.get("accn", ""))
        rows[key] = rows.get(key, 0) + v          # several share classes on one cover: sum them
    return sorted(((k[0], v) for k, v in rows.items()))


# ── metrics ──────────────────────────────────────────────────────────────────
def build_years(facts, n_years, track=""):
    """track: "" (industrial), "bank" (Banks*), "fin" (Capital Markets / Credit Services)."""
    bank = bool(track)
    general = revenue_series(facts)
    if track == "fin":       # anchor on the years with net revenue or NII + noninterest income
        rev = fin_revenue_years(facts)
    else:
        rev = annual_series(facts, TAGS["nii"]) if bank else general
    anchor = rev or annual_series(facts, TAGS["net_income"])
    filed = filed_by_end(facts, [t for k in ("revenue", "revenue_gross", "revenue_lease", "rev_net_int",
                                             "nii", "nonint_inc", "net_income") for t in TAGS[k]])
    all_ends, merged = merge_close_ends(anchor, filed)   # before the window: 10 distinct years
    ends = all_ends[-n_years:]
    merged = [m for m in merged if m[1] in ends or m[0] > ends[0]] if ends else []
    series = {k: annual_series(facts, tags) for k, tags in TAGS.items()
              if k not in ("diluted_sh", "revenue", "revenue_gross", "revenue_lease")}
    series["revenue"] = general
    series["diluted_sh"] = annual_series(facts, TAGS["diluted_sh"], unit="shares")
    inst = {k: instant_series(facts, tags, ends) for k, tags in INSTANT_TAGS.items()}
    years = []
    for e in ends:
        y = {"fy_end": e}
        for k, s in series.items():
            y[k] = s.get(e, (None, None))[0]
        for k, s in inst.items():
            y[k] = s.get(e)
        if y["capex"] is not None:
            y["capex"] = abs(y["capex"])
        # parent equity next to nothing while equity incl. NCI is real: a pre-merger shell
        # (SW FY2022: StockholdersEquity = $107) -> take the NCI-inclusive total
        y["equity_swapped"] = False
        if y["equity"] is not None and y["equity_nci"] and y["equity_nci"] > 0 \
                and abs(y["equity"]) < 0.01 * y["equity_nci"]:
            y["equity"], y["equity_swapped"] = y["equity_nci"], True
        if y["da"] is None and y["dep_only"] is not None:
            y["da"] = y["dep_only"] + (y["amort"] or 0)
        def lease(total, nc, c):
            if y[total] is not None:
                return y[total]
            if y[nc] is not None or y[c] is not None:
                return (y[nc] or 0) + (y[c] or 0)
            return None
        y["finance_leases"] = lease("fin_lease", "fin_lease_nc", "fin_lease_c")
        y["operating_leases"] = lease("op_lease", "op_lease_nc", "op_lease_c")

        # financial debt: the largest of the ways a filer may report it (a single tag can hold
        # just one tranche, e.g. STX FY2022 LongTermDebt = 964 mn vs 5.7 bn combined)
        cands = []
        if y["debt_total"] is not None:
            cands.append((y["debt_total"], "LongTermDebt"))
        if y["debt_noncurrent"] is not None or y["debt_current"] is not None:
            cands.append(((y["debt_noncurrent"] or 0) + (y["debt_current"] or 0), "LongTermDebt noncurrent+current"))
        if y["debt_combined"] is not None:
            cands.append((y["debt_combined"], "DebtLongtermAndShorttermCombined"))
        if y["debt_cap_lease"] is not None:                 # e.g. MU before FY2020
            cands.append((y["debt_cap_lease"] - (y["finance_leases"] or 0), "DebtAndCapitalLeaseObligations - leases"))
        if y["ltd_cap_lease"] is not None or y["ltd_cap_lease_c"] is not None:   # KMB, HLT, GIS
            cands.append((max((y["ltd_cap_lease"] or 0) + (y["ltd_cap_lease_c"] or 0)
                              - (y["finance_leases"] or 0), 0.0),
                          "LongTermDebtAndCapitalLeaseObligations noncurrent+current - leases"))
        if not cands and y["debt_instrument"] is not None:   # may be face value: last resort
            cands.append((y["debt_instrument"], "DebtInstrumentCarryingAmount"))
        debt, src = max(cands) if cands else (None, "")
        short = max([v for v in (y["short_borrow"], y["comm_paper"]) if v is not None], default=None)
        if short is not None and src != "DebtLongtermAndShorttermCombined":   # combined already has it
            debt, src = (debt or 0) + short, (src + " + short-term").lstrip(" +")
        y["debt"], y["debt_source"] = debt, src
        if bank:
            bank_fields(y, track)
        years.append(y)
    return years, bool(rev), merged


def bank_fields(y, track="bank"):
    """Bank-track overrides on one EDGAR year: revenue, pre-tax income as op_income,
    provisions, gross loans, common equity. Financial track (Capital Markets / Credit
    Services): revenue = RevenuesNetOfInterestExpense, else NII + noninterest income, else the
    reported total revenue (card networks / payment companies without bank-style tags)."""
    nii_rev = (y["nii"] + y["nonint_inc"]) if None not in (y["nii"], y["nonint_inc"]) else None
    if track == "fin":
        if y["rev_net_int"] is not None:
            y["revenue"], y["revenue_source"] = y["rev_net_int"], "net revenue"
        elif nii_rev is not None:
            y["revenue"], y["revenue_source"] = nii_rev, "NII + noninterest income"
        else:
            y["revenue_source"] = "reported total revenue" if y["revenue"] is not None else ""
    else:
        y["revenue"] = nii_rev
    if y["pretax"] is not None:
        y["op_income"] = y["pretax"]
    elif None not in (y["net_income"], y["tax"]):
        y["op_income"] = y["net_income"] + y["tax"]
    else:
        y["op_income"] = None
    if y["provision"] is not None:
        y["provisions"], y["provisions_source"] = y["provision"], "provision tag"
    elif None not in (y["nii"], y["nii_after_prov"]):
        y["provisions"], y["provisions_source"] = y["nii"] - y["nii_after_prov"], "NII - NII after provision"
    else:
        y["provisions"], y["provisions_source"] = None, ""
    if y["loans_gross"] is not None:
        y["gross_loans"], y["loans_source"] = y["loans_gross"], "gross"
    elif y["loans_net"] is not None:
        y["gross_loans"], y["loans_source"] = y["loans_net"], "net of allowance"
    else:
        y["gross_loans"], y["loans_source"] = None, ""
    y["common_equity"] = (y["equity"] - (y["preferred"] or 0)) if y["equity"] is not None else None


def compute(years, bank=False):
    out, notes = {}, []
    n = len(years)
    out["fiscal_years"] = n
    out["sector_track"] = "bank" if bank else ""   # financial track too: the workbook keys on "bank"
    out["first_fy"] = int(years[0]["fy_end"][:4]) if n else None
    out["last_fy"] = int(years[-1]["fy_end"][:4]) if n else None
    if not n:
        return out, ["no annual facts"]

    def col(k):
        return [y.get(k) for y in years]

    rev, oi, ni, da, cfo, capex = (col(k) for k in ("revenue", "op_income", "net_income", "da", "cfo", "capex"))
    da_bad = []                                # scale errors in the filing (COHR FY2023: 681.7 bn)
    for i, a in enumerate(da):
        others = [x for j, x in enumerate(da) if j != i and x is not None]
        if a is not None and rev[i] and rev[i] > 0 and a > 10 * rev[i] and others and a > 10 * median(others):
            da_bad.append(i)
    for i in da_bad:
        years[i]["da"] = da[i] = None
    if da_bad:
        notes.append("D&A in FY" + ", FY".join(years[i]["fy_end"][:4] for i in da_bad) +
                     " above 10x revenue and 10x the median of the other years (scale error in the "
                     "filing?): treated as missing")
    cogs, eq, inv = col("cogs"), col("equity"), col("inventory")
    checks = ((("op_income", "pre-tax income"), ("equity", "equity"), ("provisions", "provisions"),
               ("gross_loans", "loans"), ("nonint_exp", "noninterest expense")) if bank else
              (("op_income", "operating income"), ("cfo", "operating cash flow"),
               ("capex", "capex"), ("da", "D&A"), ("inventory", "inventory"),
               ("equity", "equity"), ("cogs", "cost of revenue")))
    for k, label in checks:
        if all(v is None for v in col(k)):
            notes.append(f"no {label}")

    out["revenue_last_mn"] = mn(rev[-1])
    if n >= 3 and rev[0] and rev[-1] and rev[0] > 0 and rev[-1] > 0:
        out["revenue_cagr"] = rnd((rev[-1] / rev[0]) ** (1 / (n - 1)) - 1)

    v = [x for x in ni if x is not None]
    if len(v) >= 3:
        out["avg_net_income_mn"] = mn(mean(v))
    if not bank:                               # bank cash flow / capex are not meaningful
        fcf = [c - k for c, k in zip(cfo, capex) if c is not None and k is not None]
        if len(fcf) >= 3:
            out["avg_fcf_mn"] = mn(mean(fcf))
        ebc = [o + a - k for o, a, k in zip(oi, da, capex) if None not in (o, a, k)]
        if len(ebc) >= 3:
            out["avg_ebitda_minus_capex_mn"] = mn(mean(ebc))

    margins = [o / r if (o is not None and r and r > 0) else None for o, r in zip(oi, rev)]
    m = [x for x in margins if x is not None]
    if len(m) >= 3:
        out["avg_op_margin"], out["min_op_margin"] = rnd(mean(m)), rnd(min(m))
        out["max_op_margin"], out["last_op_margin"] = rnd(max(m)), rnd(margins[-1])
        out["op_margin_pct_own_history"] = rnd(pct_rank(margins[-1], margins[:-1]))
        peak, drop = None, 0.0
        for x in m:                                   # peak-to-later-trough, never a rise
            peak = x if peak is None else max(peak, x)
            drop = max(drop, peak - x)
        out["max_margin_drop"] = rnd(drop)

    # ROIC instead of ROE: buybacks can push book equity near zero or below, so ROE explodes
    # or flips sign; equity + debt stays a stable base.
    fy = [y["fy_end"][:4] for y in years]
    swapped = [fy[i] for i, y in enumerate(years) if y.get("equity_swapped")]
    if swapped:
        notes.append("equity in FY" + ", FY".join(swapped) + ": StockholdersEquity below 1% of equity "
                     "incl. NCI (pre-merger shell?), NCI-inclusive equity used")
    if bank:
        bank_metrics(years, out, notes, rev, ni, fy)
    else:
        roic_metrics(years, out, notes, eq, ni, oi, rev, fy, col)
    for i in range(1, n):                     # spin-offs / restatements break the series
        if rev[i - 1] and rev[i] is not None and rev[i - 1] > 0 and rev[i] < 0.4 * rev[i - 1]:
            notes.append(f"revenue fell {1 - rev[i] / rev[i - 1]:.0%} in FY{fy[i]}: check for a "
                         "spin-off or restatement before using the averages")
    if not bank:
        cash_metrics(out, cfo, capex, rev, inv, cogs)

    pts = [(i, math.log(r)) for i, r in enumerate(rev) if r and r > 0]
    if len(pts) >= 4 and pts[-1][0] == n - 1:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        xm, ym = mean(xs), mean(ys)
        b = sum((x - xm) * (y - ym) for x, y in zip(xs, ys)) / sum((x - xm) ** 2 for x in xs)
        a = ym - b * xm
        out["revenue_vs_trend"] = rnd(rev[-1] / math.exp(a + b * (n - 1)) - 1)

    if n >= 6 and None not in ni[:3] + ni[-3:]:
        a3, b3 = mean(ni[:3]), mean(ni[-3:])
        if a3 > 0 and b3 > 0:
            out["ni_growth_normalized"] = rnd((b3 / a3) ** (1 / (n - 3)) - 1)
    return out, notes


def avg_base(vals, i):
    """Average of start- and end-of-year value; end value alone if the start is missing or <= 0."""
    prev = vals[i - 1] if i > 0 else None
    return (vals[i] + prev) / 2 if (prev is not None and prev > 0 and vals[i] > 0) else vals[i]


def return_stats(vals, label, out, notes):
    """Mean, median and trimmed mean of yearly returns; each answers a different question
    (see docstring). Adds a note when they tell different stories."""
    if len(vals) < 3:
        return
    mn, md = mean(vals), median(vals)
    out["avg_roic"], out["roic_median"] = rnd(mn), rnd(md)
    if len(vals) >= 5:
        out["roic_trimmed"] = rnd(mean(sorted(vals)[1:-1]))
    last3 = mean(vals[-3:])
    if abs(last3 - md) >= 0.10:
        notes.append(f"{label}: last 3 years {last3:.0%} vs median {md:.0%}: returns have changed "
                     "(new business or cycle extreme), 10-year figures lag, compare with the snapshot")
    elif mn - md >= 0.05:
        notes.append(f"{label}: mean {mn:.0%} above median {md:.0%}: high years lift it; "
                     "median = normal year, trimmed if it is one single year")
    elif md - mn >= 0.05:
        notes.append(f"{label}: mean {mn:.0%} below median {md:.0%}: low years drag it; "
                     "trimmed if it is one single event, mean if troughs repeat (real costs)")


def bank_metrics(years, out, notes, rev, ni, fy):
    """Bank track: ROE on common equity (in avg_roic), cost of risk, efficiency ratio."""
    n = len(years)
    ce = [y.get("common_equity") for y in years]
    nic = [y.get("ni_common") if y.get("ni_common") is not None else y.get("net_income") for y in years]
    roe = []
    for i in range(n):
        if nic[i] is None or ce[i] is None:
            continue
        base = avg_base(ce, i)
        if base > 0:
            years[i]["roe"] = round(nic[i] / base, 4)
            roe.append(nic[i] / base)
    return_stats(roe, "ROE", out, notes)
    notes.append(BANK_NOTE)
    if all(y.get("preferred") is None for y in years):
        notes.append("no preferred stock found: common equity = total equity")

    loans = [y.get("gross_loans") for y in years]
    cor = []
    for i, y in enumerate(years):
        p = y.get("provisions")
        if p is None or loans[i] is None or loans[i] <= 0:
            continue
        y["cost_of_risk"] = round(p / avg_base(loans, i), 5)
        cor.append(y["cost_of_risk"])
    if len(cor) >= 3:
        out["cost_of_risk_avg"], out["cost_of_risk_max"] = rnd(mean(cor), 5), rnd(max(cor), 5)
    if years and years[-1].get("cost_of_risk") is not None:
        out["cost_of_risk_last"] = rnd(years[-1]["cost_of_risk"], 5)
    net = [fy[i] for i, y in enumerate(years) if y.get("loans_source") == "net of allowance"]
    if net:
        notes.append("cost of risk on loans net of allowance in FY" + ", FY".join(net))
    gap = [fy[i] for i, y in enumerate(years) if y.get("provisions") is not None and loans[i] is None]
    if gap and len(gap) < n:
        notes.append("no undimensioned loan total in FY" + ", FY".join(gap) +
                     " (companyfacts omits by-class loans): cost of risk not computed for those years")

    eff = [y["nonint_exp"] / r for y, r in zip(years, rev)
           if y.get("nonint_exp") is not None and r and r > 0]
    if len(eff) >= 3:
        out["efficiency_ratio_avg"] = rnd(mean(eff))


def cash_metrics(out, cfo, capex, rev, inv, cogs):
    fm = [(c - k) / r for c, k, r in zip(cfo, capex, rev) if None not in (c, k, r) and r > 0]
    if len(fm) >= 3:
        out["avg_fcf_margin"] = rnd(mean(fm))
    days = [i_ / c * 365 if (i_ is not None and c and c > 0) else None for i_, c in zip(inv, cogs)]
    dd = [x for x in days if x is not None]
    if dd and days[-1] is not None:
        out["inventory_days_last"] = rnd(days[-1], 1)
        if len(dd) >= 3:
            out["inventory_days_avg"] = rnd(mean(dd), 1)
    cr = [k / r if (k is not None and r and r > 0) else None for k, r in zip(capex, rev)]
    cc = [x for x in cr if x is not None]
    if cc and cr[-1] is not None:
        out["capex_to_revenue_last"] = rnd(cr[-1])
        if len(cc) >= 3:
            out["capex_to_revenue_avg"] = rnd(mean(cc))


def roic_metrics(years, out, notes, eq, ni, oi, rev, fy, col):
    n = len(years)
    assets, debt, tax, pretax = col("assets"), col("debt"), col("tax"), col("pretax")
    bad_roe = [fy[i] for i in range(n) if eq[i] is not None and
               (eq[i] <= 0 or (assets[i] and assets[i] > 0 and eq[i] < 0.05 * assets[i]))]
    if bad_roe:
        notes.append("ROE not meaningful in FY" + ", FY".join(bad_roe) +
                     " (equity negative or below 5% of total assets, typically after buybacks): "
                     "returns measured with ROIC, which adds debt to equity")
    fl, ol = col("finance_leases"), col("operating_leases")
    ic_fin = [e + (dbt or 0) if e is not None else None for e, dbt in zip(eq, debt)]
    ic_tot = [x + (f or 0) + (o or 0) if x is not None else None for x, f, o in zip(ic_fin, fl, ol)]

    roic, skipped, thin = [], [], []
    for i in range(n):
        if eq[i] is not None and ni[i] is not None:              # ROE kept in the raw file only
            prev = eq[i - 1] if i > 0 else None
            e_base = (eq[i] + prev) / 2 if (prev is not None and prev > 0 and eq[i] > 0) else eq[i]
            years[i]["roe"] = round(ni[i] / e_base, 4) if e_base > 0 else None
        if oi[i] is None or ic_tot[i] is None:
            continue
        rate = tax[i] / pretax[i] if (tax[i] is not None and pretax[i] and pretax[i] > 0) else 0.21
        rate = min(max(rate, 0.0), 0.35)
        nopat = oi[i] * (1 - rate)
        b_fin, b_tot = avg_base(ic_fin, i), avg_base(ic_tot, i)
        years[i].update(tax_rate=round(rate, 4), nopat=nopat, ic_financial=b_fin, ic_total=b_tot,
                        roic_financial=round(nopat / b_fin, 4) if b_fin > 0 else None)
        if b_tot <= 0:
            skipped.append(fy[i])
            continue
        if assets[i] and assets[i] > 0 and b_tot < 0.02 * assets[i]:   # base too thin: ratio explodes
            thin.append(fy[i])
            continue
        years[i]["roic_total"] = round(nopat / b_tot, 4)
        roic.append(nopat / b_tot)
    return_stats(roic, "ROIC", out, notes)
    if skipped:
        notes.append("ROIC: invested capital (equity + debt) <= 0 in FY" + ", FY".join(skipped) + ", year skipped")
    if thin:
        notes.append("ROIC: invested capital below 2% of total assets in FY" + ", FY".join(thin) +
                     ", year skipped (base too small for a meaningful ratio)")
    no_debt = sum(1 for i in range(n) if eq[i] is not None and debt[i] is None)
    if no_debt == n:
        notes.append("no debt found in the filings: debt counted as 0 in ROIC")
    elif no_debt:
        notes.append(f"debt missing in {no_debt} FY (counted as 0 in ROIC)")


# ── P/B history (yfinance) ───────────────────────────────────────────────────
def fetch_prices(ticker):
    """(weekly split-adjusted closes as [(date, close)], splits as [(date, ratio)])."""
    import yfinance as yf
    t = yf.Ticker(ticker)
    h = t.history(period="15y", interval="1wk", auto_adjust=False)   # Close: split-adjusted only
    closes = [(ix.date(), float(c)) for ix, c in h["Close"].items() if num(c)]
    splits = [(ix.date(), float(r)) for ix, r in t.splits.items() if num(r) and r > 0]
    return closes, splits


def close_on_or_before(closes, when):
    best = None
    for dt, c in closes:
        if dt <= when:
            best = c
        else:
            break
    return best


def split_factor(splits, after):
    f = 1.0
    for dt, r in splits:
        if dt > after:
            f *= r
    return f


def pb_metrics(facts, years, closes, splits, bank=False):
    """Fills price_fy_end / shares_used / pb per year; returns (fields, notes)."""
    out, notes = {}, []
    cov = cover_shares(facts)
    pbs = []
    for y in years:
        fy_end = d(y["fy_end"])
        price = close_on_or_before(closes, fy_end)
        # shares from the cover of the 10-K for this year (dated 0-150 days after the FY end)
        sh = [(dt, v) for dt, v in cov if 0 <= (d(dt) - fy_end).days <= 150]
        if sh:
            as_of, shares, src = d(sh[0][0]), sh[0][1], "10-K cover"
        elif y.get("diluted_sh"):
            as_of, shares, src = fy_end, y["diluted_sh"], "diluted weighted avg"
        else:
            as_of, shares, src = None, None, None
        y["price_fy_end"], y["shares_source"] = price, src
        eq_y = y.get("common_equity") if bank else y.get("equity")
        if price and shares and eq_y and eq_y > 0:
            adj = shares * split_factor(splits, as_of)
            y["shares_used"] = adj
            y["pb"] = price * adj / eq_y
            pbs.append(y["pb"])
    eq_now = latest_instant(facts, INSTANT_TAGS["equity"])
    if bank and eq_now:                       # banks: P/B on common equity (preferreds out)
        pref = latest_instant(facts, INSTANT_TAGS["preferred"])
        eq_now = (eq_now[0], eq_now[1] - (pref[1] if pref else 0))
    if cov and closes and eq_now and eq_now[1] > 0:
        as_of, shares = d(cov[-1][0]), cov[-1][1]
        pb = rnd(closes[-1][1] * shares * split_factor(splits, as_of) / eq_now[1], 2)
        if pb > 0:
            out["pb_now"] = pb
        else:
            notes.append(PB_ZERO_NOTE)
    if len(pbs) >= 4:
        out["pb_median_history"] = rnd(median(pbs), 2)
        out["pb_min_history"], out["pb_max_history"] = rnd(min(pbs), 2), rnd(max(pbs), 2)
        out["pb_pct_own_history"] = rnd(pct_rank(out.get("pb_now"), pbs))
    elif pbs:
        notes.append(f"P/B history: only {len(pbs)} years")
    if not cov:
        notes.append("no cover share count (multi-class?)")
    return out, notes


# ── yfinance fallback for non-US listings (no EDGAR) ─────────────────────────
# Yahoo's annual statements give about 4 fiscal years (the 5th column is usually empty), so
# these rows always come out as a short history. Statement values are in the company's
# reporting currency (info["financialCurrency"]); prices are in the listing currency
# (info["currency"], GBp/ZAc/ILA = minor units). P/B converts prices into the reporting
# currency; the *_mn fields are converted to USD at the fetch-date rate so the column stays
# in one currency. Ratios (margins, ROIC, CAGR, ...) are currency-free.
YF_ROWS = {
    "revenue":     ("is", ["Total Revenue", "Operating Revenue"]),
    "op_income":   ("is", ["Operating Income", "Total Operating Income As Reported"]),
    "net_income":  ("is", ["Net Income", "Net Income Common Stockholders"]),
    "da":          ("cf", ["Depreciation And Amortization", "Depreciation Amortization Depletion"]),
    "da_is":       ("is", ["Reconciled Depreciation"]),
    "tax":         ("is", ["Tax Provision"]),
    "pretax":      ("is", ["Pretax Income"]),
    "cfo":         ("cf", ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]),
    "capex":       ("cf", ["Capital Expenditure", "Purchase Of PPE"]),
    "cogs":        ("is", ["Cost Of Revenue", "Reconciled Cost Of Revenue"]),
    "diluted_sh":  ("is", ["Diluted Average Shares"]),
    "equity":      ("bs", ["Stockholders Equity", "Common Stock Equity"]),
    "inventory":   ("bs", ["Inventory"]),
    "assets":      ("bs", ["Total Assets"]),
    "total_debt":  ("bs", ["Total Debt"]),                 # Yahoo's total includes lease liabilities
    "lt_debt":     ("bs", ["Long Term Debt"]),
    "cur_debt":    ("bs", ["Current Debt"]),
    "shares":      ("bs", ["Ordinary Shares Number", "Share Issued"]),
    # bank track: Yahoo has no provision line and no loan balance for EU banks
    "nii":         ("is", ["Net Interest Income"]),
    "nonint_exp":  ("is", ["Operating Expense"]),
    "common_equity": ("bs", ["Common Stock Equity"]),
}
MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}


def _yf_val(df, rows, col):
    for r in rows:
        if df is not None and r in df.index:
            v = num(df.loc[r, col])
            if v is not None:
                return v
    return None


def _fx_series(pair):
    """Weekly closes of a Yahoo FX pair as [(date, rate)], [] if unavailable."""
    import yfinance as yf
    h = yf.Ticker(pair).history(period="10y", interval="1wk")
    return [(ix.date(), float(c)) for ix, c in h["Close"].items() if num(c)]


def yahoo_process(ticker, n_years, with_prices, bank=False):
    import yfinance as yf
    row, notes = {"ticker": ticker, "fetched_at": now()}, []
    t = yf.Ticker(ticker)
    info = t.info or {}
    frames = {"is": t.income_stmt, "bs": t.balance_sheet, "cf": t.cashflow}
    inc = frames["is"]
    if inc is None or inc.empty:
        row["status"] = "non-US: no Yahoo statements"
        return row, []
    anchor = YF_ROWS["revenue"][1] if any(r in inc.index for r in YF_ROWS["revenue"][1]) \
        else YF_ROWS["net_income"][1]
    cols = sorted((c for c in inc.columns if _yf_val(inc, anchor, c) is not None),
                  key=lambda c: c)[-n_years:]
    if not cols:
        row["status"] = "non-US: no Yahoo revenue"
        return row, []

    years = []
    for c in cols:
        y = {"fy_end": c.strftime("%Y-%m-%d")}
        for k, (frame, rows) in YF_ROWS.items():
            df = frames[frame]
            y[k] = _yf_val(df, rows, c) if (df is not None and c in df.columns) else None
        if y["da"] is None:
            y["da"] = y["da_is"]
        if y["capex"] is not None:
            y["capex"] = abs(y["capex"])
        # financial debt = long-term + current borrowings; whatever Yahoo's Total Debt holds on
        # top of that is lease liabilities -> the lease bucket, same split as the EDGAR path
        fin = None
        if y["lt_debt"] is not None or y["cur_debt"] is not None:
            fin, src = (y["lt_debt"] or 0) + (y["cur_debt"] or 0), "Yahoo LT + current debt"
        elif y["total_debt"] is not None:
            fin, src = y["total_debt"], "Yahoo Total Debt (incl. leases)"
        y["debt"], y["debt_source"] = fin, (src if fin is not None else "")
        leases = (y["total_debt"] - fin) if (y["total_debt"] is not None and fin is not None) else None
        y["finance_leases"] = leases if leases and leases > 0 else None
        y["operating_leases"] = None
        if bank:
            if y["pretax"] is not None:
                y["op_income"] = y["pretax"]
            elif None not in (y["net_income"], y["tax"]):
                y["op_income"] = y["net_income"] + y["tax"]
            else:
                y["op_income"] = None
            if y["common_equity"] is None:
                y["common_equity"] = y["equity"]
            y["preferred"] = (y["equity"] - y["common_equity"]) if None not in (y["equity"], y["common_equity"]) \
                and y["equity"] > y["common_equity"] else None
            y["provisions"] = y["gross_loans"] = None
        years.append(y)

    vals, cnotes = compute(years, bank)
    if bank:
        cnotes.append("Yahoo bank: revenue = Total Revenue (no NII / non-interest split), efficiency = "
                      "Operating Expense / revenue, no provision or loan lines -> cost of risk empty")
    row.update(vals)
    notes += cnotes

    fin_ccy = info.get("financialCurrency") or info.get("currency") or "USD"
    px_ccy, px_div = info.get("currency") or fin_ccy, 1
    if px_ccy in MINOR_UNITS:
        px_ccy, px_div = MINOR_UNITS[px_ccy]

    # *_mn fields -> USD at the fetch-date rate (ratios are unaffected)
    if fin_ccy != "USD":
        fx = _fx_series(f"{fin_ccy}USD=X")
        if fx:
            usd = fx[-1][1]
            for k in ("revenue_last_mn", "avg_net_income_mn", "avg_fcf_mn", "avg_ebitda_minus_capex_mn"):
                if row.get(k) is not None:
                    row[k] = round(row[k] * usd, 1)
            notes.append(f"source Yahoo; statements in {fin_ccy}, _mn fields converted to USD at {usd:.4f}")
        else:
            for k in ("revenue_last_mn", "avg_net_income_mn", "avg_fcf_mn", "avg_ebitda_minus_capex_mn"):
                row[k] = None
            notes.append(f"source Yahoo; statements in {fin_ccy}, no {fin_ccy}USD rate: _mn fields left empty")
    else:
        notes.append("source Yahoo; statements in USD")

    if with_prices:
        try:
            closes, splits = fetch_prices(ticker)
            if px_ccy != fin_ccy:
                fx = _fx_series(f"{px_ccy}{fin_ccy}=X")
                closes = [(dt, c / px_div * r) for dt, c in closes
                          if (r := close_on_or_before(fx, dt)) is not None] if fx else []
                if not fx:
                    notes.append(f"P/B: no {px_ccy}{fin_ccy} rate")
            elif px_div != 1:
                closes = [(dt, c / px_div) for dt, c in closes]
            pbs = []
            for y in years:
                fy_end = d(y["fy_end"])
                price = close_on_or_before(closes, fy_end)
                y["price_fy_end"], y["shares_source"] = price, "Yahoo balance sheet"
                eq_y = y.get("common_equity") if bank else y.get("equity")
                if price and y.get("shares") and eq_y and eq_y > 0:
                    y["shares_used"] = y["shares"] * split_factor(splits, fy_end)
                    y["pb"] = price * y["shares_used"] / eq_y
                    pbs.append(y["pb"])
            # multi-class issuers (VOW3, PAH3, ...): sharesOutstanding counts the listed class
            # only, impliedSharesOutstanding all classes -> take the larger
            sh_now = max([v for v in (num(info.get("sharesOutstanding")),
                                      num(info.get("impliedSharesOutstanding"))) if v], default=None)
            eq_now = None
            q = t.quarterly_balance_sheet
            if q is not None and not q.empty:
                for c in sorted(q.columns, reverse=True):
                    eq_now = _yf_val(q, YF_ROWS["common_equity" if bank else "equity"][1], c)
                    if eq_now is not None:
                        break
            eq_now = eq_now if eq_now is not None else years[-1].get("common_equity" if bank else "equity")
            if closes and sh_now and eq_now and eq_now > 0:
                pb = rnd(closes[-1][1] * sh_now / eq_now, 2)
                if pb > 0:
                    row["pb_now"] = pb
                else:
                    notes.append(PB_ZERO_NOTE)
            if len(pbs) >= 4:
                row["pb_median_history"] = rnd(median(pbs), 2)
                row["pb_min_history"], row["pb_max_history"] = rnd(min(pbs), 2), rnd(max(pbs), 2)
                row["pb_pct_own_history"] = rnd(pct_rank(row.get("pb_now"), pbs))
            elif pbs:
                notes.append(f"P/B history: only {len(pbs)} years")
        except Exception as e:                        # prices are optional: never fail the row
            notes.append(f"prices: {type(e).__name__}")
    time.sleep(PRICE_PAUSE * random.uniform(0.7, 1.3))

    n = vals.get("fiscal_years", 0)
    row["status"] = f"yahoo ({n} FY)"
    row["notes"] = "; ".join(notes)
    raw = []
    for y in years:
        r = {"ticker": ticker}
        r.update({k: y.get(k) for k in RAW_FIELDS if k != "ticker"})
        raw.append(r)
    return row, raw


# ── driver ───────────────────────────────────────────────────────────────────
INDUSTRY = {}     # ticker -> industry from fundamental_data.json, filled in main()


def load_dotenv():
    """KEY=value lines from the repo's .env (gitignored), same rule as config.py, without
    importing config. Never overrides a variable already set in the shell."""
    p = HERE.parent / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def has_yfinance():
    try:
        import yfinance  # noqa: F401
        return True
    except ImportError:
        return False


def yahoo_fallback(ticker, reason, n_years, with_prices, bank):
    """EDGAR gave nothing usable (IFRS / 20-F filers, custom revenue tags): Yahoo's statements,
    with the EDGAR reason in the notes. Keeps the EDGAR status if Yahoo has nothing either."""
    row = {"ticker": ticker, "fetched_at": now(), "status": reason}
    if not has_yfinance():
        return row, []
    yrow, raw = yahoo_process(ticker, n_years, with_prices, bank)
    if not yrow.get("status", "").startswith("yahoo"):
        row["notes"] = "Yahoo fallback: " + yrow.get("status", "")
        return row, []
    yrow["notes"] = f"EDGAR: {reason} -> Yahoo fallback; " + (yrow.get("notes") or "")
    return yrow, raw


def process(ticker, sec, cik_map, n_years, with_prices, track=""):
    bank = bool(track)
    row = {"ticker": ticker, "fetched_at": now()}
    if "." in ticker:
        if not has_yfinance():
            row["status"] = "non-US: no EDGAR"
            return row, []
        return yahoo_process(ticker, n_years, with_prices, bank)
    cik = cik_map.get(ticker.upper())
    if cik is None:
        row["status"] = "not in SEC ticker list"
        return row, []
    pre_notes = []
    facts = sec.facts(cik)
    ok_facts = bool(facts and "us-gaap" in facts.get("facts", {}))
    if track == "fin" and ok_facts and not fin_revenue_years(facts):
        track, bank = "", False
        pre_notes.append(f"{INDUSTRY.get(ticker) or 'financial'} industry but no net-revenue / NII "
                         "tags (asset-light payments): industrial track kept, ROIC not ROE")
    years, has_rev, merged = build_years(facts, n_years, track) if ok_facts else ([], False, [])
    if not has_rev and ticker.upper() in PREDECESSOR_CIK:
        alt_cik = PREDECESSOR_CIK[ticker.upper()]
        alt = sec.facts(alt_cik)
        if alt and "us-gaap" in alt.get("facts", {}):
            alt_years, alt_rev, alt_merged = build_years(alt, n_years, track)
            if alt_rev:
                facts, years, has_rev, ok_facts, merged = alt, alt_years, True, True, alt_merged
                pre_notes.append(f"EDGAR: ticker-list CIK {cik} has no USD revenue (new holding "
                                 f"company), predecessor CIK {alt_cik} ({alt.get('entityName', '')}) used")
    if not ok_facts:
        return yahoo_fallback(ticker, "no US-GAAP facts", n_years, with_prices, bank)
    if not has_rev:
        return yahoo_fallback(ticker, "no USD revenue", n_years, with_prices, bank)
    vals, notes = compute(years, bank)
    if merged:
        pre_notes.append("overlapping fiscal-year ends: " + ", ".join(
            f"{a} dropped for {b} ({why})" for a, b, why in merged))
    notes = pre_notes + notes
    if track == "fin":
        src = sorted({y.get("revenue_source") for y in years if y.get("revenue_source")})
        notes = [x for x in notes if x != BANK_NOTE]
        notes.append(FIN_NOTE.format(INDUSTRY.get(ticker) or "financial") + "; revenue = " + " / ".join(src))
    row.update(vals)
    if with_prices:
        try:
            closes, splits = fetch_prices(ticker)
            if closes:
                pv, pn = pb_metrics(facts, years, closes, splits, bank)
                row.update(pv)
                notes += pn
            else:
                notes.append("no price history")
        except Exception as e:                        # prices are optional: never fail the row
            notes.append(f"prices: {type(e).__name__}")
        time.sleep(PRICE_PAUSE * random.uniform(0.7, 1.3))
    n = vals.get("fiscal_years", 0)
    row["status"] = "ok" if n >= 5 else f"short history ({n} FY)"
    row["notes"] = "; ".join(notes)
    raw = []
    for y in years:
        r = {"ticker": ticker}
        r.update({k: y.get(k) for k in RAW_FIELDS if k != "ticker"})
        raw.append(r)
    return row, raw


def main(argv=None):
    load_dotenv()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    ap.add_argument("--tickers", help="comma-separated list instead of the full universe")
    ap.add_argument("--years", type=int, default=10, help="fiscal years per ticker (default 10)")
    ap.add_argument("--no-prices", action="store_true", help="skip yfinance and the P/B history")
    ap.add_argument("--resume", action="store_true",
                    help="keep rows already in --out unless their status starts with 'error' or 'non-US'")
    ap.add_argument("--max-age-days", type=float, default=7,
                    help="re-download EDGAR files older than this (default 7)")
    ap.add_argument("--user-agent", default=os.environ.get("SEC_USER_AGENT"),
                    help='"Name email" for the SEC (default: SEC_USER_AGENT from the shell or .env)')
    a = ap.parse_args(argv)

    if not a.user_agent or "@" not in a.user_agent:
        sys.exit('The SEC requires a User-Agent with your name and e-mail. Add this line to the\n'
                 "repo's .env (once):\n"
                 '  SEC_USER_AGENT=Name Surname name@email.com')
    if a.tickers:
        tickers = [t.strip().upper() for t in a.tickers.split(",") if t.strip()]
    else:
        tickers = sorted(json.load(open(a.src))["fundamentals"])
    fund = json.load(open(a.src))["fundamentals"]
    banks = {t for t, v in fund.items() if str(v.get("industry") or "").startswith("Banks")}
    fins = {t for t, v in fund.items() if v.get("industry") in FIN_INDUSTRIES}
    INDUSTRY.update({t: v.get("industry") for t, v in fund.items()})
    with_prices = not a.no_prices
    if with_prices:
        try:
            import yfinance  # noqa: F401
        except ImportError:
            print("yfinance not installed: running without the P/B history (--no-prices).")
            with_prices = False

    done, raw_done = {}, []
    if a.resume and a.out.exists():
        with open(a.out, newline="") as fh:
            done = {r["ticker"]: r for r in csv.DictReader(fh)
                    if not r.get("status", "").startswith(("error", "non-US"))}
        if a.raw.exists():
            with open(a.raw, newline="") as fh:
                raw_done = [r for r in csv.DictReader(fh) if r["ticker"] in done]
    todo = [t for t in tickers if t not in done]
    print(f"{len(tickers)} tickers, {len(done)} kept from the previous run, {len(todo)} to fetch")

    sec = Sec(a.user_agent, a.max_age_days)
    cik_map = sec.ticker_map()
    rows, raws, counts = dict(done), list(raw_done), {}
    for i, t in enumerate(todo, 1):
        try:
            track = "bank" if t in banks else "fin" if t in fins else ""
            row, raw = process(t, sec, cik_map, a.years, with_prices, track)
        except Exception as e:
            row, raw = {"ticker": t, "status": f"error: {type(e).__name__}: {e}"[:120],
                        "fetched_at": now()}, []
        rows[t] = row
        raws += raw
        key = row["status"].split(" (")[0].split(":")[0]
        counts[key] = counts.get(key, 0) + 1
        if i % 25 == 0 or i == len(todo):
            print(f"  {i}/{len(todo)}  {counts}")

    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for t in tickers:
            if t in rows:
                w.writerow(rows[t])
    with open(a.raw, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=RAW_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(raws)
    print(f"done -> {a.out}\n        {a.raw}")


if __name__ == "__main__":
    sys.exit(main())
