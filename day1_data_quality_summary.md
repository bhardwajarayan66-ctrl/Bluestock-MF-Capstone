# Day 1 Data Quality Summary

## Datasets loaded

- `01_fund_master`: 40 rows x 15 cols
- `02_nav_history`: 46000 rows x 3 cols
- `03_aum_by_fund_house`: 90 rows x 5 cols
- `04_monthly_sip_inflows`: 48 rows x 6 cols
- `05_category_inflows`: 144 rows x 3 cols
- `06_industry_folio_count`: 21 rows x 6 cols
- `07_scheme_performance`: 40 rows x 19 cols
- `08_investor_transactions`: 32778 rows x 13 cols
- `09_portfolio_holdings`: 322 rows x 8 cols
- `10_benchmark_indices`: 8050 rows x 3 cols

## Anomalies

- 04_monthly_sip_inflows: column 'yoy_growth_pct' has 12 nulls (25.0%)
- nav_history: dates 2022-01-03 to 2026-05-29 (data ends well before today)
- nav_history: 9 daily NAV moves above 5% (check for splits/bad ticks)
- nav_history: 0 duplicate (code, date) rows
- investor_transactions: dates 2024-01-01 to 2025-05-30 (shorter than NAV window)
- investor_transactions: 8.0% of transactions have KYC Pending
- investor_transactions: 0 rows with unknown amfi_code
- monthly_sip_inflows: identical inflow repeated in consecutive months ['2023-05', '2024-04', '2024-06']
- monthly_sip_inflows: new_sip_accounts_lakh outlier [['2025-04', 46.0]] (typical ~8-10)
- monthly_sip_inflows: sip_aum jumps 3.3 lakh crore at 2025-01 (series break)
- monthly_sip_inflows: active SIP accounts fall in ['2025-01', '2025-03']
- portfolio_holdings: no holdings for 6 schemes [100025, 101208, 118636, 119120, 120507, 120844] (debt/liquid)
- portfolio_holdings: max single-stock weight 38.18% (INFY in 119092)
- portfolio_holdings: same stock shows different current_price_inr across funds and market_value_cr is not consistent with weight_pct, so treat price/value columns as unreliable
- scheme_performance: sharpe_ratio equals return_3yr_pct for [120507, 120844, 101208] (looks like a copied column)
- scheme_performance: scheme AUM sums cover only 8%-50% of AMC AUM in aum_by_fund_house
- benchmark_indices: 10 fund_master benchmark names have no matching index_name; a mapping table is needed
- category_inflows: categories not in fund_master sub_category ['Hybrid', 'Sectoral/Thematic', 'Value/Contra']; period is only 2024-04 to 2025-03
- industry_folio_count: irregular reporting months (21 snapshots), not a uniform series

## Fund master

- fund_house: 10 unique
- category: 2 unique
- sub_category: 12 unique
- risk_category: 5 unique
- sebi_category_code: 9 unique

## AMFI code validation

- fund_master codes: 40 | nav_history codes: 40
- fund_master codes missing from nav_history: 0 []
- nav_history codes not in fund_master: 0 []
- RESULT: PASS - every fund_master code exists in nav_history
