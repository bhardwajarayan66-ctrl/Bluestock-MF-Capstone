-- Bluestock MF star schema (SQLite)
-- Run with:  sqlite3 bluestock_mf.db < schema.sql
-- Foreign keys are enforced per-connection: PRAGMA foreign_keys = ON;

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS fact_category_inflows;
DROP TABLE IF EXISTS fact_benchmark_index;
DROP TABLE IF EXISTS fact_holdings;
DROP TABLE IF EXISTS fact_folio_count;
DROP TABLE IF EXISTS fact_sip_inflows;
DROP TABLE IF EXISTS fact_aum;
DROP TABLE IF EXISTS fact_performance;
DROP TABLE IF EXISTS fact_transactions;
DROP TABLE IF EXISTS fact_nav;
DROP TABLE IF EXISTS dim_date;
DROP TABLE IF EXISTS dim_fund;
DROP TABLE IF EXISTS dim_stock;
DROP TABLE IF EXISTS dim_benchmark;

-- ---------------------------------------------------------------- dimensions

-- Benchmark index series available in benchmark_indices.csv.
CREATE TABLE dim_benchmark (
    index_name     TEXT PRIMARY KEY      -- e.g. NIFTY100, CRISIL_LIQUID
);

-- Stocks held by the equity schemes (source: portfolio_holdings.csv).
CREATE TABLE dim_stock (
    stock_symbol   TEXT PRIMARY KEY,
    stock_name     TEXT NOT NULL,
    sector         TEXT NOT NULL
);

-- One row per scheme (source: fund_master.csv; cross-checked against scheme_performance and nav_history).
-- Expense ratio is held once, in fact_performance.expense_ratio_pct (identical in both source files).
CREATE TABLE dim_fund (
    amfi_code            INTEGER PRIMARY KEY,
    scheme_name          TEXT NOT NULL,
    fund_house           TEXT NOT NULL,
    category             TEXT NOT NULL CHECK (category IN ('Equity', 'Debt')),   -- asset class
    sub_category         TEXT NOT NULL,                                          -- Large Cap, Liquid, ...
    plan                 TEXT NOT NULL CHECK (plan IN ('Regular', 'Direct')),
    launch_date          TEXT NOT NULL,                                          -- ISO yyyy-mm-dd
    benchmark            TEXT NOT NULL,                                          -- label as given in the master
    benchmark_index_name TEXT,                                                   -- NULL when no matching series exists
    exit_load_pct        REAL NOT NULL CHECK (exit_load_pct >= 0),
    min_sip_amount       INTEGER NOT NULL CHECK (min_sip_amount > 0),
    min_lumpsum_amount   INTEGER NOT NULL CHECK (min_lumpsum_amount > 0),
    fund_manager         TEXT NOT NULL,
    risk_category        TEXT NOT NULL,                                          -- Low .. Very High
    sebi_category_code   TEXT NOT NULL,
    FOREIGN KEY (benchmark_index_name) REFERENCES dim_benchmark (index_name)
);

-- One row per calendar day (surrogate key = yyyymmdd).
CREATE TABLE dim_date (
    date_key       INTEGER PRIMARY KEY,  -- e.g. 20240131
    date           TEXT    NOT NULL UNIQUE,  -- ISO yyyy-mm-dd
    year           INTEGER NOT NULL,
    quarter        INTEGER NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    month          INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    month_name     TEXT    NOT NULL,
    year_month     TEXT    NOT NULL,     -- yyyy-mm
    day            INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    day_of_week    INTEGER NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),  -- 0 = Monday
    day_name       TEXT    NOT NULL,
    is_weekend     INTEGER NOT NULL CHECK (is_weekend IN (0, 1)),
    fiscal_year    TEXT    NOT NULL      -- Indian FY, e.g. FY2024-25 (Apr-Mar)
);

-- --------------------------------------------------------------------- facts

