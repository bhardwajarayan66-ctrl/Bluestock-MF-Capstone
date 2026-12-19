-- Bluestock MF: analytical queries (SQLite). Each query starts with a "-- Qn:" header.

-- Q1: Top 5 funds by AUM
SELECT f.scheme_name, f.fund_house, f.sub_category, p.aum_crore
FROM fact_performance p
JOIN dim_fund f ON f.amfi_code = p.amfi_code
ORDER BY p.aum_crore DESC
LIMIT 5;

-- Q2: Average NAV per month for each fund (original NAV rows only, forward-filled days excluded)
SELECT f.scheme_name, d.year_month, ROUND(AVG(n.nav), 4) AS avg_nav, COUNT(*) AS trading_days
FROM fact_nav n
JOIN dim_fund f ON f.amfi_code = n.amfi_code
JOIN dim_date d ON d.date_key = n.date_key
WHERE n.is_filled = 0
GROUP BY f.scheme_name, d.year_month
ORDER BY f.scheme_name, d.year_month;

-- Q3: SIP year-over-year growth, like-for-like months only (Jan-May, since 2025 data ends 30 May)
WITH sip AS (
    SELECT d.year, d.month, SUM(t.amount_inr) AS sip_amount, COUNT(*) AS sip_count
    FROM fact_transactions t
    JOIN dim_date d ON d.date_key = t.date_key
    WHERE t.transaction_type = 'SIP' AND d.month <= 5
    GROUP BY d.year, d.month
)
SELECT cur.month,
       prev.sip_amount AS sip_2024,
       cur.sip_amount  AS sip_2025,
       ROUND((cur.sip_amount - prev.sip_amount) * 100.0 / prev.sip_amount, 2) AS yoy_amount_growth_pct,
       ROUND((cur.sip_count  - prev.sip_count)  * 100.0 / prev.sip_count,  2) AS yoy_count_growth_pct
FROM sip cur
JOIN sip prev ON prev.month = cur.month AND prev.year = cur.year - 1
WHERE cur.year = 2025
ORDER BY cur.month;

-- Q4: Transactions by state (count and value by type)
SELECT state,
       COUNT(*)                                                             AS txn_count,
       SUM(CASE WHEN transaction_type = 'SIP'        THEN 1 ELSE 0 END)     AS sip_txns,
       SUM(CASE WHEN transaction_type = 'Lumpsum'    THEN 1 ELSE 0 END)     AS lumpsum_txns,
       SUM(CASE WHEN transaction_type = 'Redemption' THEN 1 ELSE 0 END)     AS redemption_txns,
       ROUND(SUM(amount_inr) / 1e7, 2)                                      AS total_value_cr
FROM fact_transactions
GROUP BY state
ORDER BY txn_count DESC;

-- Q5: Funds with expense ratio below 1%
SELECT f.scheme_name, f.fund_house, f.plan, p.expense_ratio_pct, p.return_3yr_pct
FROM fact_performance p
JOIN dim_fund f ON f.amfi_code = p.amfi_code
WHERE p.expense_ratio_pct < 1
ORDER BY p.expense_ratio_pct;

-- Q6: Net flow per fund = (SIP + Lumpsum) - Redemption, in INR crore; with AUM for context
SELECT f.scheme_name,
       ROUND(SUM(CASE WHEN t.transaction_type = 'Redemption' THEN -t.amount_inr ELSE t.amount_inr END) / 1e7, 2) AS net_flow_cr,
       ROUND(SUM(CASE WHEN t.transaction_type IN ('SIP','Lumpsum') THEN t.amount_inr ELSE 0 END) / 1e7, 2)    AS inflow_cr,
       ROUND(SUM(CASE WHEN t.transaction_type = 'Redemption' THEN t.amount_inr ELSE 0 END) / 1e7, 2)           AS outflow_cr,
       p.aum_crore
FROM fact_transactions t
JOIN dim_fund f         ON f.amfi_code = t.amfi_code
JOIN fact_performance p ON p.amfi_code = t.amfi_code
GROUP BY f.scheme_name, p.aum_crore
ORDER BY net_flow_cr DESC;

-- Q7: Fund-house AUM growth between first and last snapshot, with market share among the 10 houses
WITH bounds AS (
    SELECT MIN(date_key) AS d0, MAX(date_key) AS d1 FROM fact_aum
),
first_last AS (
    SELECT s.fund_house, s.aum_crore AS aum_start, e.aum_crore AS aum_end
    FROM bounds b
    JOIN fact_aum s ON s.date_key = b.d0
    JOIN fact_aum e ON e.date_key = b.d1 AND e.fund_house = s.fund_house
)
SELECT fund_house,
       aum_start,
       aum_end,
       ROUND((aum_end - aum_start) * 100.0 / aum_start, 1)                              AS growth_pct,
       ROUND(100.0 * aum_start / SUM(aum_start) OVER (), 1)                             AS share_start_pct,
       ROUND(100.0 * aum_end   / SUM(aum_end)   OVER (), 1)                             AS share_end_pct,
       ROUND(100.0 * aum_end / SUM(aum_end) OVER () - 100.0 * aum_start / SUM(aum_start) OVER (), 1) AS share_change_pp
FROM first_last
ORDER BY aum_end DESC;

-- Q8: Pending-KYC share by state (share of transactions and of value)
SELECT state,
       COUNT(*)                                                                       AS txns,
       ROUND(100.0 * SUM(kyc_status = 'Pending') / COUNT(*), 2)                       AS pending_txn_pct,
       ROUND(100.0 * SUM(CASE WHEN kyc_status = 'Pending' THEN amount_inr ELSE 0 END)
                   / SUM(amount_inr), 2)                                              AS pending_value_pct
FROM fact_transactions
GROUP BY state
ORDER BY pending_txn_pct DESC;

-- Q9: Direct vs Regular plans: cost and performance
SELECT f.plan,
       COUNT(*)                            AS schemes,
       ROUND(AVG(p.expense_ratio_pct), 2)  AS avg_expense_ratio_pct,
       ROUND(AVG(p.return_1yr_pct), 2)     AS avg_1y_return_pct,
       ROUND(AVG(p.return_3yr_pct), 2)     AS avg_3y_return_pct,
       ROUND(AVG(p.sharpe_ratio), 2)       AS avg_sharpe
FROM dim_fund f
JOIN fact_performance p ON p.amfi_code = f.amfi_code
GROUP BY f.plan;

-- Q10: Estimated units bought per fund (SIP + Lumpsum amount / NAV on the transaction date).
-- Needs the forward-filled NAV: weekend-dated transactions would otherwise find no NAV.
SELECT f.scheme_name,
       COUNT(*)                                        AS buy_txns,
       SUM(n.is_filled)                                AS buys_priced_with_filled_nav,
       ROUND(SUM(t.amount_inr / n.nav), 2)             AS est_units_purchased
FROM fact_transactions t
JOIN fact_nav n  ON n.amfi_code = t.amfi_code AND n.date_key = t.date_key
JOIN dim_fund f  ON f.amfi_code = t.amfi_code
WHERE t.transaction_type IN ('SIP', 'Lumpsum')
GROUP BY f.scheme_name
ORDER BY est_units_purchased DESC
LIMIT 10;
