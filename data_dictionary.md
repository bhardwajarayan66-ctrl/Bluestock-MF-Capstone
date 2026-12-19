# Bluestock MF – Data Dictionary

Database: `bluestock_mf.db` (SQLite star schema, DDL in `schema.sql`).
Cleaning logic: `scripts/clean_data.py` · Load logic: `scripts/load_db.py` · Cleaning counts: `data/processed/cleaning_log.txt`.

**Scope note:** this version covers all 10 source files (`01_fund_master` … `10_benchmark_indices`). Files uploaded more than once (02, 03, 04, 06, 09) were byte-identical and loaded once.

## Source → processed → table map

| Source file (`data/raw/`) | Cleaned file (`data/processed/`) | Database tables |
|---|---|---|
| `nav_history.csv` (46,000 rows) | `nav_history_clean.csv` (64,320 rows) | `fact_nav`, `dim_date` |
| `investor_transactions.csv` (32,778 rows) | `investor_transactions_clean.csv` (32,778 rows) | `fact_transactions` |
| `fund_master.csv` (40 rows) | `fund_master_clean.csv` (40 rows) | `dim_fund` (and `dim_benchmark` mapping) |
| `scheme_performance.csv` (40 rows) | `scheme_performance_clean.csv` (40 rows) | `fact_performance` |
| `portfolio_holdings.csv` (322 rows) | `portfolio_holdings_clean.csv` (322 rows) | `dim_stock`, `fact_holdings` |
| `benchmark_indices.csv` (8,050 rows) | `benchmark_indices_clean.csv` (8,050 rows) | `dim_benchmark`, `fact_benchmark_index` |
| `aum_by_fund_house.csv` (90 rows) | `aum_by_fund_house_clean.csv` (90 rows) | `fact_aum` |
| `category_inflows.csv` (144 rows) | `category_inflows_clean.csv` (144 rows) | `fact_category_inflows` |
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
| Fund master | Parse `launch_date`; numeric checks; `plan` in Regular/Direct; expense ratio 0.1–2.5; every NAV code present; cross-check name, AMC, plan, sub-category, risk and expense ratio against `scheme_performance`; map benchmark label to an index series | 0 mismatches across all 6 cross-checks; 3 benchmark labels have no index series (left NULL) |
| Portfolio holdings | Numeric > 0; no duplicate (fund, stock, date); funds exist in master; weights sum to ~100 per fund; one name/sector per symbol | 0 invalid rows; weights 99.98–100.02; 6 debt funds have no holdings (expected) |
| Benchmark indices | Sort by index and date; close > 0; no duplicate (index, date); dates compared with the NAV trading-day calendar; daily move > 8% flagged | 0 invalid; all 7 indices have exactly the 1,150 NAV trading days. Not forward-filled |
| AUM by fund house | Numeric/date validation; no duplicate (date, fund house); `aum_crore` = `aum_lakh_crore` × 100,000; fund houses must exist in the scheme file | 0 violations; the second upload of this file was byte-identical and ignored |
| Category inflows | `month` → first-of-month date; numeric; no duplicate (month, category); grid completeness; outliers vs each category's median (modified z > 3.5); negatives flagged as net outflow, not rejected | 0 violations; complete 12 × 12 grid; 0 outliers, 0 outflows |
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

### Fund-master and holdings flags (rows kept, values not altered)

| File | Flag / finding | Rows | Detail |
|---|---|---|---|
| Fund master | `benchmark_has_no_index_series` | 3 | "NIFTY Midcap 50 TRI" (Axis Midcap), "NIFTY Large Midcap 250 TRI" (Mirae Emerging Bluechip), "CRISIL Short Term Bond Index" (HDFC Short Term Debt) have no series in `benchmark_indices`; `benchmark_index_name` is NULL rather than approximated with a different index |
| Holdings | `single_stock_weight_gt_10pct` | 149 of 322 | Many holdings exceed 10% of a fund, above the SEBI single-issuer limit for diversified equity funds; likely synthetic data |
| Holdings | `price_gt_2x_from_stock_median` | 92 | `current_price_inr` for one stock differs 2.2×–30.9× across funds on the same date, so it is not a reliable per-stock price |
| Holdings | (finding, no flag) | all | `market_value_cr` is unrelated to `weight_pct` (correlation 0.05; implied fund value varies widely within a fund), so market values should not be summed to a fund total |

Other performance checks that raised nothing: z-score > 3 on returns, `alpha` ≠ 3Y return − benchmark, positive drawdown, rating outside 1–5, AUM ≤ 0.

---

## dim_fund — one row per scheme
Source: `fund_master.csv`. Agrees with `scheme_performance.csv` on name, AMC, plan, sub-category, risk and expense ratio for all 40 schemes.

