# Bluestock MF – Data Dictionary

Database: `bluestock_mf.db` (SQLite star schema, DDL in `schema.sql`).
Cleaning logic: `scripts/clean_data.py` · Load logic: `scripts/load_db.py` · Cleaning counts: `data/processed/cleaning_log.txt`.

**Scope note:** this version covers the three source files received so far (`02_nav_history`, `07_scheme_performance`, `08_investor_transactions`). Other source files from the 10-file set are not yet included.

## Source → processed → table map

| Source file (`data/raw/`) | Cleaned file (`data/processed/`) | Database tables |
|---|---|---|
| `nav_history.csv` (46,000 rows) | `nav_history_clean.csv` (64,320 rows) | `fact_nav`, `dim_date` |
| `investor_transactions.csv` (32,778 rows) | `investor_transactions_clean.csv` (32,778 rows) | `fact_transactions` |
| `scheme_performance.csv` (40 rows) | `scheme_performance_clean.csv` (40 rows) | `dim_fund`, `fact_performance`, `fact_aum` |

## Cleaning rules applied

| Dataset | Rule | Result on this data |
|---|---|---|
| NAV | Parse `date` to datetime; sort by `amfi_code`, `date`; drop duplicate (`amfi_code`,`date`); NAV must be > 0 | 0 duplicates, 0 invalid NAVs |
| NAV | Reindex each fund to every calendar day and forward-fill weekends/holidays; `is_filled = 1` marks filled rows | +18,320 filled rows (46,000 original kept) |
| Transactions | Standardise `transaction_type` to SIP / Lumpsum / Redemption; `amount_inr` > 0; ISO dates; `kyc_status` in {Verified, Pending, Rejected} | 0 rows changed or dropped (source already conformed) |
| Transactions | Informational flags only (rows kept): weekend-dated transactions; investors with mixed KYC status across rows | 9,231 weekend rows; 1,974 investors with both Verified and Pending rows |
| Performance | All metric columns numeric; `expense_ratio_pct` within 0.1–2.5; anomaly flags written to `anomaly_flag` | 0 range violations; 5 rows flagged (see below) |

### Performance anomaly flags (rows kept, not altered)

| Flag | Rows | Meaning |
|---|---|---|
| `sharpe_equals_3yr_return_suspect` | 3 (ICICI Pru, Kotak, ABSL Liquid funds) | `sharpe_ratio` is identical to `return_3yr_pct`, which looks like a source-generation error. Averages of `sharpe_ratio` (e.g. Q9) are inflated by these rows |
| `category_label_inconsistent_index_vs_index_etf` | 2 | "Index" and "Index/ETF" are separate labels for what is likely the same category |

Other checks that raised nothing: z-score > 3 on returns, `alpha` ≠ 3Y return − benchmark, positive drawdown, rating outside 1–5, AUM ≤ 0.

---

## dim_fund — one row per scheme
Source: `scheme_performance.csv`.

| Column | Type | Definition |
|---|---|---|
| `amfi_code` (PK) | INTEGER | AMFI scheme code, the unique identifier of a scheme; joins all fact tables |
| `scheme_name` | TEXT | Full scheme name including plan and option |
| `fund_house` | TEXT | Asset management company (AMC) |
| `category` | TEXT | Scheme category (Large Cap, Mid Cap, Small Cap, Liquid, Gilt, ELSS, …) |
| `plan` | TEXT | `Regular` (distributor commission, higher cost) or `Direct` (no commission, lower cost) |
| `risk_grade` | TEXT | Risk label: Low, Moderate, Moderately High, High, Very High |

## dim_date — one row per calendar day (2022-01-03 … 2026-05-29)
Generated in `scripts/load_db.py`.

| Column | Type | Definition |
|---|---|---|
| `date_key` (PK) | INTEGER | Surrogate key, `yyyymmdd` |
| `date` | TEXT | ISO date `yyyy-mm-dd` |
| `year`, `quarter`, `month` | INTEGER | Calendar parts |
| `month_name`, `day_name` | TEXT | English names |
| `year_month` | TEXT | `yyyy-mm`, convenient for monthly grouping |
| `day` | INTEGER | Day of month |
| `day_of_week` | INTEGER | 0 = Monday … 6 = Sunday |
| `is_weekend` | INTEGER | 1 for Saturday/Sunday |
| `fiscal_year` | TEXT | Indian fiscal year (April–March), e.g. `FY2024-25` |

