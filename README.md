# PriceWatch

**Predicting when Indian subscription prices will rise, and explaining why.**

B.Tech capstone project (CSET400C). Team: Harshit Dwivedi and Vaibhav Idupuluri.

## Summary

Streaming and music subscriptions in India (Amazon Prime, Netflix, Spotify, YouTube Premium, JioHotstar, ...) raise their
prices with little warning. PriceWatch reads a user's subscription emails (Gmail, read-only) together with two public
price datasets. For every subscription it estimates:

* the chance of a price rise within the next 3, 6 and 12 months (Low below 20%, Medium 20% to 40%, High 40% or more; an
  alert is raised at 40%),
* the most likely date and the new price,
* **why** the model says so, in steps that add up exactly to the number shown.

A user can also set a walk-away price (the most they are willing to pay), and the alerts are recalculated against it.

| Quick facts | |
|---|---|
| Main forecast | Survival model: log-normal model of the gaps between price rises, blended with a category prior |
| Machine-learning model | Logistic regression trained on the Kaggle dataset, shown as a second opinion (it raises no alerts) |
| Evaluation | Leave-one-vendor-out test on 7 Indian vendors, 12-month horizon, 491 monthly predictions |
| Stack | Python, FastAPI, PostgreSQL, React + Vite, pytest (42 tests) |
| Demo | Works without a Google account (sample emails); real Gmail sync is optional |

## How it works

### 1. Survival model (the default forecast)

For each vendor we look at the months between its past price rises and model those gaps with a log-normal curve. If
S(t) is the chance that a gap lasts longer than t months, and e is the months since the last rise, the risk of a rise
within the next H months is:

    R(H) = [ S(e) - S(e + H) ] / S(e)          H = 3, 6 or 12

Example: if 80% of gaps last longer than 50 months and 60% last longer than 62, a vendor that has already waited 50
months has a (80 - 60) / 80 = 25% chance of a rise in the next 12 months.

* **Blending.** One vendor has only a few past rises, so its own gaps are mixed with the typical gaps of its category
  (pseudo-count 2, spread never below 0.25). Indian gaps count with weight 1.0 and Kaggle (U.S.) gaps with weight 0.5.
  A vendor with no gap of its own uses the category alone and is marked low confidence.
* **Overdue rule.** If S(e) falls below 1%, the vendor is far beyond its usual pattern and the 12-month risk is set to 90%.
* **Date and price.** The 10th, 50th and 90th percentiles of the remaining gap give an early, a middle (predicted) and a
  late date. The predicted price is the last price times (1 + the median past increase), or +15% if there is none.

### 2. Kaggle-trained model (second opinion)

A logistic regression is trained only on the Kaggle file: monthly snapshots of 10 U.S. services (597 rows, 123 followed
by a rise within 12 months). It uses two features: how long the vendor has waited compared with its usual gap, and
whether a gap could be measured at all. The score is a starting value plus one push per feature, so the reasons are
exact (the pushes equal the linear SHAP values on the log-odds). Inputs outside the training range are clipped to it.
The feature set and the regularisation strength are chosen by leave-one-service-out log-loss on Kaggle only, never on
the Indian data. The trained model is saved as `backend/models/kaggle_logreg.json`, which the app reads with NumPy only.

### 3. Explanations

Clicking a subscription opens its explanation page: price trend, insights, a **"why this risk?"** chart, the risk curve,
what-if scenarios, the Kaggle second opinion, the same service in the U.S. and the evidence with a source link for
every price event. The "why this risk?" chart splits the 12-month risk into three steps that add up to the final number:

1. a typical vendor of the category right after a price change,
2. the effect of how long ago the last change was,
3. the effect of this vendor's own history.

Each step is the difference between two runs of the same formula, so nothing is invented. A test checks that the steps
add up for every subscription.

## Data