| Column | Type | Definition |
|---|---|---|
| `amfi_code` (PK) | INTEGER | AMFI scheme code, the unique identifier of a scheme; joins all fact tables |
| `scheme_name` | TEXT | Full scheme name including plan and option |
| `fund_house` | TEXT | Asset management company (AMC) |
| `category` | TEXT | Asset class: `Equity` or `Debt` |
| `sub_category` | TEXT | Scheme type (Large Cap, Mid Cap, Small Cap, Flexi Cap, ELSS, Liquid, Gilt, …). Equals `category` in the performance file |
| `plan` | TEXT | `Regular` (distributor commission, higher cost) or `Direct` (no commission, lower cost) |
| `launch_date` | TEXT | Scheme launch date, ISO |
| `benchmark` | TEXT | Benchmark index named in the fund master |
| `benchmark_index_name` (FK → dim_benchmark) | TEXT | Matching series in `benchmark_indices`; NULL for 3 schemes with no series |
| `exit_load_pct` | REAL | Exit load, % of redemption value |
| `min_sip_amount`, `min_lumpsum_amount` | INTEGER | Minimum SIP instalment / lumpsum purchase, INR |
| `fund_manager` | TEXT | Fund manager name |
| `risk_category` | TEXT | Risk label: Low, Moderate, Moderately High, High, Very High |
| `sebi_category_code` | TEXT | Internal SEBI-style category code (EC = equity, DC = debt, EI = index) |

*Expense ratio is stored once, in `fact_performance.expense_ratio_pct`; the fund master holds the same values.*

## dim_benchmark — benchmark index series
Source: distinct `index_name` values in `benchmark_indices.csv`: NIFTY50, NIFTY100, NIFTY500, NIFTY_MIDCAP150, BSE_SMALLCAP, CRISIL_LIQUID, CRISIL_GILT.

| Column | Type | Definition |
|---|---|---|
| `index_name` (PK) | TEXT | Index series identifier |

## dim_stock — stocks held by equity schemes
Source: `portfolio_holdings.csv` (30 stocks).

| Column | Type | Definition |
|---|---|---|
| `stock_symbol` (PK) | TEXT | Exchange ticker |
| `stock_name` | TEXT | Company name |
| `sector` | TEXT | Sector label |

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

## fact_holdings — equity portfolio holdings (grain: scheme × stock × reporting date)
Source: `portfolio_holdings.csv`. One reporting date (2025-12-31); 34 equity schemes, 322 holdings.

| Column | Type | Definition |
|---|---|---|
| `amfi_code` (PK, FK → dim_fund) | INTEGER | Scheme |
| `stock_symbol` (PK, FK → dim_stock) | TEXT | Stock held |
| `date_key` (PK, FK → dim_date) | INTEGER | Portfolio date |
| `weight_pct` | REAL | Holding as % of the scheme portfolio; sums to ~100 per scheme |
| `market_value_cr` | REAL | Market value of the holding, INR crore (see data-quality note: unrelated to weight) |
| `current_price_inr` | REAL | Stock price in INR as given (inconsistent across schemes for the same stock) |
| `anomaly_flag` | TEXT | Data-quality flags; empty = none |

## fact_benchmark_index — daily index closes (grain: index × trading day)
Source: `benchmark_indices.csv`, 2022-01-03 … 2026-05-29, 1,150 weekdays per index. Not forward-filled to weekends.

| Column | Type | Definition |
|---|---|---|
| `index_name` (PK, FK → dim_benchmark) | TEXT | Index series |
| `date_key` (PK, FK → dim_date) | INTEGER | Trading date |
| `close_value` | REAL | Index closing level, > 0 |
| `anomaly_flag` | TEXT | Data-quality flags; empty = none |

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

## fact_category_inflows — net inflow by category (grain: month × category)
Source: `category_inflows.csv`, April 2024 – March 2025 (FY2024-25), 12 categories.

| Column | Type | Definition |
|---|---|---|
| `month_start_key` (PK, FK → dim_date) | INTEGER | First day of the month, `yyyymmdd` |
| `category` (PK) | TEXT | Category label as given: Large Cap, Mid Cap, Small Cap, Flexi Cap, Large & Mid Cap, ELSS, Value/Contra, Sectoral/Thematic, Liquid, Short Duration, Gilt, Hybrid |
| `net_inflow_crore` | REAL | Industry net inflow into the category in the month, INR crore (purchases less redemptions); negative would mean net outflow |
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
- Index series are a different type (price/TRI) from NAV and are not forward-filled; join to `fact_nav` on trading days (`is_filled = 0`) to compare like with like.
- Three schemes have a benchmark with no matching series, so benchmark-relative analysis (e.g. NAV vs benchmark) covers 37 of 40 schemes.
- `fact_category_inflows` labels do not match `dim_fund.sub_category` exactly: Hybrid, Sectoral/Thematic and Value/Contra have no scheme in the fund master (which uses "Value" and also has Index and Index/ETF). It covers FY2024-25 only and is industry-wide, so it should not be joined to scheme-level flows without a deliberate mapping.
- Folio snapshots are irregular, so month-over-month folio growth is not comparable across gaps.
- Industry SIP figures (`fact_sip_inflows`) cover the whole market, while `fact_transactions` is a sample of 5,000 investors; their SIP growth rates are not expected to match.
- Transaction `amount_inr` for SIP/Lumpsum divided by NAV gives only an estimate of units (Q10); no unit counts are in the source.
