"""Fetch live NAV history from mfapi.in and save as raw CSVs.

Usage:
    python live_nav_fetch.py            # fetches HDFC Top 100 + 5 key schemes
    python live_nav_fetch.py 125497     # fetch specific scheme code(s)
"""
import sys
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://api.mfapi.in/mf/{code}"
RAW_DIR = Path(__file__).parent / "data" / "raw"

SCHEMES = {
    125497: "HDFC Top 100 Direct",
    119551: "SBI Bluechip",
    120503: "ICICI Bluechip",
    118632: "Nippon Large Cap",
    119092: "Axis Bluechip",
    120841: "Kotak Bluechip",
}


def fetch_nav(code: int, timeout: int = 30) -> pd.DataFrame:
    """Fetch one scheme from mfapi.in and return a tidy DataFrame."""
    resp = requests.get(BASE_URL.format(code=code), timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()

    meta = payload.get("meta", {})
    data = payload.get("data", [])
    if not data:
        raise ValueError(f"No NAV data returned for scheme {code}")

    df = pd.DataFrame(data)
    df["date"] = pd.to_datetime(df["date"], format="%d-%m-%Y", errors="coerce")
    df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
    df = df.sort_values("date").reset_index(drop=True)

    df.insert(0, "scheme_code", meta.get("scheme_code", code))
    df.insert(1, "scheme_name", meta.get("scheme_name"))
    df["fund_house"] = meta.get("fund_house")
    df["scheme_type"] = meta.get("scheme_type")
    df["scheme_category"] = meta.get("scheme_category")
    return df


def main(codes=None) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    codes = codes or list(SCHEMES)
    results, failures = [], []

    for code in codes:
        label = SCHEMES.get(code, "")
        try:
            df = fetch_nav(code)
        except (requests.RequestException, ValueError) as exc:
            print(f"[FAIL] {code} {label}: {exc}")
            failures.append(code)
            continue
        out = RAW_DIR / f"live_nav_{code}.csv"
        df.to_csv(out, index=False)
        results.append(df)
        print(
            f"[OK]   {code} {df['scheme_name'].iloc[0]} | rows={len(df)} | "
            f"{df['date'].min().date()} -> {df['date'].max().date()} | "
            f"latest NAV={df['nav'].iloc[-1]} -> {out.name}"
        )

    if results:
        combined = pd.concat(results, ignore_index=True)
        combined.to_csv(RAW_DIR / "live_nav_all_schemes.csv", index=False)
        print(f"\nCombined file: live_nav_all_schemes.csv ({len(combined)} rows)")
    if failures:
        print(f"\nFailed codes: {failures}")
        sys.exit(1)


if __name__ == "__main__":
    args = [int(a) for a in sys.argv[1:]]
    main(args or None)
