"""Clean raw Bluestock MF CSVs -> data/processed/.

Currently handles nav_history, investor_transactions and (when present)
scheme_performance. Every dropped/flagged row is counted in cleaning_log.txt.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed"
OUT.mkdir(parents=True, exist_ok=True)

LOG: list[str] = []


def log(msg: str) -> None:
    print(msg)
    LOG.append(msg)


def parse_dates(s: pd.Series) -> pd.Series:
    """ISO first, then day-first (Indian convention), then month-first."""
    s = s.astype(str).str.strip()
    out = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%m/%d/%Y", "%Y/%m/%d"):
        miss = out.isna()
        if not miss.any():
            break
        out[miss] = pd.to_datetime(s[miss], format=fmt, errors="coerce")
    return out


# ---------------------------------------------------------------- NAV
def clean_nav() -> pd.DataFrame:
    df = pd.read_csv(RAW / "nav_history.csv", dtype=str)
    n0 = len(df)
    log(f"[nav_history] source rows: {n0}")

    df["amfi_code"] = pd.to_numeric(df["amfi_code"], errors="coerce").astype("Int64")
    df["date"] = parse_dates(df["date"])
    df["nav"] = pd.to_numeric(df["nav"], errors="coerce")

    bad = df["amfi_code"].isna() | df["date"].isna()
    log(f"[nav_history] unparseable code/date dropped: {int(bad.sum())}")
    df = df[~bad]

    # NAV validation: non-numeric, zero or negative is invalid (treated as missing, then filled)
    invalid_nav = df["nav"].isna() | (df["nav"] <= 0)
    log(f"[nav_history] invalid NAV (null / <= 0) set to missing: {int(invalid_nav.sum())}")
    df.loc[invalid_nav, "nav"] = np.nan

    before = len(df)
    df = df.sort_values(["amfi_code", "date"]).drop_duplicates(["amfi_code", "date"], keep="last")
    log(f"[nav_history] duplicate (amfi_code, date) removed: {before - len(df)}")

    # Reindex every fund to a continuous calendar-day series and forward-fill
    # (weekends / market holidays carry the previous NAV).
    parts = []
    for code, g in df.groupby("amfi_code"):
        idx = pd.date_range(g["date"].min(), g["date"].max(), freq="D", name="date")
        s = g.set_index("date")["nav"].reindex(idx)
        f = s.isna()
        s = s.ffill()
        parts.append(pd.DataFrame({"amfi_code": code, "nav": s, "is_filled": f.astype(int)}).reset_index())
    out = pd.concat(parts, ignore_index=True)
    out = out.dropna(subset=["nav"])  # leading missing values cannot be forward-filled
    out["amfi_code"] = out["amfi_code"].astype(int)
    out = out.sort_values(["amfi_code", "date"]).reset_index(drop=True)

    assert (out["nav"] > 0).all()
    assert not out.duplicated(["amfi_code", "date"]).any()
    log(f"[nav_history] original rows kept: {int((out.is_filled == 0).sum())}; "
        f"forward-filled calendar rows added: {int((out.is_filled == 1).sum())}; total: {len(out)}")
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    out["nav"] = out["nav"].round(4)
    out = out[["amfi_code", "date", "nav", "is_filled"]]
    out.to_csv(OUT / "nav_history_clean.csv", index=False)
    return out


# ------------------------------------------------------- Transactions
TYPE_MAP = {
    "sip": "SIP", "systematic investment plan": "SIP", "s.i.p": "SIP",
    "lumpsum": "Lumpsum", "lump sum": "Lumpsum", "lump-sum": "Lumpsum", "one time": "Lumpsum",
    "purchase": "Lumpsum",
    "redemption": "Redemption", "redeem": "Redemption", "withdrawal": "Redemption",
    "sell": "Redemption", "switch out": "Redemption",
}
KYC_ALLOWED = {"Verified", "Pending", "Rejected"}


def clean_transactions(nav: pd.DataFrame) -> pd.DataFrame:
    df = pd.read_csv(RAW / "investor_transactions.csv", dtype=str)
    log(f"[investor_transactions] source rows: {len(df)}")
    df = df.apply(lambda c: c.str.strip())

    df["transaction_date"] = parse_dates(df["transaction_date"])
    bad_date = df["transaction_date"].isna()
    log(f"[investor_transactions] unparseable dates dropped: {int(bad_date.sum())}")
    df = df[~bad_date].copy()

    raw_type = df["transaction_type"]
    df["transaction_type"] = raw_type.str.lower().map(TYPE_MAP)
    unk = df["transaction_type"].isna()
    log(f"[investor_transactions] unmapped transaction_type dropped: {int(unk.sum())} "
        f"(values: {sorted(raw_type[unk].unique())[:5]})")
    df = df[~unk].copy()

    df["amount_inr"] = pd.to_numeric(df["amount_inr"].str.replace(",", ""), errors="coerce")
    bad_amt = df["amount_inr"].isna() | (df["amount_inr"] <= 0)
    log(f"[investor_transactions] amount_inr null / <= 0 dropped: {int(bad_amt.sum())}")
    df = df[~bad_amt].copy()

    df["kyc_status"] = df["kyc_status"].str.title()
    bad_kyc = ~df["kyc_status"].isin(KYC_ALLOWED)
    log(f"[investor_transactions] kyc_status outside {sorted(KYC_ALLOWED)}: {int(bad_kyc.sum())} (set to 'Unknown')")
    df.loc[bad_kyc, "kyc_status"] = "Unknown"

    df["annual_income_lakh"] = pd.to_numeric(df["annual_income_lakh"], errors="coerce")
    df["amfi_code"] = pd.to_numeric(df["amfi_code"], errors="coerce").astype("Int64")

    before = len(df)
    df = df.drop_duplicates()
    log(f"[investor_transactions] exact duplicate rows removed: {before - len(df)}")

    # referential check against NAV fund universe
    orphan = ~df["amfi_code"].isin(nav["amfi_code"].unique())
    log(f"[investor_transactions] amfi_code not in NAV universe: {int(orphan.sum())}")

    # informational flags (kept, not dropped)
    n_weekend = int((df["transaction_date"].dt.dayofweek >= 5).sum())
    log(f"[investor_transactions] weekend-dated transactions (kept, NAV forward-filled): {n_weekend}")
    mixed = (df.groupby("investor_id")["kyc_status"].nunique() > 1).sum()
    log(f"[investor_transactions] investors with >1 kyc_status across rows (kept, status is per-transaction): {int(mixed)}")

    df = df.sort_values(["transaction_date", "investor_id", "amfi_code"]).reset_index(drop=True)
    df.insert(0, "txn_id", np.arange(1, len(df) + 1))
    df["transaction_date"] = df["transaction_date"].dt.strftime("%Y-%m-%d")
    df["amfi_code"] = df["amfi_code"].astype(int)
    df.to_csv(OUT / "investor_transactions_clean.csv", index=False)
    log(f"[investor_transactions] cleaned rows: {len(df)}")
    return df


# ------------------------------------------------------- Performance
NUM_COLS = ["return_1yr_pct", "return_3yr_pct", "return_5yr_pct", "benchmark_3yr_pct", "alpha", "beta",
            "sharpe_ratio", "sortino_ratio", "std_dev_ann_pct", "max_drawdown_pct", "aum_crore",
            "expense_ratio_pct", "morningstar_rating"]
ER_MIN, ER_MAX = 0.1, 2.5


def clean_performance(nav: pd.DataFrame) -> pd.DataFrame:
    df = pd.read_csv(RAW / "scheme_performance.csv", dtype=str)
    log(f"[scheme_performance] source rows: {len(df)}")
    df = df.apply(lambda c: c.str.strip())
    df["amfi_code"] = pd.to_numeric(df["amfi_code"], errors="coerce").astype("Int64")

    for c in NUM_COLS:  # numeric validation (tolerate stray % and thousands separators)
        conv = pd.to_numeric(df[c].str.replace("%", "").str.replace(",", ""), errors="coerce")
        log(f"[scheme_performance] {c}: non-numeric -> NaN: {int((conv.isna() & df[c].notna()).sum())}")
        df[c] = conv

    before = len(df)
    df = df.drop_duplicates("amfi_code", keep="last")
    log(f"[scheme_performance] duplicate amfi_code removed: {before - len(df)}")
    orphan = ~df["amfi_code"].isin(nav["amfi_code"].unique())
    log(f"[scheme_performance] amfi_code not in NAV universe: {int(orphan.sum())}")

    # --- anomaly flags (rows are kept; flags are semicolon-separated reasons) ---
    flags = pd.Series("", index=df.index)

    def flag(mask, reason):
        nonlocal flags
        flags = flags.where(~mask, flags + reason + ";")
        log(f"[scheme_performance] flag {reason}: {int(mask.sum())}")

    flag((df.expense_ratio_pct < ER_MIN) | (df.expense_ratio_pct > ER_MAX), "expense_ratio_out_of_range")
    for c in ["return_1yr_pct", "return_3yr_pct", "return_5yr_pct"]:
        z = (df[c] - df[c].mean()) / df[c].std()
        flag(z.abs() > 3, f"{c}_zscore_gt_3")
    flag((df.return_3yr_pct - df.benchmark_3yr_pct - df.alpha).abs() > 0.02, "alpha_not_return_minus_benchmark")
    flag((df.sharpe_ratio - df.return_3yr_pct).abs() < 1e-9, "sharpe_equals_3yr_return_suspect")
    flag(df.max_drawdown_pct > 0, "max_drawdown_positive")
    flag(~df.morningstar_rating.between(1, 5), "rating_out_of_range")
    flag(df.aum_crore <= 0, "aum_non_positive")
    flag(df.category.isin(["Index", "Index/ETF"]), "category_label_inconsistent_index_vs_index_etf")
    df["anomaly_flag"] = flags.str.rstrip(";")

    df["amfi_code"] = df["amfi_code"].astype(int)
    df["morningstar_rating"] = df["morningstar_rating"].astype("Int64")
    df = df.sort_values("amfi_code").reset_index(drop=True)
    log(f"[scheme_performance] cleaned rows: {len(df)}; rows with any flag: {int((df.anomaly_flag != '').sum())}")
    df.to_csv(OUT / "scheme_performance_clean.csv", index=False)
    return df


# ------------------------------------------------- Industry-level files
def _month_start(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.astype(str).str.strip() + "-01", format="%Y-%m-%d", errors="coerce")


def _to_num(df: pd.DataFrame, cols: list[str], tag: str) -> None:
    for c in cols:
        conv = pd.to_numeric(df[c].astype(str).str.replace(",", "").str.replace("%", ""), errors="coerce")
        log(f"[{tag}] {c}: non-numeric -> NaN (excluding blanks): {int((conv.isna() & df[c].notna() & (df[c].astype(str).str.strip() != '')).sum())}")
        df[c] = conv


def _flag(flags: pd.Series, mask: pd.Series, reason: str, tag: str) -> pd.Series:
    log(f"[{tag}] flag {reason}: {int(mask.sum())}")
    return flags.where(~mask, flags + reason + ";")


def clean_sip_inflows() -> pd.DataFrame:
    tag = "monthly_sip_inflows"
    df = pd.read_csv(RAW / "monthly_sip_inflows.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["month_start"] = _month_start(df["month"])
    log(f"[{tag}] unparseable month dropped: {int(df.month_start.isna().sum())}")
    df = df[df.month_start.notna()]
    num = ["sip_inflow_crore", "active_sip_accounts_crore", "new_sip_accounts_lakh", "sip_aum_lakh_crore", "yoy_growth_pct"]
    _to_num(df, num, tag)
    before = len(df)
    df = df.sort_values("month_start").drop_duplicates("month", keep="last").reset_index(drop=True)
    log(f"[{tag}] duplicate months removed: {before - len(df)}")
    bad = (df[num[:4]] <= 0).any(axis=1)
    log(f"[{tag}] non-positive core values: {int(bad.sum())}")

    # yoy_growth_pct is validated against our own recomputation; blanks (first 12 months) stay NULL
    recomputed = (df.sip_inflow_crore / df.sip_inflow_crore.shift(12) - 1) * 100
    mism = (recomputed - df.yoy_growth_pct).abs() > 0.05
    log(f"[{tag}] yoy_growth_pct differs from recomputed by >0.05pp: {int(mism.sum())}")

    f = pd.Series("", index=df.index)
    med = df.new_sip_accounts_lakh.median()
    mad = (df.new_sip_accounts_lakh - med).abs().median() * 1.4826
    f = _flag(f, (df.new_sip_accounts_lakh - med).abs() / mad > 5, "new_sip_accounts_outlier", tag)
    f = _flag(f, df.sip_aum_lakh_crore.pct_change() > 0.05, "sip_aum_mom_jump_gt_5pct_possible_series_break", tag)
    f = _flag(f, df.sip_inflow_crore.eq(df.sip_inflow_crore.shift()), "sip_inflow_identical_to_prior_month", tag)
    f = _flag(f, df.active_sip_accounts_crore.diff() < 0, "active_accounts_decreased", tag)
    f = _flag(f, mism, "yoy_mismatch", tag)
    df["anomaly_flag"] = f.str.rstrip(";")
    log(f"[{tag}] cleaned rows: {len(df)}; rows with any flag: {int((df.anomaly_flag != '').sum())}")
    df["month_start"] = df["month_start"].dt.strftime("%Y-%m-%d")
    df[["month", "month_start"] + num + ["anomaly_flag"]].to_csv(OUT / "monthly_sip_inflows_clean.csv", index=False)
    return df


def clean_folio_count() -> pd.DataFrame:
    tag = "industry_folio_count"
    df = pd.read_csv(RAW / "industry_folio_count.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["month_start"] = _month_start(df["month"])
    log(f"[{tag}] unparseable month dropped: {int(df.month_start.isna().sum())}")
    df = df[df.month_start.notna()]
    num = ["total_folios_crore", "equity_folios_crore", "debt_folios_crore", "hybrid_folios_crore", "others_folios_crore"]
    _to_num(df, num, tag)
    before = len(df)
    df = df.sort_values("month_start").drop_duplicates("month", keep="last").reset_index(drop=True)
    log(f"[{tag}] duplicate months removed: {before - len(df)}")
    log(f"[{tag}] non-positive values: {int((df[num] <= 0).any(axis=1).sum())}")
    f = pd.Series("", index=df.index)
    diff = (df[num[1:]].sum(axis=1) - df.total_folios_crore).abs()
    f = _flag(f, diff > 0.05, "category_sum_differs_from_total", tag)
    f = _flag(f, df.total_folios_crore.diff() < 0, "total_folios_decreased", tag)
    gap = df.month_start.diff().dt.days
    log(f"[{tag}] snapshots are irregular (not monthly): gaps in months = "
        f"{sorted(set((gap.dropna() / 30.4).round().astype(int)))} (kept as-is, no interpolation)")
    df["anomaly_flag"] = f.str.rstrip(";")
    log(f"[{tag}] cleaned rows: {len(df)}; max |category sum - total|: {diff.max():.3f} (rounding)")
    df["month_start"] = df["month_start"].dt.strftime("%Y-%m-%d")
    df[["month", "month_start"] + num + ["anomaly_flag"]].to_csv(OUT / "industry_folio_count_clean.csv", index=False)
    return df


def clean_aum_by_fund_house(perf: pd.DataFrame) -> pd.DataFrame:
    tag = "aum_by_fund_house"
    df = pd.read_csv(RAW / "aum_by_fund_house.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["date"] = parse_dates(df["date"])
    log(f"[{tag}] unparseable dates dropped: {int(df.date.isna().sum())}")
    df = df[df.date.notna()].copy()
    num = ["aum_lakh_crore", "aum_crore", "num_schemes"]
    _to_num(df, num, tag)
    before = len(df)
    df = df.sort_values(["fund_house", "date"]).drop_duplicates(["date", "fund_house"], keep="last")
    log(f"[{tag}] duplicate (date, fund_house) removed: {before - len(df)}")
    log(f"[{tag}] non-positive AUM: {int((df[num] <= 0).any(axis=1).sum())}")
    unit = (df.aum_lakh_crore * 1e5 - df.aum_crore).abs() > 1
    log(f"[{tag}] aum_crore != aum_lakh_crore * 1e5: {int(unit.sum())}")
    unknown = ~df.fund_house.isin(perf.fund_house.unique())
    log(f"[{tag}] fund_house not in scheme_performance: {int(unknown.sum())}")
    df = df.sort_values(["date", "fund_house"]).reset_index(drop=True)
    f = pd.Series("", index=df.index)
    # AUM unchanged vs the previous snapshot of the same house (possible stale value)
    same = df.groupby("fund_house").aum_crore.diff() == 0
    f = _flag(f, same, "aum_unchanged_vs_prior_snapshot_possible_stale", tag)
    f = _flag(f, unit, "unit_mismatch", tag)
    df["anomaly_flag"] = f.str.rstrip(";")
    df["num_schemes"] = df["num_schemes"].astype(int)
    df["aum_crore"] = df["aum_crore"].astype(int)
    log(f"[{tag}] cleaned rows: {len(df)}; snapshots: {df.date.nunique()}; fund houses: {df.fund_house.nunique()}")
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    df[["date", "fund_house", "aum_lakh_crore", "aum_crore", "num_schemes", "anomaly_flag"]].to_csv(
        OUT / "aum_by_fund_house_clean.csv", index=False)
    return df


# ------------------------------------------------------ Fund master
# Fund-master benchmark label -> index series available in benchmark_indices.csv
BENCH_MAP = {
    "NIFTY 50 TRI": "NIFTY50", "NIFTY 100 TRI": "NIFTY100", "NIFTY 500 TRI": "NIFTY500",
    "NIFTY Midcap 150 TRI": "NIFTY_MIDCAP150", "BSE 250 SmallCap TRI": "BSE_SMALLCAP",
    "CRISIL Liquid Fund AI Index": "CRISIL_LIQUID", "CRISIL Dynamic Gilt Index": "CRISIL_GILT",
}


def clean_fund_master(nav: pd.DataFrame, perf: pd.DataFrame) -> pd.DataFrame:
    tag = "fund_master"
    df = pd.read_csv(RAW / "fund_master.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["amfi_code"] = pd.to_numeric(df["amfi_code"], errors="coerce").astype("Int64")
    before = len(df)
    df = df.dropna(subset=["amfi_code"]).drop_duplicates("amfi_code", keep="last")
    log(f"[{tag}] invalid/duplicate amfi_code removed: {before - len(df)}")
    df["launch_date"] = parse_dates(df["launch_date"])
    log(f"[{tag}] unparseable launch_date: {int(df.launch_date.isna().sum())}")
    num = ["expense_ratio_pct", "exit_load_pct", "min_sip_amount", "min_lumpsum_amount"]
    _to_num(df, num, tag)
    log(f"[{tag}] expense_ratio_pct outside 0.1-2.5: {int(((df.expense_ratio_pct < ER_MIN) | (df.expense_ratio_pct > ER_MAX)).sum())}")
    log(f"[{tag}] negative exit_load / min amounts: {int((df[num[1:]] < 0).any(axis=1).sum())}")
    log(f"[{tag}] plan outside Regular/Direct: {int((~df.plan.isin(['Regular', 'Direct'])).sum())}")
    log(f"[{tag}] amfi_code not in NAV universe: {int((~df.amfi_code.isin(nav.amfi_code.unique())).sum())}; "
        f"NAV codes missing from master: {len(set(nav.amfi_code.unique()) - set(df.amfi_code.astype(int)))}")

    # cross-check against scheme_performance (the same facts appear in both files)
    j = df.assign(amfi_code=df.amfi_code.astype(int)).merge(perf, on="amfi_code", suffixes=("", "_perf"))
    for a, b_ in [("scheme_name", "scheme_name_perf"), ("fund_house", "fund_house_perf"), ("plan", "plan_perf"),
                  ("sub_category", "category_perf"), ("risk_category", "risk_grade")]:
        log(f"[{tag}] cross-check vs scheme_performance {a}: mismatches {int((j[a] != j[b_]).sum())}")
    log(f"[{tag}] cross-check vs scheme_performance expense_ratio_pct: mismatches "
        f"{int(((j.expense_ratio_pct - j.expense_ratio_pct_perf).abs() > 1e-9).sum())}")

    df["benchmark_index_name"] = df["benchmark"].map(BENCH_MAP)
    f = pd.Series("", index=df.index)
    f = _flag(f, df.benchmark_index_name.isna(), "benchmark_has_no_index_series", tag)
    unm = sorted(df.loc[df.benchmark_index_name.isna(), "benchmark"].unique())
    log(f"[{tag}] benchmarks without a series in benchmark_indices (left NULL, not approximated): {unm}")
    df["anomaly_flag"] = f.str.rstrip(";")
    df["amfi_code"] = df["amfi_code"].astype(int)
    df = df.sort_values("amfi_code").reset_index(drop=True)
    df["launch_date"] = df["launch_date"].dt.strftime("%Y-%m-%d")
    cols = ["amfi_code", "scheme_name", "fund_house", "category", "sub_category", "plan", "launch_date", "benchmark",
            "benchmark_index_name", "exit_load_pct", "min_sip_amount", "min_lumpsum_amount", "fund_manager",
            "risk_category", "sebi_category_code", "expense_ratio_pct", "anomaly_flag"]
    log(f"[{tag}] cleaned rows: {len(df)}")
    df[cols].to_csv(OUT / "fund_master_clean.csv", index=False)
    return df


# ------------------------------------------------- Portfolio holdings
def clean_portfolio_holdings(master: pd.DataFrame) -> pd.DataFrame:
    tag = "portfolio_holdings"
    df = pd.read_csv(RAW / "portfolio_holdings.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["amfi_code"] = pd.to_numeric(df["amfi_code"], errors="coerce").astype("Int64")
    df["portfolio_date"] = parse_dates(df["portfolio_date"])
    log(f"[{tag}] unparseable portfolio_date: {int(df.portfolio_date.isna().sum())}")
    num = ["weight_pct", "market_value_cr", "current_price_inr"]
    _to_num(df, num, tag)
    before = len(df)
    df = df.dropna(subset=["amfi_code", "portfolio_date"] + num)
    df = df[(df[num] > 0).all(axis=1)].drop_duplicates(["amfi_code", "stock_symbol", "portfolio_date"], keep="last").copy()
    log(f"[{tag}] invalid / non-positive / duplicate rows removed: {before - len(df)}")
    orphan = ~df.amfi_code.isin(master.amfi_code.astype(int))
    log(f"[{tag}] amfi_code not in fund master: {int(orphan.sum())}")
    log(f"[{tag}] funds covered: {df.amfi_code.nunique()} of {len(master)}; funds with no holdings: "
        f"{sorted(set(master.amfi_code.astype(int)) - set(df.amfi_code.astype(int)))} "
        f"(all Debt funds: {bool(master[~master.amfi_code.astype(int).isin(df.amfi_code.astype(int))].category.eq('Debt').all())})")
    ws = df.groupby("amfi_code").weight_pct.sum()
    log(f"[{tag}] weight sum per fund: min {ws.min():.2f}, max {ws.max():.2f}; funds outside 99.9-100.1: {int((~ws.between(99.9, 100.1)).sum())}")
    consistent = (df.groupby("stock_symbol")[["stock_name", "sector"]].nunique() > 1).any(axis=1).sum()
    log(f"[{tag}] symbols with >1 name or sector: {int(consistent)}")

    spread = df.groupby("stock_symbol").current_price_inr.agg(lambda x: x.max() / x.min())
    log(f"[{tag}] same stock, different prices across funds on the same date: max/min price ratio per stock ranges "
        f"{spread.min():.1f}x to {spread.max():.1f}x (current_price_inr is not reliable as a per-stock price)")
    implied = df.market_value_cr / df.weight_pct * 100
    log(f"[{tag}] implied fund value (market_value_cr / weight) varies within funds: median CV "
        f"{(implied.groupby(df.amfi_code).std() / implied.groupby(df.amfi_code).mean()).median():.2f}; "
        f"corr(weight, market_value) = {df.weight_pct.corr(df.market_value_cr):.2f}")

    f = pd.Series("", index=df.index)
    f = _flag(f, df.weight_pct > 10, "single_stock_weight_gt_10pct", tag)
    med = df.groupby("stock_symbol").current_price_inr.transform("median")
    f = _flag(f, (df.current_price_inr / med > 2) | (df.current_price_inr / med < 0.5), "price_gt_2x_from_stock_median", tag)
    df["anomaly_flag"] = f.str.rstrip(";")
    df["amfi_code"] = df["amfi_code"].astype(int)
    df = df.sort_values(["amfi_code", "weight_pct"], ascending=[True, False]).reset_index(drop=True)
    df["portfolio_date"] = df["portfolio_date"].dt.strftime("%Y-%m-%d")
    log(f"[{tag}] cleaned rows: {len(df)}; rows with any flag: {int((df.anomaly_flag != '').sum())}")
    df[["amfi_code", "portfolio_date", "stock_symbol", "stock_name", "sector"] + num + ["anomaly_flag"]].to_csv(
        OUT / "portfolio_holdings_clean.csv", index=False)
    return df


# ------------------------------------------------- Benchmark indices
def clean_benchmark_indices(nav: pd.DataFrame, master: pd.DataFrame) -> pd.DataFrame:
    tag = "benchmark_indices"
    df = pd.read_csv(RAW / "benchmark_indices.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["date"] = parse_dates(df["date"])
    log(f"[{tag}] unparseable dates dropped: {int(df.date.isna().sum())}")
    df = df.dropna(subset=["date"]).copy()
    _to_num(df, ["close_value"], tag)
    before = len(df)
    df = df.dropna(subset=["close_value"])
    df = df[df.close_value > 0]
    log(f"[{tag}] null / non-positive close removed: {before - len(df)}")
    before = len(df)
    df = df.sort_values(["index_name", "date"]).drop_duplicates(["index_name", "date"], keep="last").reset_index(drop=True)
    log(f"[{tag}] duplicate (index_name, date) removed: {before - len(df)}")
    nav_dates = set(pd.to_datetime(nav.loc[nav["is_filled"] == 0, "date"]).unique())  # original trading days only
    for ix, g in df.groupby("index_name"):
        log(f"[{tag}] {ix}: rows {len(g)}, dates missing vs NAV calendar {len(nav_dates - set(g.date))}, "
            f"extra dates {len(set(g.date) - nav_dates)}")
    unused = sorted(set(master.benchmark_index_name.dropna()) - set(df.index_name))
    log(f"[{tag}] index names used by fund master but absent here: {unused}")
    ret = df.groupby("index_name").close_value.pct_change()
    f = pd.Series("", index=df.index)
    f = _flag(f, ret.abs() > 0.08, "daily_move_gt_8pct", tag)
    f = _flag(f, df.date.dt.dayofweek >= 5, "weekend_date", tag)
    df["anomaly_flag"] = f.str.rstrip(";")
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    log(f"[{tag}] cleaned rows: {len(df)} (trading days only; not forward-filled)")
    df[["index_name", "date", "close_value", "anomaly_flag"]].to_csv(OUT / "benchmark_indices_clean.csv", index=False)
    return df


# ------------------------------------------------- Category inflows
def clean_category_inflows(master: pd.DataFrame) -> pd.DataFrame:
    tag = "category_inflows"
    df = pd.read_csv(RAW / "category_inflows.csv", dtype=str).apply(lambda c: c.str.strip())
    log(f"[{tag}] source rows: {len(df)}")
    df["month_start"] = _month_start(df["month"])
    log(f"[{tag}] unparseable month dropped: {int(df.month_start.isna().sum())}")
    df = df[df.month_start.notna()].copy()
    _to_num(df, ["net_inflow_crore"], tag)
    before = len(df)
    df = df.dropna(subset=["net_inflow_crore"])
    df = df.sort_values(["month_start", "category"]).drop_duplicates(["month", "category"], keep="last").reset_index(drop=True)
    log(f"[{tag}] null / duplicate (month, category) removed: {before - len(df)}")
    months, cats = df.month.nunique(), df.category.nunique()
    log(f"[{tag}] grid: {months} months x {cats} categories = {months * cats}; rows present {len(df)} "
        f"({'complete' if months * cats == len(df) else 'INCOMPLETE'}); period {df.month.min()} to {df.month.max()}")
    # net inflow may legitimately be negative (net outflow), so only outliers are flagged
    f = pd.Series("", index=df.index)
    g = df.groupby("category").net_inflow_crore
    mad = g.transform(lambda x: (x - x.median()).abs().median() * 1.4826)
    f = _flag(f, (df.net_inflow_crore - g.transform("median")).abs() / mad > 3.5, "outlier_vs_category_median", tag)
    f = _flag(f, df.net_inflow_crore < 0, "net_outflow", tag)
    sub = set(master.sub_category)
    log(f"[{tag}] categories not in fund master sub_category (labels kept as given, no mapping): "
        f"{sorted(set(df.category) - sub)}; master sub_categories absent here: {sorted(sub - set(df.category))}")
    df["anomaly_flag"] = f.str.rstrip(";")
    df["month_start"] = df["month_start"].dt.strftime("%Y-%m-%d")
    log(f"[{tag}] cleaned rows: {len(df)}; rows with any flag: {int((df.anomaly_flag != '').sum())}")
    df[["month", "month_start", "category", "net_inflow_crore", "anomaly_flag"]].to_csv(OUT / "category_inflows_clean.csv", index=False)
    return df


if __name__ == "__main__":
    nav_df = clean_nav()
    clean_transactions(nav_df)
    perf_df = clean_performance(nav_df)
    clean_sip_inflows()
    clean_folio_count()
    clean_aum_by_fund_house(perf_df)
    master_df = clean_fund_master(nav_df, perf_df)
    clean_portfolio_holdings(master_df)
    clean_benchmark_indices(nav_df, master_df)
    clean_category_inflows(master_df)
    (OUT / "cleaning_log.txt").write_text("\n".join(LOG) + "\n")
    print("done", file=sys.stderr)
