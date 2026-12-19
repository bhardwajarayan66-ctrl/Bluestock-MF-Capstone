# Bluestock MF – Data Dictionary

Database: `bluestock_mf.db` (SQLite star schema, DDL in `schema.sql`).
Cleaning logic: `scripts/clean_data.py` · Load logic: `scripts/load_db.py` · Cleaning counts: `data/processed/cleaning_log.txt`.

**Scope note:** this version covers 6 of the 10 source files (`02_nav_history`, `03_aum_by_fund_house`, `04_monthly_sip_inflows`, `06_industry_folio_count`, `07_scheme_performance`, `08_investor_transactions`). Files 01, 05, 09 and 10 have not been received yet.

## Source → processed → table map

| Source file (`data/raw/`) | Cleaned file (`data/processed/`) | Database tables |
|---|---|---|
| `nav_history.csv` (46,000 rows) | `nav_history_clean.csv` (64,320 rows) | `fact_nav`, `dim_date` |
| `investor_transactions.csv` (32,778 rows) | `investor_transactions_clean.csv` (32,778 rows) | `fact_transactions` |
| `scheme_performance.csv` (40 rows) | `scheme_performance_clean.csv` (40 rows) | `dim_fund`, `fact_performance` |
| `aum_by_fund_house.csv` (90 rows) | `aum_by_fund_house_clean.csv` (90 rows) | `fact_aum` |
| `monthly_sip_inflows.csv` (48 rows) | `monthly_sip_inflows_clean.csv` (48 rows) | `fact_sip_inflows` |
| `industry_folio_count.csv` (21 rows) | `industry_folio_count_clean.csv` (21 rows) | `fact_folio_count` |

## Cleaning rules applied

| Dataset | Rule | Result on this data |
|---|---|---|
| NAV | Parse `date` to datetime; sort by `amfi_code`, `date`; drop duplicate (`amfi_code`,`date`); NAV must be > 0 | 0 duplicates, 0 invalid NAVs |
| NAV | Reindex each fund to every calendar day and forward-fill weekends/holidays; `is_filled = 1` marks filled rows | +18,320 filled rows (46,000 original kept) |
| Transactions | Standardise `transaction_type` to SIP / Lumpsum / Redemption; `amount_inr` > 0; ISO dates; `kyc_status` in {Verified, Pending, Rejected} | 0 rows changed or dropped (source already conformed) |
| Transactions | Informational flags only (rows kept): weekend-dated transactions; investors with mixed KYC status across rows | 9,231 weekend rows; 1,974 investors with both Verified and Pending rows |
| Performance | All metric columns numeric; `expense_ratio_pct` within 0.1–2.5; anomaly flags written to `anomaly_flag` | 0 range violations; 5 rows flagged (see below) |
| AUM by fund house | Numeric/date validation; no duplicate (date, fund house); `aum_crore` = `aum_lakh_crore` × 100,000; fund houses must exist in the scheme file | 0 violations; the second upload of this file was byte-identical and ignored |
| SIP inflows | `month` → first-of-month date; numeric and > 0; `yoy_growth_pct` recomputed from `sip_inflow_crore` and compared | 0 mismatches; 7 rows flagged (see below) |
| Folio count | `month` → first-of-month date; numeric and > 0; category folios must sum to the total (±0.05) | 0 violations; snapshots are irregular, not interpolated |

### Performance anomaly flags (rows kept, not altered)

| Flag | Rows | Meaning |
|---|---|---|
| `sharpe_equals_3yr_return_suspect` | 3 (ICICI Pru, Kotak, ABSL Liquid funds) | `sharpe_ratio` is identical to `return_3yr_pct`, which looks like a source-generation error. Averages of `sharpe_ratio` (e.g. Q9) are inflated by these rows |
| `category_label_inconsistent_index_vs_index_etf` | 2 | "Index" and "Index/ETF" are separate labels for what is likely the same category |

### Industry-file flags (rows kept, values not altered)

| File | Flag | Rows | Detail |
|---|---|---|---|
| SIP inflows | `new_sip_accounts_outlier` | 1 | 2025-04: 46.0 lakh new accounts vs a median of ~9.2 — likely a data-entry error |
| SIP inflows | `sip_aum_mom_jump_gt_5pct_possible_series_break` | 2 | 2025-01 (9.70 → 13.00) and 2025-08 (14.05 → 15.18 lakh crore); suggests a definition change or splice |
| SIP inflows | `sip_inflow_identical_to_prior_month` | 3 | 2023-05, 2024-04, 2024-06 repeat the previous month exactly (possible carried-forward values) |
| SIP inflows | `active_accounts_decreased` | 2 | 2025-01 and 2025-03 |
| Folio count | `total_folios_decreased` | 1 | 2022-07 is below 2022-04 |
| AUM by fund house | `aum_unchanged_vs_prior_snapshot_possible_stale` | 1 | SBI AUM is exactly 12.5 lakh crore at both 2025-03-31 and 2025-12-31 |