-- Daily NAV per scheme. is_filled = 1 where the value was forward-filled
-- (weekend / holiday), 0 where it is an original source row.
CREATE TABLE fact_nav (
    amfi_code      INTEGER NOT NULL,
    date_key       INTEGER NOT NULL,
    nav            REAL    NOT NULL CHECK (nav > 0),
    is_filled      INTEGER NOT NULL DEFAULT 0 CHECK (is_filled IN (0, 1)),
    PRIMARY KEY (amfi_code, date_key),
    FOREIGN KEY (amfi_code) REFERENCES dim_fund (amfi_code),
    FOREIGN KEY (date_key)  REFERENCES dim_date (date_key)
);

-- One row per investor transaction. amount_inr is always positive; direction is
-- given by transaction_type (Redemption = money out).
CREATE TABLE fact_transactions (
    txn_id              INTEGER PRIMARY KEY,
    investor_id         TEXT    NOT NULL,
    date_key            INTEGER NOT NULL,
    amfi_code           INTEGER NOT NULL,
    transaction_type    TEXT    NOT NULL CHECK (transaction_type IN ('SIP', 'Lumpsum', 'Redemption')),
    amount_inr          REAL    NOT NULL CHECK (amount_inr > 0),
    state               TEXT    NOT NULL,
    city                TEXT    NOT NULL,
    city_tier           TEXT    NOT NULL CHECK (city_tier IN ('T30', 'B30')),
    age_group           TEXT    NOT NULL,
    gender              TEXT    NOT NULL,
    annual_income_lakh  REAL,
    payment_mode        TEXT    NOT NULL,
    kyc_status          TEXT    NOT NULL CHECK (kyc_status IN ('Verified', 'Pending', 'Rejected', 'Unknown')),
    FOREIGN KEY (amfi_code) REFERENCES dim_fund (amfi_code),
    FOREIGN KEY (date_key)  REFERENCES dim_date (date_key)
);
CREATE INDEX idx_txn_date     ON fact_transactions (date_key);
CREATE INDEX idx_txn_fund     ON fact_transactions (amfi_code);
CREATE INDEX idx_txn_investor ON fact_transactions (investor_id);
CREATE INDEX idx_txn_state    ON fact_transactions (state);

-- Point-in-time scheme metrics, one row per fund (source has no as-of date), incl. scheme AUM.
-- anomaly_flag lists data-quality reasons raised by scripts/clean_data.py ('' = none).
CREATE TABLE fact_performance (
    amfi_code           INTEGER PRIMARY KEY,
    return_1yr_pct      REAL,
    return_3yr_pct      REAL,
    return_5yr_pct      REAL,
    benchmark_3yr_pct   REAL,
    alpha               REAL,
    beta                REAL,
    sharpe_ratio        REAL,
    sortino_ratio       REAL,
    std_dev_ann_pct     REAL,
    max_drawdown_pct    REAL,
    aum_crore           REAL CHECK (aum_crore IS NULL OR aum_crore >= 0),  -- scheme AUM snapshot, INR crore (undated)
    expense_ratio_pct   REAL CHECK (expense_ratio_pct IS NULL OR expense_ratio_pct BETWEEN 0.1 AND 2.5),
    morningstar_rating  INTEGER CHECK (morningstar_rating IS NULL OR morningstar_rating BETWEEN 1 AND 5),
    anomaly_flag        TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (amfi_code) REFERENCES dim_fund (amfi_code)
);

-- AUM by fund house at each reported snapshot date (source: aum_by_fund_house.csv).
-- Snapshots are irregular (9 dates between 2022-03-31 and 2025-12-31).
CREATE TABLE fact_aum (
    fund_house       TEXT    NOT NULL,
    date_key         INTEGER NOT NULL,
    aum_lakh_crore   REAL    NOT NULL CHECK (aum_lakh_crore > 0),
    aum_crore        INTEGER NOT NULL CHECK (aum_crore > 0),
    num_schemes      INTEGER NOT NULL CHECK (num_schemes > 0),
    anomaly_flag     TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (fund_house, date_key),
    FOREIGN KEY (date_key) REFERENCES dim_date (date_key)
);

