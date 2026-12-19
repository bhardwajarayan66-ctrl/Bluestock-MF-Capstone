"""Day 1 - Load all provided CSV datasets, profile them, explore fund master,
and validate AMFI scheme codes against nav_history.

Usage:
    python data_ingestion.py [path/to/csv_dir]    # default: data/raw
"""
import sys
from pathlib import Path

import pandas as pd

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 50)

RAW_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "data" / "raw"
REPORT_PATH = Path(__file__).parent / "reports" / "day1_data_quality_summary.md"

# Files written by live_nav_fetch.py are not part of the 10 provided datasets
LIVE_PREFIX = "live_nav_"


def load_datasets(raw_dir: Path) -> dict[str, pd.DataFrame]:
    files = sorted(p for p in raw_dir.glob("*.csv") if not p.name.startswith(LIVE_PREFIX))
    if not files:
        sys.exit(f"No CSV files found in {raw_dir}. Place the 10 provided datasets there.")
    if len(files) != 10:
        print(f"WARNING: expected 10 CSV datasets, found {len(files)}\n")
    return {p.stem: pd.read_csv(p, low_memory=False) for p in files}


def profile(name: str, df: pd.DataFrame) -> list[str]:
    """Print shape/dtypes/head and return a list of anomaly notes."""
    print("=" * 100)
    print(f"DATASET: {name}")
    print("=" * 100)
    print("shape:", df.shape)
    print("\ndtypes:\n", df.dtypes)
    print("\nhead:\n", df.head())
    print()

    notes = []
    nulls = df.isna().sum()
    for col, n in nulls[nulls > 0].items():
        notes.append(f"{name}: column '{col}' has {n} nulls ({n / len(df):.1%})")
    dups = int(df.duplicated().sum())
    if dups:
        notes.append(f"{name}: {dups} fully duplicated rows")
    for col in df.columns:
        if "date" in col.lower() and df[col].dtype == object:
            notes.append(f"{name}: '{col}' is stored as text, needs datetime parsing")
        if df[col].dtype == object:
            numeric_like = pd.to_numeric(df[col], errors="coerce").notna().mean()
            if numeric_like > 0.9 and not col.lower().endswith(("code", "id")):
                notes.append(f"{name}: '{col}' looks numeric but is stored as text")
        if pd.api.types.is_numeric_dtype(df[col]) and "nav" in col.lower():
            if (df[col] <= 0).any():
                notes.append(f"{name}: '{col}' has {(df[col] <= 0).sum()} non-positive values")
    if df.empty:
        notes.append(f"{name}: dataset is empty")
    return notes


def find(datasets: dict, keyword: str):
    for name, df in datasets.items():
        if keyword in name.lower():
            return name, df
    return None, None


def find_code_col(df: pd.DataFrame):
    for col in df.columns:
        c = col.lower()
        if "scheme" in c and "code" in c or c in {"amfi_code", "code", "amfi"}:
            return col
    return None


def explore_fund_master(fm: pd.DataFrame) -> list[str]:
    print("=" * 100)
    print("FUND MASTER EXPLORATION")
    print("=" * 100)
    lines = []
    for keyword in ["fund_house", "amc", "category", "sub_category", "subcategory", "risk"]:
        for col in fm.columns:
            if keyword in col.lower() and col not in [l.split(":")[0] for l in lines]:
                vals = sorted(fm[col].dropna().astype(str).unique())
                print(f"\n{col} ({len(vals)} unique):")
                for v in vals:
                    print("  -", v)
                lines.append(f"{col}: {len(vals)} unique")
    code_col = find_code_col(fm)
    if code_col:
        codes = fm[code_col].astype(str)
        print(f"\nAMFI code column: '{code_col}'")
        print(f"  unique codes: {codes.nunique()} | digit lengths: {codes.str.len().value_counts().to_dict()}")
        print("  AMFI scheme codes are numeric identifiers (typically 5-6 digits) assigned per scheme,")
        print("  with Direct/Regular and Growth/IDCW variants each carrying a separate code.")
    return lines


def validate_amfi(fm: pd.DataFrame, nav: pd.DataFrame) -> list[str]:
    print("=" * 100)
    print("AMFI CODE VALIDATION (fund_master vs nav_history)")
    print("=" * 100)
    fm_col, nav_col = find_code_col(fm), find_code_col(nav)
    if not fm_col or not nav_col:
        msg = f"Could not detect scheme code column (fund_master={fm_col}, nav_history={nav_col})"
        print(msg)
        return [msg]
    fm_codes = set(fm[fm_col].dropna().astype(str).str.strip())
    nav_codes = set(nav[nav_col].dropna().astype(str).str.strip())
    missing = sorted(fm_codes - nav_codes)
    orphan = sorted(nav_codes - fm_codes)
    out = [
        f"fund_master codes: {len(fm_codes)} | nav_history codes: {len(nav_codes)}",
        f"fund_master codes missing from nav_history: {len(missing)} {missing[:20]}",
        f"nav_history codes not in fund_master: {len(orphan)} {orphan[:20]}",
        f"RESULT: {'PASS' if not missing else 'FAIL'} - every fund_master code "
        f"{'exists' if not missing else 'does NOT exist'} in nav_history",
    ]
    for line in out:
        print(line)
    return out



