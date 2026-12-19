"""Create bluestock_mf.db from schema.sql and load the cleaned CSVs (SQLAlchemy + to_sql)."""
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[1]
PROC = ROOT / "data" / "processed"
DB = ROOT / "bluestock_mf.db"

if DB.exists():
    DB.unlink()
engine = create_engine(f"sqlite:///{DB}")


@event.listens_for(engine, "connect")
def _fk_on(dbapi_conn, _):
    dbapi_conn.execute("PRAGMA foreign_keys = ON")


# 1. schema
with engine.begin() as conn:
    raw = conn.connection  # DBAPI connection
    raw.executescript((ROOT / "schema.sql").read_text())

nav = pd.read_csv(PROC / "nav_history_clean.csv", parse_dates=["date"])
txn = pd.read_csv(PROC / "investor_transactions_clean.csv", parse_dates=["transaction_date"])


def date_key(s: pd.Series) -> pd.Series:
    return s.dt.strftime("%Y%m%d").astype(int)


sip = pd.read_csv(PROC / "monthly_sip_inflows_clean.csv", keep_default_na=False, parse_dates=["month_start"])
folio = pd.read_csv(PROC / "industry_folio_count_clean.csv", keep_default_na=False, parse_dates=["month_start"])
aum = pd.read_csv(PROC / "aum_by_fund_house_clean.csv", keep_default_na=False, parse_dates=["date"])

# 2. dim_date: continuous calendar covering every fact date
all_dates = pd.concat([nav["date"], txn["transaction_date"], sip["month_start"], folio["month_start"], aum["date"]])  # holdings/benchmark dates fall inside this range
lo, hi = all_dates.min(), all_dates.max()
d = pd.DataFrame({"date": pd.date_range(lo, hi, freq="D")})
d["date_key"] = date_key(d["date"])
d["year"] = d["date"].dt.year
d["quarter"] = d["date"].dt.quarter
d["month"] = d["date"].dt.month
d["month_name"] = d["date"].dt.month_name()
d["year_month"] = d["date"].dt.strftime("%Y-%m")
d["day"] = d["date"].dt.day
d["day_of_week"] = d["date"].dt.dayofweek
d["day_name"] = d["date"].dt.day_name()
d["is_weekend"] = (d["day_of_week"] >= 5).astype(int)
fy_start = d["year"].where(d["month"] >= 4, d["year"] - 1)
d["fiscal_year"] = "FY" + fy_start.astype(str) + "-" + ((fy_start + 1) % 100).astype(str).str.zfill(2)
d["date"] = d["date"].dt.strftime("%Y-%m-%d")
d = d[["date_key", "date", "year", "quarter", "month", "month_name", "year_month",
       "day", "day_of_week", "day_name", "is_weekend", "fiscal_year"]]

# 3. dimensions and scheme facts
perf = pd.read_csv(PROC / "scheme_performance_clean.csv", keep_default_na=False)
master = pd.read_csv(PROC / "fund_master_clean.csv", keep_default_na=False)
master["benchmark_index_name"] = master["benchmark_index_name"].replace("", None)
hold = pd.read_csv(PROC / "portfolio_holdings_clean.csv", keep_default_na=False, parse_dates=["portfolio_date"])
cat = pd.read_csv(PROC / "category_inflows_clean.csv", keep_default_na=False, parse_dates=["month_start"])
bench = pd.read_csv(PROC / "benchmark_indices_clean.csv", keep_default_na=False, parse_dates=["date"])

dim_benchmark = pd.DataFrame({"index_name": sorted(bench["index_name"].unique())})
dim_stock = hold[["stock_symbol", "stock_name", "sector"]].drop_duplicates("stock_symbol").sort_values("stock_symbol")
fund = master[["amfi_code", "scheme_name", "fund_house", "category", "sub_category", "plan", "launch_date", "benchmark",
               "benchmark_index_name", "exit_load_pct", "min_sip_amount", "min_lumpsum_amount", "fund_manager",
               "risk_category", "sebi_category_code"]]
f_perf = perf[["amfi_code", "return_1yr_pct", "return_3yr_pct", "return_5yr_pct", "benchmark_3yr_pct", "alpha",
               "beta", "sharpe_ratio", "sortino_ratio", "std_dev_ann_pct", "max_drawdown_pct",
               "aum_crore", "expense_ratio_pct", "morningstar_rating", "anomaly_flag"]]
f_hold = hold.assign(date_key=date_key(hold["portfolio_date"]))[
    ["amfi_code", "stock_symbol", "date_key", "weight_pct", "market_value_cr", "current_price_inr", "anomaly_flag"]]
