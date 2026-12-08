# PriceWatch: machine-learning model trained on the Kaggle dataset

Generated 2026-11-23 | horizon 12 months | Kaggle data end 2024-01-15

- Training uses only the Kaggle file. Test A leaves one U.S. service out; test B predicts the Indian vendors, which the model never saw.
- C and the alert threshold are chosen by an inner leave-one-service-out loop on the training services only.
- The deployed feature set is the one with the lowest leave-one-service-out log-loss on Kaggle; its test-A scores are therefore slightly optimistic. Test B does not take part in the choice.
- Inputs outside the range seen in training are clipped to that range, so the model never extrapolates.
- A U.S. service of the same company as an Indian vendor is left out of that vendor's training set.
- Snapshots whose 12-month window reaches past the end of the Kaggle file are not used.
- A classifier gives no predicted date, so date error and interval coverage are not reported for it.
- Very few price increases: all numbers have wide confidence intervals.

## Choosing the deployed feature set (Kaggle only)

Leave-one-service-out log-loss on Kaggle (lower is better). Always guessing the base rate: 0.5265.

| Feature set | features | best C | LOSO log-loss |
|---|---|---|---|
| full | 8 | 0.003 | 0.4998 |
| scale_free | 4 | 0.01 | 0.4902 |
| ratio | 2 | 0.01 | 0.4871 |

Deployed: **ratio** (C = 0.01, alert threshold 0.2); 597 training snapshots, 123 followed by an increase (base rate 0.206).

| Feature | standardised coefficient |
|---|---|
| Waiting time / average gap | +0.297 |
| Has a measured gap | +0.221 |

Intercept -1.397 (typical snapshot: 19.8%).

## A. Within Kaggle: leave one service out

597 snapshots, base rate 0.206.

| Model | precision | recall | F1 (95% interval) | PR-AUC | Brier skill (95% interval) | alerts | false share |
|---|---|---|---|---|---|---|---|
| Logistic regression, all 8 features | 0.463 | 0.309 | 0.371 (0.095 to 0.531) | 0.394 | 0.012 (-0.098 to 0.089) | 11 | 0.545 |
| Logistic regression, 4 scale-free features | 0.408 | 0.252 | 0.312 (0.007 to 0.457) | 0.27 | 0.049 (-0.049 to 0.132) | 9 | 0.556 |
| Logistic regression, 2 ratio features | 0.483 | 0.341 | 0.4 (0.034 to 0.637) | 0.348 | 0.074 (-0.033 to 0.128) | 11 | 0.455 |
| Gradient boosting, all 8 features (comparison) | 0.213 | 0.309 | 0.252 (0.032 to 0.373) | 0.291 | -0.199 (-0.463 to 0.056) | 21 | 0.762 |
| Survival model (current default) | 0.257 | 0.837 | 0.393 (0.244 to 0.578) | 0.305 | -0.077 (-0.352 to 0.057) | 42 | 0.714 |

Simple rules on the same snapshots: B1 F1 0.287, B2 F1 0.331; always guessing the base rate gives Brier 0.169.

Calibration of the deployed type (ratio): are the percentages honest?

| predicted | snapshots | mean predicted | really followed by a hike |
|---|---|---|---|
| 0% to 10% | 0 | None | None |
| 10% to 20% | 511 | 0.178 | 0.16 |
| 20% to 30% | 18 | 0.251 | 0.611 |
| 30% to 50% | 68 | 0.404 | 0.441 |
| 50% to 100% | 0 | None | None |

## B. Kaggle to India: trained on Kaggle only, tested on the 7 Indian vendors

491 snapshots, base rate 0.114.

| Model | precision | recall | F1 (95% interval) | PR-AUC | Brier skill (95% interval) | alerts | false share |
|---|---|---|---|---|---|---|---|
| Logistic regression, all 8 features | 0.103 | 0.214 | 0.139 (0.0 to 0.191) | 0.17 | -0.408 (-0.993 to 0.031) | 12 | 0.917 |
| Logistic regression, 4 scale-free features | 0.103 | 0.214 | 0.139 (0.0 to 0.191) | 0.107 | -0.784 (-1.868 to 0.0) | 12 | 0.917 |
| Logistic regression, 2 ratio features | 0.123 | 0.393 | 0.187 (0.0 to 0.25) | 0.117 | -0.607 (-1.435 to 0.0) | 18 | 0.889 |
| Gradient boosting, all 8 features (comparison) | 0.113 | 0.339 | 0.17 (0.0 to 0.296) | 0.109 | -1.417 (-3.075 to -0.022) | 17 | 0.882 |
| Survival model (current default) | 0.337 | 0.5 | 0.403 (0.133 to 0.571) | 0.416 | -0.21 (-0.888 to 0.136) | 9 | 0.667 |

Simple rules on the same snapshots: B1 F1 0.293, B2 F1 0.266; always guessing the base rate gives Brier 0.104.

Calibration of the deployed type (ratio): are the percentages honest?

| predicted | snapshots | mean predicted | really followed by a hike |
|---|---|---|---|
| 0% to 10% | 0 | None | None |
| 10% to 20% | 374 | 0.173 | 0.118 |
| 20% to 30% | 8 | 0.289 | 0.0 |
| 30% to 50% | 30 | 0.379 | 0.0 |
| 50% to 100% | 79 | 0.749 | 0.152 |

