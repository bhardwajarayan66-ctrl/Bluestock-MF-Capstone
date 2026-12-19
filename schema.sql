-- Bluestock MF star schema (SQLite)
-- Run with:  sqlite3 bluestock_mf.db < schema.sql
-- Foreign keys are enforced per-connection: PRAGMA foreign_keys = ON;

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS fact_folio_count;
DROP TABLE IF EXISTS fact_sip_inflows;
DROP TABLE IF EXISTS fact_aum;
DROP TABLE IF EXISTS fact_performance;
DROP TABLE IF EXISTS fact_transactions;
DROP TABLE IF EXISTS fact_nav;
DROP TABLE IF EXISTS dim_date;
DROP TABLE IF EXISTS dim_fund;

-- ---------------------------------------------------------------- dimensions

-- One row per scheme (source: scheme_performance.csv; codes cross-checked against nav_history).
CREATE TABLE dim_fund (
    amfi_code      INTEGER PRIMARY KEY,
    scheme_name    TEXT NOT NULL,
    fund_house     TEXT NOT NULL,
    category       TEXT NOT NULL,
    plan           TEXT NOT NULL CHECK (plan IN ('Regular', 'Direct')),
    risk_grade     TEXT NOT NULL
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