Other performance checks that raised nothing: z-score > 3 on returns, `alpha` ≠ 3Y return − benchmark, positive drawdown, rating outside 1–5, AUM ≤ 0.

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

## dim_date — one row per calendar day (2022-01-01 … 2026-05-29)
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
| `aum_crore` | REAL | Scheme-level AUM in INR crore (undated snapshot, as given in the scheme file) |
| `expense_ratio_pct` | REAL | Annual expense ratio, %; constrained to 0.1–2.5 |
| `morningstar_rating` | INTEGER | Star rating, 1–5 |
| `anomaly_flag` | TEXT | Semicolon-separated data-quality flags; empty string = none |

## fact_aum — AUM by fund house (grain: fund house × snapshot date)
Source: `aum_by_fund_house.csv`. 10 fund houses × 9 irregular snapshot dates (2022-03-31 … 2025-12-31).

| Column | Type | Definition |
|---|---|---|
| `fund_house` (PK) | TEXT | AMC name; matches `dim_fund.fund_house` |
| `date_key` (PK, FK → dim_date) | INTEGER | Snapshot date |
| `aum_lakh_crore` | REAL | AUM in INR lakh crore (1 lakh crore = 1 trillion INR) |
| `aum_crore` | INTEGER | AUM in INR crore; equals `aum_lakh_crore` × 100,000 |
| `num_schemes` | INTEGER | Number of schemes the house runs (identical at every date in the source) |
| `anomaly_flag` | TEXT | Data-quality flags; empty = none |

## fact_sip_inflows — industry SIP statistics (grain: month)
Source: `monthly_sip_inflows.csv`, 2022-01 … 2025-12.

| Column | Type | Definition |
|---|---|---|
| `month_start_key` (PK, FK → dim_date) | INTEGER | First day of the month, `yyyymmdd` |
| `sip_inflow_crore` | REAL | Total SIP contributions received in the month, INR crore |
| `active_sip_accounts_crore` | REAL | Active SIP accounts, in crore |
| `new_sip_accounts_lakh` | REAL | New SIP accounts registered in the month, in lakh |
| `sip_aum_lakh_crore` | REAL | AUM held through SIPs, INR lakh crore |
| `yoy_growth_pct` | REAL | Year-over-year growth of `sip_inflow_crore`, %; NULL for the first 12 months. Verified against recomputation |
| `anomaly_flag` | TEXT | Data-quality flags; empty = none |

## fact_folio_count — industry folio counts (grain: reported snapshot month)
Source: `industry_folio_count.csv`, 21 snapshots 2022-01 … 2025-12 (gaps of 1–3 months).

| Column | Type | Definition |
|---|---|---|
| `month_start_key` (PK, FK → dim_date) | INTEGER | First day of the month, `yyyymmdd` |
| `total_folios_crore` | REAL | Total investor folios, in crore |
| `equity_folios_crore`, `debt_folios_crore`, `hybrid_folios_crore`, `others_folios_crore` | REAL | Folios by scheme type, in crore; sum to the total within rounding (≤ 0.01) |
| `anomaly_flag` | TEXT | Data-quality flags; empty = none |

## Known limitations
- Scheme-level AUM and performance (`fact_performance`) are single snapshots with no as-of date. Time-based AUM analysis uses fund-house AUM in `fact_aum`. Scheme AUM in the performance file does not add up to fund-house AUM (the file holds only 40 schemes).
- Transaction history (to 2025-05-30) is shorter than NAV history (to 2026-05-29); SIP year-over-year growth (Q3) compares January–May 2025 with January–May 2024 only.
- Folio snapshots are irregular, so month-over-month folio growth is not comparable across gaps.
- Industry SIP figures (`fact_sip_inflows`) cover the whole market, while `fact_transactions` is a sample of 5,000 investors; their SIP growth rates are not expected to match.
- Transaction `amount_inr` for SIP/Lumpsum divided by NAV gives only an estimate of units (Q10); no unit counts are in the source.
