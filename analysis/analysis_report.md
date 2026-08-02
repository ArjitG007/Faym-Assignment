# Transaction Data Analysis — Report

**Dataset:** 501 transactions, 10 users, Jan–Jul 2020, 5 channels (IMPS, IFT, UPI, NEFT, RTGS).
No missing values, no duplicate `Txn_id`, `Month` and `Transaction_Time` are consistent — data
quality is clean; no records were dropped.

## Q1 — 7th highest IMPS debit
**₹9,525**. Ranked with `DENSE_RANK` so tied amounts don't skip a rank.

## Q2 — Transaction count by category
| Category | Txn Count |
|---|---|
| IMPS | 272 |
| UPI  | 86 |
| NEFT | 33 |
| RTGS | 21 |

IMPS dominates volume (54% of all transactions), consistent with it being the default rail for
instant person-to-person transfers in this period. *(IFT — internal fund transfer — also appears
in the raw data with 89 txns; it was excluded here since the problem statement names only these
four categories.)*

## Q3 — Load Amount statistical summary
| Stat | Value |
|---|---|
| Count | 352 |
| Mean | ₹4,894.26 |
| Std Dev | ₹2,914.07 |
| Min | ₹108 |
| P25 | ₹2,329 |
| Median (P50) | ₹4,707.50 |
| P75 | ₹7,492 |
| Max | ₹9,950 |
| Skewness | 0.05 (≈ symmetric) |
| Kurtosis | -1.24 (platykurtic — flatter than a true normal curve) |

**Insight:** Load amounts are close to uniformly spread between ₹100–₹10,000 rather than
clustering tightly around the mean (negative excess kurtosis, near-zero skew) — see
`load_amount_bellcurve_boxplot.png`. There are no extreme outliers in the box plot, so no
capping/winsorization is needed before using this field in downstream models.

## Q4 — Monthly cohort of active (debit) users
Pivoted cohort grid (rows = first debit month, columns = active month, values = distinct active users):

| Cohort ↓ / Active → | 01 | 02 | 03 | 04 | 05 | 06 | 07 |
|---|---|---|---|---|---|---|---|
| **2020-01** | 8 | 5 | 8 | 7 | 7 | 7 | 8 |
| **2020-02** | – | 1 | – | 1 | 1 | – | 1 |
| **2020-03** | – | – | 1 | 1 | 1 | 1 | 1 |

**Insight:** 8 of the 10 users were already active in January (the cohort start month), and that
cohort shows strong, stable retention throughout the period (5–8 of 8 active every month, no
sharp drop-off). Only 2 users onboard later (Feb, Mar) and each retains at 100% once acquired.
With only 10 users total, this reads as a small, engaged, mature user base rather than a
funnel with churn.

## Q5 — Top decile users by net amount (DEBIT − CREDIT)
| User | Total Debit | Total Credit | Net Amount |
|---|---|---|---|
| **8** | 129,734 | 165,538 | **-35,804** |
| 1 | 73,830 | 111,143 | -37,313 |
| 3 | 106,386 | 146,026 | -39,640 |

**Insight:** Every user's net amount is negative (all 10 users load more than they spend), so
"top" by this metric means *least negative* — i.e., the user with the healthiest spend-to-load
ratio. User 8 spends ~78% of what they load, versus User 5 (bottom of the list) who spends only
~28% of what they load. This is a useful engagement/utilization signal distinct from raw
transaction volume.