-- Industry-wide monthly SIP statistics (source: monthly_sip_inflows.csv).
-- month_start_key = first day of the month as yyyymmdd.
CREATE TABLE fact_sip_inflows (
    month_start_key            INTEGER PRIMARY KEY,
    sip_inflow_crore           REAL NOT NULL CHECK (sip_inflow_crore > 0),
    active_sip_accounts_crore  REAL NOT NULL CHECK (active_sip_accounts_crore > 0),
    new_sip_accounts_lakh      REAL NOT NULL CHECK (new_sip_accounts_lakh > 0),
    sip_aum_lakh_crore         REAL NOT NULL CHECK (sip_aum_lakh_crore > 0),
    yoy_growth_pct             REAL,            -- NULL for the first 12 months
    anomaly_flag               TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (month_start_key) REFERENCES dim_date (date_key)
);

-- Industry folio counts (source: industry_folio_count.csv). Irregular snapshots, not every month.
CREATE TABLE fact_folio_count (
    month_start_key       INTEGER PRIMARY KEY,
    total_folios_crore    REAL NOT NULL CHECK (total_folios_crore > 0),
    equity_folios_crore   REAL NOT NULL,
    debt_folios_crore     REAL NOT NULL,
    hybrid_folios_crore   REAL NOT NULL,
    others_folios_crore   REAL NOT NULL,
    anomaly_flag          TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (month_start_key) REFERENCES dim_date (date_key)
);

-- Equity portfolio holdings at one reporting date (source: portfolio_holdings.csv).
-- Debt schemes have no holdings in the source. anomaly_flag lists data-quality reasons.
CREATE TABLE fact_holdings (
    amfi_code          INTEGER NOT NULL,
    stock_symbol       TEXT    NOT NULL,
    date_key           INTEGER NOT NULL,
    weight_pct         REAL    NOT NULL CHECK (weight_pct > 0 AND weight_pct <= 100),
    market_value_cr    REAL    NOT NULL CHECK (market_value_cr > 0),
    current_price_inr  REAL    NOT NULL CHECK (current_price_inr > 0),
    anomaly_flag       TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (amfi_code, stock_symbol, date_key),
    FOREIGN KEY (amfi_code)    REFERENCES dim_fund (amfi_code),
    FOREIGN KEY (stock_symbol) REFERENCES dim_stock (stock_symbol),
    FOREIGN KEY (date_key)     REFERENCES dim_date (date_key)
);
CREATE INDEX idx_holdings_stock ON fact_holdings (stock_symbol);

-- Daily benchmark index closes (source: benchmark_indices.csv). Trading days only (no weekend fill).
CREATE TABLE fact_benchmark_index (
    index_name     TEXT    NOT NULL,
    date_key       INTEGER NOT NULL,
    close_value    REAL    NOT NULL CHECK (close_value > 0),
    anomaly_flag   TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (index_name, date_key),
    FOREIGN KEY (index_name) REFERENCES dim_benchmark (index_name),
    FOREIGN KEY (date_key)   REFERENCES dim_date (date_key)
);

-- Monthly net inflow by scheme category, industry-wide (source: category_inflows.csv; Apr 2024 - Mar 2025).
-- category labels are kept as given; they do not map 1:1 to dim_fund.sub_category
-- (Hybrid, Sectoral/Thematic and Value/Contra have no scheme in dim_fund), so there is no FK.
CREATE TABLE fact_category_inflows (
    month_start_key   INTEGER NOT NULL,
    category          TEXT    NOT NULL,
    net_inflow_crore  REAL    NOT NULL,          -- INR crore; negative would mean net outflow
    anomaly_flag      TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (month_start_key, category),
    FOREIGN KEY (month_start_key) REFERENCES dim_date (date_key)
);
