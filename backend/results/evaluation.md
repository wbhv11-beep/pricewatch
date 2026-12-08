# PriceWatch: evaluation results

Generated 2026-11-23 | horizon 12 months | data up to 2026-11-23

- Evaluated on the Indian vendors, one series per vendor; each vendor is held out in turn.
- Price-event data are assumed complete; a hike missing from the data counts as 'no hike'.
- Alert thresholds are tuned on the other vendors' predictions (approximate nested tuning).
- Very few events per vendor: all numbers have wide confidence intervals.

## Prior comparison (held-out Indian vendors)

| Prior | vendors | snapshots | base rate | precision | recall | F1 | PR-AUC | Brier skill |
|---|---|---|---|---|---|---|---|---|
| P1_india_only | 7 | 491 | 0.114 | 0.167 | 0.321 | 0.22 | 0.391 | -0.335 |
| P2_india_plus_kaggle | 7 | 491 | 0.114 | 0.337 | 0.5 | 0.403 | 0.416 | -0.21 |
| P3_kaggle_only | 7 | 491 | 0.114 | 0.289 | 0.5 | 0.366 | 0.381 | -0.211 |

Prior decision: P2 becomes the default only if its Brier skill score beats P1's by at least 0.05. Chosen: **P2_india_plus_kaggle**.

## Success criteria (Section 13, forecast part)

| ID | Target | Result | Met |
|---|---|---|---|
| SC1 | precision >= 0.40, recall >= 0.60, F1 >= 0.48 (H = 12 months) | P 0.337, R 0.5, F1 0.403 | NO |
| SC2 | F1 at least 0.05 above the better of B1 and B2; Brier skill score >= 0.10 | F1 0.403 vs best baseline 0.293; BSS -0.21 | NO |
| SC3 | median absolute date error <= 12 months; 80% interval covers 65% to 90% of hikes | error 7.3 months, coverage 0.8 (n=5) | yes |
| SC4 | false-alert share <= 60% and <= 0.5 false alerts per vendor-year | share 0.667, per vendor-year 0.147 | NO |
| SC5 | >= 70% of true alerts come >= 60 days ahead; median lead time >= 120 days | share 0.667, median 167 days | NO |
