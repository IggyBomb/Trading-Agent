#!/usr/bin/env python3
"""
pipeline/fred_client.py -- the one way the pipeline reads FRED (added 2026-12-19)

FRED has two doors: the API (needs the free FRED_API_KEY) and a public CSV page (no key, and it
sometimes refuses or times out). Until today each script knew only one of them:
  - macro_data_fred.py only the API  -> without a key, no yields and no inflation in the dashboard
  - gold_regime.py and macro_regime_classifier.py only the CSV -> on 2026-12-19 it did not answer,
    CPI came back empty, the "CPI is still high" guard stayed off and the regime was saved as
    DEFLATION instead of STAGFLATION, while the API was working one minute later
Now every script tries the API first, then the CSV, twice each.

Free key: https://fred.stlouisfed.org/docs/api/api_key.html -> FRED_API_KEY=... in .env
"""

import io
import os
import time

import pandas as pd

import config  # noqa: F401  (loads .env)

FRED_API = "https://api.stlouisfed.org/fred/series/observations"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
TRIES = 2
WAIT_SECONDS = 2
GIVE_UP_AFTER = 2          # series in a row a door fails before this run stops knocking on it:
_failed_in_a_row: dict = {}  # with FRED down, ~20 series x 2 tries x 20s would hang the pipeline


def _from_api(series_id: str, start: str, key: str) -> pd.Series:
    import requests
    r = requests.get(FRED_API, timeout=15, params={"series_id": series_id, "api_key": key, "file_type": "json",
                                                   "observation_start": start, "sort_order": "asc"})
    r.raise_for_status()
    obs = r.json().get("observations", [])
    return pd.Series([o["value"] for o in obs], index=[o["date"] for o in obs], dtype=object)


def _from_csv(series_id: str, start: str) -> pd.Series:
    import requests
    r = requests.get(FRED_CSV, params={"id": series_id, "cosd": start}, timeout=20,
                     verify=os.environ.get("SSL_CERT_FILE") or True)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    return pd.Series(df.iloc[:, 1].values, index=df.iloc[:, 0], dtype=object)


def fetch_fred(series_id: str, start: str) -> pd.Series | None:
    """One FRED series, oldest first, missing days dropped. None when both doors are closed."""
    key = os.environ.get("FRED_API_KEY", "")
    doors = ([("API", lambda: _from_api(series_id, start, key))] if key else []) + \
            [("public CSV", lambda: _from_csv(series_id, start))]
    for name, read in doors:
        if _failed_in_a_row.get(name, 0) >= GIVE_UP_AFTER:
            continue
        for attempt in range(TRIES):
            try:
                s = read()
                _failed_in_a_row[name] = 0
                s = pd.Series(pd.to_numeric(s, errors="coerce").values, index=pd.to_datetime(s.index)).dropna()
                if len(s):
                    return s
                break                                   # it answered, with nothing: try the other door
            except Exception as e:
                # never print the error text: for the API it contains the address with the key in it
                status = getattr(getattr(e, "response", None), "status_code", None)
                print(f"  ! FRED {series_id} via {name}: {type(e).__name__}{f' {status}' if status else ''}")
                if attempt + 1 < TRIES:
                    time.sleep(WAIT_SECONDS)
                else:
                    _failed_in_a_row[name] = _failed_in_a_row.get(name, 0) + 1
    return None