| Dataset | Content | Use |
|---|---|---|
| `backend/data/india_price_events.csv` | 34 price events for 7 Indian vendors (12 separate price rises), each with source URL and verification status | Main evaluation set and the Indian part of the category prior |
| `backend/data/kaggle_streaming_prices.csv` | "Streaming Service Price History" by webdevbadger: 10 U.S. services, 777 prices, 16 increases, data until January 2024 | Category prior (weight 0.5) and training data of the logistic regression |

The Kaggle dataset is credited to its author; its licence is on its source page:
https://baselight.app/u/kaggle/dataset/webdevbadger_streaming_service_prices

## Evaluation and results

**Method.** Every Indian vendor is held out in turn. For each month, the model sees only data from before that month,
builds its prior from the other vendors, and predicts "price rise within 12 months?". The answer is then compared with
what really happened. The alert threshold is tuned on the other vendors' predictions. Baselines: B1 warns when the wait
reaches the category's typical gap minus 12 months, B2 does the same with the vendor's own typical gap.

**Survival model (India + Kaggle prior) on the 7 Indian vendors**

| Measure | Result |
|---|---|
| Predictions / share followed by a rise | 491 / 11.4% |
| Precision / recall / F1 | 0.337 / 0.50 / 0.40 (95% interval for F1: 0.13 to 0.57) |
| F1 of the simple rules B1 / B2 | 0.29 / 0.27 |
| Brier skill score | -0.21 (95% interval -0.89 to 0.14) |
| Alerts | 9 alerts, 6 of them false (67%); median lead time 167 days |
| Date error | median 7.3 months on 5 rises; the real date fell inside the 80% window 4 times out of 5 |

Comparison of priors: India only F1 0.22, **India + Kaggle F1 0.40 (chosen)**, Kaggle only F1 0.37.

**Success criteria (forecast part)**

| ID | Target | Result | Met |
|---|---|---|---|
| SC1 | precision >= 0.40, recall >= 0.60, F1 >= 0.48 | 0.337, 0.50, 0.40 | No |
| SC2 | F1 at least 0.05 above the better baseline; Brier skill >= 0.10 | F1 0.40 vs 0.29; Brier skill -0.21 | No |
| SC3 | median date error <= 12 months; 80% window covers 65% to 90% | 7.3 months; 0.80 (n = 5) | Yes |
| SC4 | false-alert share <= 60% and <= 0.5 false alerts per vendor-year | 0.67; 0.15 | No |
| SC5 | >= 70% of true alerts >= 60 days ahead; median lead >= 120 days | 0.67; 167 days | No |

**Kaggle-trained logistic regression**

| Test | Logistic regression F1 | Survival model F1 |
|---|---|---|
| A. Inside Kaggle (leave one U.S. service out) | 0.40 | 0.39 |
| B. Kaggle to India (trained on Kaggle only, tested on the 7 Indian vendors) | 0.19 | 0.40 |

The model works inside Kaggle but does not transfer to India, because U.S. services raise prices more often and with
shorter gaps than several Indian vendors. It is also over-confident: when it predicted 50% to 100%, a rise followed 15%
of the time (79 cases). That is why it is shown only as a second opinion. A gradient-boosting model was also tried and did
worse (too few price rises for a flexible model).

Full tables: `backend/results/evaluation.md` and `backend/results/ml_evaluation.md` (JSON versions next to them).

### Limitations

* Only 7 Indian vendors and a handful of price rises, so every number has a wide confidence interval.
* The percentages are not well calibrated (negative Brier skill): the model beats the simple rules on F1 but is worse than
  always guessing the average rate when judged on probabilities.
* The price data are assumed complete; a rise missing from the data counts as "no rise". Several Indian price events
  have only one or two secondary sources (see the verification column of the CSV).
* The Kaggle file covers U.S. services only and ends in January 2024.
* Google sign-in runs in testing mode (listed test users; sign-ins expire after 7 days).

## Reproduce the results (no database needed)

