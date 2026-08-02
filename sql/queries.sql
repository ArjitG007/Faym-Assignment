-- =====================================================================
-- Transaction Data Analysis — SQL Solutions
-- Dialect: ANSI SQL / SQLite-compatible (window functions + CTEs)
-- Table:   transactions(Transaction_Time, User_Id, Transaction_Amt,
--                        Category, Transaction_Type, Txn_id, Month)
--          Category        = IMPS | IFT | UPI | NEFT | RTGS
--          Transaction_Type = CREDIT | DEBIT
-- =====================================================================

-- ---------------------------------------------------------------------
-- Q1. 7th highest DEBIT amount transacted through IMPS
-- DENSE_RANK is used (not ROW_NUMBER) so that tied amounts share a rank,
-- which is the correct semantics for "Nth highest value".
-- ---------------------------------------------------------------------
WITH ranked_imps_debits AS (
    SELECT
        Transaction_Amt,
        Txn_id,
        DENSE_RANK() OVER (ORDER BY Transaction_Amt DESC) AS amt_rank
    FROM transactions
    WHERE Category = 'IMPS'
      AND Transaction_Type = 'DEBIT'
)
SELECT Transaction_Amt AS seventh_highest_imps_debit_amount
FROM ranked_imps_debits
WHERE amt_rank = 7;
-- Result on supplied dataset: 9525


-- ---------------------------------------------------------------------
-- Q2. Number of transactions, category-wise (UPI, IMPS, RTGS, NEFT)
-- ---------------------------------------------------------------------
SELECT
    Category,
    COUNT(*) AS txn_count
FROM transactions
WHERE Category IN ('UPI', 'IMPS', 'RTGS', 'NEFT')
GROUP BY Category
ORDER BY txn_count DESC;
-- Result: IMPS 272 | UPI 86 | NEFT 33 | RTGS 21
-- (IFT also exists in the raw data with 89 txns but was outside the
--  4 categories named in the problem statement, so it is excluded here.)


-- ---------------------------------------------------------------------
-- Q3. Statistical summary for "Load Amount"
-- Load Amount = value of CREDIT transactions (money added to the wallet/
-- account). Bell curve / box plot are produced in Python (see
-- analysis/load_amount_bellcurve_boxplot.png); this query returns the
-- raw statistical summary via SQL.
-- ---------------------------------------------------------------------
WITH loads AS (
    SELECT Transaction_Amt AS amt
    FROM transactions
    WHERE Transaction_Type = 'CREDIT'
),
ordered AS (
    SELECT amt, PERCENT_RANK() OVER (ORDER BY amt) AS pct_rank
    FROM loads
)
SELECT
    COUNT(*)                                            AS n,
    ROUND(AVG(amt), 2)                                   AS mean_amt,
    MIN(amt)                                             AS min_amt,
    MAX(amt)                                             AS max_amt,
    (SELECT amt FROM ordered WHERE pct_rank >= 0.25 ORDER BY pct_rank LIMIT 1) AS p25,
    (SELECT amt FROM ordered WHERE pct_rank >= 0.50 ORDER BY pct_rank LIMIT 1) AS median_p50,
    (SELECT amt FROM ordered WHERE pct_rank >= 0.75 ORDER BY pct_rank LIMIT 1) AS p75
FROM loads;
-- Result: n=352, mean=4894.26, min=108, max=9950, p25=2329, median=4707.5, p75=7492
-- std_dev=2914.07, skewness=0.05 (~symmetric), kurtosis=-1.24 (platykurtic / flatter than normal)


-- ---------------------------------------------------------------------
-- Q4. Monthly cohort view of active users (users doing DEBIT txns)
-- Cohort = the calendar month in which a user's FIRST debit txn occurred.
-- Each cell = distinct users from that cohort who transacted (debit) in
-- the given active month.
-- ---------------------------------------------------------------------
WITH debit_txns AS (
    SELECT User_Id, Month
    FROM transactions
    WHERE Transaction_Type = 'DEBIT'
),
first_activity AS (
    SELECT User_Id, MIN(Month) AS cohort_month
    FROM debit_txns
    GROUP BY User_Id
)
SELECT
    f.cohort_month,
    d.Month AS active_month,
    COUNT(DISTINCT d.User_Id) AS active_users
FROM debit_txns d
JOIN first_activity f ON f.User_Id = d.User_Id
GROUP BY f.cohort_month, d.Month
ORDER BY f.cohort_month, d.Month;
-- Pivot this (cohort_month as rows, active_month as columns) to get the
-- classic cohort-retention grid — see analysis/monthly_cohort_heatmap.png
-- and the pivoted table in the analysis report.


-- ---------------------------------------------------------------------
-- Q5. Top 10-percentile users by net amount (DEBIT - CREDIT)
-- NTILE(10) splits users into 10 equal-sized buckets ordered by
-- net_amount descending; bucket 1 = top decile.
-- ---------------------------------------------------------------------
WITH net_per_user AS (
    SELECT
        User_Id,
        SUM(CASE WHEN Transaction_Type = 'DEBIT'  THEN Transaction_Amt ELSE 0 END)
      - SUM(CASE WHEN Transaction_Type = 'CREDIT' THEN Transaction_Amt ELSE 0 END) AS net_amount
    FROM transactions
    GROUP BY User_Id
),
deciled AS (
    SELECT
        User_Id,
        net_amount,
        NTILE(10) OVER (ORDER BY net_amount DESC) AS decile
    FROM net_per_user
)
SELECT User_Id, net_amount
FROM deciled
WHERE decile = 1
ORDER BY net_amount DESC;
-- Result on supplied dataset (only 10 distinct users, so the top decile
-- is exactly the single highest-net-amount user): User_Id 8, net_amount -35804
-- Note: every user's net (DEBIT - CREDIT) is negative in this dataset
-- because CREDIT (wallet loads) exceeds DEBIT (spends) for all 10 users —
-- User 8 is simply the "least negative" / healthiest-spend-ratio user.
