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


if __name__ == "__main__":
    nav_df = clean_nav()
    clean_transactions(nav_df)
    clean_performance(nav_df)
    (OUT / "cleaning_log.txt").write_text("\n".join(LOG) + "\n")
    print("done", file=sys.stderr)