The accuracy tests read the CSV files directly. In PowerShell, from the repository root (macOS or Linux: use
`source .venv/bin/activate`):

    cd backend
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements-dev.txt
    python -m evaluation.run_evaluation        # survival model, baselines, success criteria -> backend/results/evaluation.*
    python -m evaluation.show_numbers          # prints the counts behind every number above (read-only)

The evaluation runs up to today's date, so a later run adds a few predictions and shifts the numbers slightly. To
reproduce the saved results exactly, set the date first: `$env:TODAY_OVERRIDE="2026-11-23"` (PowerShell) before running.

To retrain and test the Kaggle model: `pip install scikit-learn`, then `python -m evaluation.run_ml_evaluation`
(or `--train-only` to retrain only). The running app does not need scikit-learn.

`python -m pytest` runs the 42 automated tests (parser, Gmail sync, forecast, explanation, API, Kaggle model,
evaluation). They need PostgreSQL as configured below and run in an isolated schema.

## Run the app

**Requirements:** Python 3.11+, Node.js LTS, PostgreSQL 16+ (create an empty database called `pricewatch`).

**Backend** (terminal 1):

    cd backend
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements-dev.txt
    copy .env.example .env

Open `backend\.env` and put your PostgreSQL password into the `DATABASE_URL` line (URL-encode special characters:
`@` becomes `%40`). Then:

    python -m pytest
    python -m uvicorn app.main:app --reload --port 8000

Check http://localhost:8000/api/health (and the API docs at http://localhost:8000/docs).

**Frontend** (terminal 2):

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173, click **Try with demo data**, then click a subscription row (for example Amazon Prime).

<details>
<summary>Optional: connect a real Gmail account</summary>

1. In https://console.cloud.google.com create a project, enable the **Gmail API**, and set up the OAuth consent screen
   (External; scopes `gmail.readonly`, `openid`, `email`; add your Gmail address under **Test users**).
2. Create an OAuth client ID (Web application) with the redirect URI exactly `http://localhost:8000/api/auth/callback`.
3. In `backend\.env` set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `SECRET_KEY` and `TOKEN_ENCRYPTION_KEY`
   (generate them with the commands written in `.env.example`) and restart the backend.
4. Click **Connect Gmail**, then **Sync Gmail now**.

Never commit `.env`: it is listed in `.gitignore`.
</details>

## Privacy and security

* Read-only Gmail scope (`gmail.readonly`).
* The Gmail search is limited to known vendor senders, and a message body is read only for emails that match the sender
  allow-list and subject keywords.
* The refresh token is encrypted at rest (Fernet). Secrets live in `.env`, never in the code.
* A privacy audit table records what was read.
* **Disconnect** revokes the Google token and permanently deletes every record of that user.

## Repository layout

    backend/app/forecast.py       survival model: risk score, predicted window and price, walk-away alerts
    backend/app/history.py        price history of a plan and the weighted category prior
    backend/app/explain.py        the step-by-step explanation of one subscription
    backend/app/ml_model.py       the Kaggle-trained logistic regression (features, exact explanation, loader)
    backend/app/email_parser.py   sender and subject check, price extraction
    backend/app/gmail_client.py   Google sign-in and Gmail pipeline
    backend/app/datasets.py       loaders for the Indian CSV and the Kaggle file
    backend/app/main.py, db.py    web API and PostgreSQL tables
    backend/evaluation/           accuracy tests and Kaggle-model training; results go to backend/results/
    backend/models/               kaggle_logreg.json, the trained model the app loads
    backend/data/                 the two datasets
    backend/tests/                the 42 automated tests
    backend/sample_emails/        12 sample emails for the demo and parser tests
    frontend/src/                 React dashboard, explanation page and SVG charts

## Team

| Member | Work |
|---|---|
| Harshit Dwivedi | Frontend, price data collection and loaders, accuracy evaluation |
| Vaibhav Idupuluri | Backend, Gmail and security, email parser, forecasting model, Kaggle-trained model |

An AI coding assistant (Claude) was used during development; each member can explain the modules listed under their name.