f_cat = cat.assign(month_start_key=date_key(cat["month_start"]))[["month_start_key", "category", "net_inflow_crore", "anomaly_flag"]]
f_bench = bench.assign(date_key=date_key(bench["date"]))[["index_name", "date_key", "close_value", "anomaly_flag"]]
# 4. facts
f_nav = nav.assign(date_key=date_key(nav["date"]))[["amfi_code", "date_key", "nav", "is_filled"]]
f_txn = txn.assign(date_key=date_key(txn["transaction_date"]))[
    ["txn_id", "investor_id", "date_key", "amfi_code", "transaction_type", "amount_inr", "state", "city",
     "city_tier", "age_group", "gender", "annual_income_lakh", "payment_mode", "kyc_status"]]
f_aum = aum.assign(date_key=date_key(aum["date"]))[
    ["fund_house", "date_key", "aum_lakh_crore", "aum_crore", "num_schemes", "anomaly_flag"]]
f_sip = sip.assign(month_start_key=date_key(sip["month_start"]), yoy_growth_pct=pd.to_numeric(sip["yoy_growth_pct"], errors="coerce"))[
    ["month_start_key", "sip_inflow_crore", "active_sip_accounts_crore", "new_sip_accounts_lakh",
     "sip_aum_lakh_crore", "yoy_growth_pct", "anomaly_flag"]]
f_folio = folio.assign(month_start_key=date_key(folio["month_start"]))[
    ["month_start_key", "total_folios_crore", "equity_folios_crore", "debt_folios_crore",
     "hybrid_folios_crore", "others_folios_crore", "anomaly_flag"]]

loaded = {}
with engine.begin() as conn:
    for name, frame in [("dim_date", d), ("dim_benchmark", dim_benchmark), ("dim_stock", dim_stock), ("dim_fund", fund), ("fact_nav", f_nav), ("fact_transactions", f_txn),
                        ("fact_performance", f_perf), ("fact_aum", f_aum),
                        ("fact_sip_inflows", f_sip), ("fact_folio_count", f_folio),
                        ("fact_holdings", f_hold), ("fact_benchmark_index", f_bench),
                        ("fact_category_inflows", f_cat)]:
        frame.to_sql(name, conn, if_exists="append", index=False, chunksize=5000)
        loaded[name] = len(frame)

# 5. verification
ok = True
with engine.connect() as conn:
    print(f"{'table':20s} {'csv/df rows':>12s} {'db rows':>10s}")
    for name, n in loaded.items():
        n_db = conn.execute(text(f"SELECT COUNT(*) FROM {name}")).scalar()
        flag = "OK" if n == n_db else "MISMATCH"
        ok &= n == n_db
        print(f"{name:20s} {n:12d} {n_db:10d}  {flag}")
    src_nav = sum(1 for _ in open(PROC / "nav_history_clean.csv")) - 1
    src_txn = sum(1 for _ in open(PROC / "investor_transactions_clean.csv")) - 1
    ok &= conn.execute(text("SELECT COUNT(*) FROM fact_nav")).scalar() == src_nav
    ok &= conn.execute(text("SELECT COUNT(*) FROM fact_transactions")).scalar() == src_txn
    src_perf = sum(1 for _ in open(ROOT / "data/raw/scheme_performance.csv")) - 1
    raw_nav = sum(1 for _ in open(ROOT / "data/raw/nav_history.csv")) - 1
    raw_txn = sum(1 for _ in open(ROOT / "data/raw/investor_transactions.csv")) - 1
    orig = conn.execute(text("SELECT COUNT(*) FROM fact_nav WHERE is_filled=0")).scalar()
    ok &= orig == raw_nav
    ok &= conn.execute(text("SELECT COUNT(*) FROM fact_transactions")).scalar() == raw_txn
    ok &= conn.execute(text("SELECT COUNT(*) FROM fact_performance")).scalar() == src_perf
    print(f"raw CSV rows: nav {raw_nav} (db is_filled=0: {orig}), transactions {raw_txn}, performance {src_perf}")
    for tbl, src in [("fact_aum", "aum_by_fund_house"), ("fact_sip_inflows", "monthly_sip_inflows"),
                     ("fact_folio_count", "industry_folio_count"), ("fact_holdings", "portfolio_holdings"),
                     ("fact_benchmark_index", "benchmark_indices"), ("dim_fund", "fund_master"),
                     ("fact_category_inflows", "category_inflows")]:
        raw_n = sum(1 for _ in open(ROOT / f"data/raw/{src}.csv")) - 1
        db_n = conn.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar()
        ok &= raw_n == db_n
        print(f"raw {src}: {raw_n} rows -> {tbl}: {db_n}")
    fk = conn.execute(text("PRAGMA foreign_key_check")).fetchall()
    print("foreign_key_check violations:", len(fk))
    ok &= len(fk) == 0
    print("integrity_check:", conn.execute(text("PRAGMA integrity_check")).scalar())

sys.exit(0 if ok else 1)