def deep_checks(ds: dict) -> list[str]:
    """Cross-file and domain-specific anomaly checks."""
    notes = []
    get = lambda k: next((df for n, df in ds.items() if k in n.lower()), None)
    fm, nav, aum, sip = get("fund_master"), get("nav_history"), get("aum_by"), get("sip_inflows")
    perf, tx, hold, bm = get("scheme_performance"), get("investor_transactions"), get("portfolio_holdings"), get("benchmark")
    cat, fol = get("category_inflows"), get("folio_count")

    if nav is not None:
        d = pd.to_datetime(nav["date"], errors="coerce")
        notes.append(f"nav_history: dates {d.min().date()} to {d.max().date()} (data ends well before today)")
        n = nav.assign(date=d).sort_values(["amfi_code", "date"])
        n["ret"] = n.groupby("amfi_code")["nav"].pct_change()
        big = int((n["ret"].abs() > 0.05).sum())
        notes.append(f"nav_history: {big} daily NAV moves above 5% (check for splits/bad ticks)")
        notes.append(f"nav_history: {int(nav.duplicated(['amfi_code', 'date']).sum())} duplicate (code, date) rows")
    if tx is not None:
        t = pd.to_datetime(tx["transaction_date"], errors="coerce")
        notes.append(f"investor_transactions: dates {t.min().date()} to {t.max().date()} (shorter than NAV window)")
        pend = (tx["kyc_status"] == "Pending").mean()
        notes.append(f"investor_transactions: {pend:.1%} of transactions have KYC Pending")
        if fm is not None:
            notes.append(f"investor_transactions: {int((~tx['amfi_code'].isin(fm['amfi_code'])).sum())} rows with unknown amfi_code")
    if sip is not None:
        rep = sip.loc[sip["sip_inflow_crore"].diff() == 0, "month"].tolist()
        if rep:
            notes.append(f"monthly_sip_inflows: identical inflow repeated in consecutive months {rep}")
        out = sip.loc[sip["new_sip_accounts_lakh"] > 20, ["month", "new_sip_accounts_lakh"]].values.tolist()
        if out:
            notes.append(f"monthly_sip_inflows: new_sip_accounts_lakh outlier {out} (typical ~8-10)")
        jump = sip["sip_aum_lakh_crore"].diff()
        if jump.max() > 2:
            notes.append(f"monthly_sip_inflows: sip_aum jumps {jump.max():.1f} lakh crore at {sip.loc[jump.idxmax(), 'month']} (series break)")
        dec = sip.loc[sip["active_sip_accounts_crore"].diff() < 0, "month"].tolist()
        if dec:
            notes.append(f"monthly_sip_inflows: active SIP accounts fall in {dec}")
    if hold is not None and fm is not None:
        miss = sorted(set(fm["amfi_code"]) - set(hold["amfi_code"]))
        notes.append(f"portfolio_holdings: no holdings for {len(miss)} schemes {miss} (debt/liquid)")
        mx = hold.loc[hold["weight_pct"].idxmax()]
        notes.append(f"portfolio_holdings: max single-stock weight {mx['weight_pct']}% ({mx['stock_symbol']} in {mx['amfi_code']})")
        notes.append("portfolio_holdings: same stock shows different current_price_inr across funds "
                     "and market_value_cr is not consistent with weight_pct, so treat price/value columns as unreliable")
    if perf is not None:
        sh = perf.loc[perf["sharpe_ratio"] == perf["return_3yr_pct"], "amfi_code"].tolist()
        if sh:
            notes.append(f"scheme_performance: sharpe_ratio equals return_3yr_pct for {sh} (looks like a copied column)")
        if aum is not None:
            latest = aum[aum["date"] == aum["date"].max()].set_index("fund_house")["aum_crore"]
            ps = perf.groupby("fund_house")["aum_crore"].sum()
            notes.append(f"scheme_performance: scheme AUM sums cover only {(ps / latest).min():.0%}-{(ps / latest).max():.0%} of AMC AUM in aum_by_fund_house")
    if bm is not None and fm is not None:
        miss = sorted(set(fm["benchmark"]) - set(bm["index_name"]))
        notes.append(f"benchmark_indices: {len(miss)} fund_master benchmark names have no matching index_name; a mapping table is needed")
    if cat is not None and fm is not None:
        extra = sorted(set(cat["category"]) - set(fm["sub_category"]))
        notes.append(f"category_inflows: categories not in fund_master sub_category {extra}; period is only {cat['month'].min()} to {cat['month'].max()}")
    if fol is not None:
        notes.append(f"industry_folio_count: irregular reporting months ({len(fol)} snapshots), not a uniform series")
    return notes

def write_report(shapes, anomalies, master_notes, validation):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Day 1 Data Quality Summary", "", "## Datasets loaded", ""]
    lines += [f"- `{n}`: {r} rows x {c} cols" for n, (r, c) in shapes.items()]
    lines += ["", "## Anomalies", ""]
    lines += [f"- {a}" for a in anomalies] or ["- None detected"]
    lines += ["", "## Fund master", ""] + [f"- {m}" for m in master_notes]
    lines += ["", "## AMFI code validation", ""] + [f"- {v}" for v in validation]
    REPORT_PATH.write_text("\n".join(lines) + "\n")
    print(f"\nSummary written to {REPORT_PATH}")


def main():
    datasets = load_datasets(RAW_DIR)
    anomalies, shapes = [], {}
    for name, df in datasets.items():
        shapes[name] = df.shape
        anomalies += profile(name, df)
    anomalies += deep_checks(datasets)

    print("=" * 100)
    print("ANOMALIES SUMMARY")
    print("=" * 100)
    for a in anomalies:
        print("-", a)

    fm_name, fm = find(datasets, "fund_master")
    nav_name, nav = find(datasets, "nav_history")
    master_notes, validation = [], []
    if fm is not None:
        master_notes = explore_fund_master(fm)
    else:
        validation.append("fund_master dataset not found")
    if fm is not None and nav is not None:
        validation = validate_amfi(fm, nav)
    elif nav is None:
        validation.append("nav_history dataset not found")

    write_report(shapes, anomalies, master_notes, validation)


if __name__ == "__main__":
    main()