## fact_nav — daily NAV per scheme (grain: scheme × calendar day)
Source: `nav_history.csv`.

| Column | Type | Definition |
|---|---|---|
| `amfi_code` (PK, FK → dim_fund) | INTEGER | Scheme |
| `date_key` (PK, FK → dim_date) | INTEGER | NAV date |
| `nav` | REAL | Net Asset Value per unit in INR; always > 0 |
| `is_filled` | INTEGER | 0 = original source row (weekday); 1 = carried forward from the previous available NAV |

## fact_transactions — one row per investor transaction
Source: `investor_transactions.csv` (2024-01-01 … 2025-05-30).

| Column | Type | Definition |
|---|---|---|
| `txn_id` (PK) | INTEGER | Surrogate id assigned during cleaning (ordered by date, investor, fund) |
| `investor_id` | TEXT | Investor identifier (5,000 distinct) |
| `date_key` (FK → dim_date) | INTEGER | Transaction date |
| `amfi_code` (FK → dim_fund) | INTEGER | Scheme transacted |
| `transaction_type` | TEXT | `SIP` (recurring instalment), `Lumpsum` (one-time purchase), `Redemption` (sale; money out) |
| `amount_inr` | REAL | Transaction amount in INR, always positive; direction comes from `transaction_type` |
| `state`, `city` | TEXT | Investor location |
| `city_tier` | TEXT | `T30` (top-30 cities) or `B30` (beyond top-30) |
| `age_group` | TEXT | 18-25, 26-35, 36-45, 46-55, 56+ |
| `gender` | TEXT | Male / Female |
| `annual_income_lakh` | REAL | Annual income in INR lakh |
| `payment_mode` | TEXT | UPI, Net Banking, Cheque, Mandate |
| `kyc_status` | TEXT | `Verified`, `Pending` (also allowed: `Rejected`, `Unknown`). Recorded per transaction, so one investor can appear with both values |

## fact_performance — scheme metrics (grain: one row per scheme, undated snapshot)
Source: `scheme_performance.csv`.

| Column | Type | Definition |
|---|---|---|
| `amfi_code` (PK, FK → dim_fund) | INTEGER | Scheme |
| `return_1yr_pct`, `return_3yr_pct`, `return_5yr_pct` | REAL | Annualised trailing returns, % |
| `benchmark_3yr_pct` | REAL | Benchmark 3-year return, % |
| `alpha` | REAL | Excess return over benchmark; in this data equals `return_3yr_pct − benchmark_3yr_pct` |
| `beta` | REAL | Sensitivity to the benchmark (1 = moves with market) |
| `sharpe_ratio` | REAL | Return per unit of total risk (see anomaly note for Liquid funds) |
| `sortino_ratio` | REAL | Return per unit of downside risk |
| `std_dev_ann_pct` | REAL | Annualised standard deviation of returns, % |
| `max_drawdown_pct` | REAL | Largest peak-to-trough fall, % (negative) |
| `expense_ratio_pct` | REAL | Annual expense ratio, %; constrained to 0.1–2.5 |
| `morningstar_rating` | INTEGER | Star rating, 1–5 |
| `anomaly_flag` | TEXT | Semicolon-separated data-quality flags; empty string = none |

## fact_aum — assets under management (grain: one row per scheme, undated snapshot)
Source: `scheme_performance.csv`, column `aum_crore`.

| Column | Type | Definition |
|---|---|---|
| `amfi_code` (PK, FK → dim_fund) | INTEGER | Scheme |
| `aum_crore` | REAL | Assets under management in INR crore (1 crore = 10 million) |
| `as_of_date_key` (FK → dim_date) | INTEGER | NULL: the source gives no snapshot date |

## Known limitations
- AUM and performance are single snapshots with no as-of date, so AUM growth over time cannot be derived.
- Transaction history (to 2025-05-30) is shorter than NAV history (to 2026-05-29); SIP year-over-year growth (Q3) compares January–May 2025 with January–May 2024 only.
- Transaction `amount_inr` for SIP/Lumpsum divided by NAV gives only an estimate of units (Q10); no unit counts are in the source.
