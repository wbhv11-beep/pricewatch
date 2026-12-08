# PriceWatch (capstone project): final version

Predicts when Indian subscription prices (Prime, Spotify, YouTube Premium, JioHotstar ...) are likely to rise, from the
user's subscription emails and two public price datasets, and **explains why** (explainable AI).

## What is in this version
* **Click any subscription** to open its detail page: price-trend chart with the predicted next increase, insights
  (total change, yearly growth, gaps, average increase, extra cost per year, comparison with peers), a
  **"why this risk?" breakdown** that adds up exactly to the final number, a risk curve, what-if scenarios, the same
  service in the U.S. (Kaggle data) and the evidence (every event with its source).
* **Kaggle dataset** "Streaming Service Price History" is loaded automatically (section 8) and feeds the U.S.
  comparison charts and the category prior.
* **Walk-away price** per subscription with recommendations.
* **Evaluation script** (leave-one-vendor-out, baselines, metrics) and a "Model accuracy" card on the dashboard.
* Gmail sync, PostgreSQL, privacy audit and delete-my-data (as before).
* **Bug fix:** the previous zip silently ignored the public dataset when forecasting (a database row was unpacked the wrong
  way). Fixed, and a test now guards it.

## 1. Tech stack
| Part | Technology |
|---|---|
| Backend / API | Python 3.11+ and FastAPI |
| Forecasting + explanation | NumPy and SciPy (log-normal model of the gaps between price increases) |
| Database | PostgreSQL 16+ (`psycopg`) |
| Sign-in and email | Google OAuth 2.0 + Gmail API (gmail.readonly) |
| Frontend | React 18 + Vite, hand-made SVG charts (no chart library) |
| Tests | pytest (26 tests) |

## 2. What to download (all free)
1. **VS Code** - https://code.visualstudio.com
2. **Python 3.11 or newer** - https://www.python.org/downloads/ (Windows: tick **"Add python.exe to PATH"**)
3. **Node.js LTS** - https://nodejs.org
4. **PostgreSQL 16 or newer** - https://www.postgresql.org/download/ (keep Server, pgAdmin 4, Command Line Tools; set a
   password for `postgres`; port 5432; untick Stack Builder at the end)
5. **The Kaggle dataset** (section 8) - needs a free Kaggle account
6. Git (optional)

## 3. Open the project
Unzip, then VS Code -> File -> Open Folder -> the folder that directly contains `backend` and `frontend`.
You will use two terminals (Terminal -> New Terminal, then the `+` button).

## 4. Create the database (once)
pgAdmin 4 -> Servers -> PostgreSQL -> right-click **Databases -> Create -> Database...** -> name `pricewatch` -> Save.

## 5. Start the backend (terminal 1)

    cd backend
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements-dev.txt
    copy .env.example .env

(PowerShell blocking the activate line? Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, press Y, retry.
Mac/Linux: `source .venv/bin/activate` and `cp .env.example .env`.)

Open `backend\.env` and put your PostgreSQL password into the `DATABASE_URL` line (URL-encode special characters,
`@` becomes `%40`). Save. Then:

    python -m pytest
    python -m uvicorn app.main:app --reload --port 8000

`python -m pytest` should end with **26 passed**. Check http://localhost:8000/api/health and http://localhost:8000/docs.

## 6. Start the frontend (terminal 2)

    cd frontend
    npm install
    npm run dev

Open http://localhost:5173, click **Try with demo data**, then **click a subscription row** (for example Amazon Prime).

## 7. If you already ran the previous version
Unzip this one into a new folder, copy your old `backend\.env` into the new `backend` folder, and run the steps in
sections 5 and 6 again. The database tables update themselves when the backend starts; no data is lost.

## 8. Add the Kaggle dataset
1. Log in at https://www.kaggle.com (free), search for **"Streaming Service Price History"** (author *webdevbadger*) and
   click **Download**. Unzip it.
2. Copy the CSV into `backend\data\` and rename it **`kaggle_streaming_prices.csv`**.
3. Restart the backend. The dashboard card **Data sources** now shows the Kaggle dataset as loaded, and the U.S.
   comparison chart appears for Amazon Prime, Netflix India and JioHotstar (vs Disney+).
4. Re-run the accuracy test: `cd backend`, then `python -m evaluation.run_evaluation`, and reload the dashboard.
   Then train and test the model on the Kaggle data: `pip install scikit-learn` and `python -m evaluation.run_ml_evaluation` (section 10b).

The file has three columns (service, date, price); the loader finds them automatically and turns price changes into
increase/cut events. If the layout is different, the Data sources card shows the exact problem and the columns it found.
The loader was tested with a stand-in file in this layout, not the real download.
`PRIOR_MODE` in `.env` chooses how the "typical gap" is built: `india`, `combined` (default) or `kaggle`.

## 9. How the explanation works (for your viva)
The forecast is a small transparent model, so it can be explained exactly:
* **Trend:** every known price change, the gaps between increases and the size of each increase.
* **Why this risk?** The 12-month risk is split into 3 steps that add up to the final number: (1) a typical vendor of this
  category right after a change, (2) the effect of how long ago the last change was, (3) the effect of this vendor's own
  history. Test `test_explanation_adds_up_for_every_subscription` checks that the steps sum to the risk.
* **What-if:** the same model with time moved on, gaps 20% shorter or longer, vendor-only or category-only.
* **Evidence and confidence:** every row has its source and verification status; confidence is High/Medium/Low from the
  number of known gaps.

## 10. Accuracy: be honest in the viva
`python -m evaluation.run_evaluation` leaves one vendor out at a time and checks, month by month, whether a rise within
12 months was predicted (results in `backend/results/evaluation.md`, shown on the Model accuracy card). With the real
Kaggle file the default model (India + Kaggle prior) beats both simple rules on F1 (0.40 against 0.29), but its
percentages are still worse than always guessing the average rate (negative Brier skill) and 4 of the 5 success criteria
are not met. The reason is a data limit: 7 Indian vendors and only a handful of price increases. Say this plainly.

## 10b. The model trained on the Kaggle dataset (faculty requirement)
A logistic regression is trained **only on the Kaggle file** (monthly snapshots of the 10 U.S. services; label = "price
rise in the next 12 months"). It is shown in the explanation view as card 6, "A second opinion", with its exact reasons
(the score is a plain sum of one push per feature). It does **not** drive alerts: on the Indian vendors it scored lower
than the survival model (see `backend/results/ml_evaluation.md`), and the card says so.
* Install the training library once: `pip install scikit-learn` (the running app does not need it).
* Train and test: `cd backend`, `python -m evaluation.run_ml_evaluation` (about one minute). It writes
  `backend/models/kaggle_logreg.json` (the model the app loads), `backend/results/ml_evaluation.json` and `.md`.
  `python -m evaluation.run_ml_evaluation --train-only` only retrains the model.
* Two tests: **A** leave one U.S. service out; **B** train on Kaggle only and predict the 7 Indian vendors.
  The feature set is chosen by the lowest leave-one-service-out log-loss on Kaggle, never on India.
* Be ready to explain: why it did not transfer (U.S. gaps are shorter than several Indian ones), why 16 price increases
  are too few for a flexible model (gradient boosting did worse), and that input clipping was added after a first test.

## 11. Connect real Gmail (after the demo works)
1. https://console.cloud.google.com -> new project **PriceWatch**.
2. APIs & Services -> Library -> **Gmail API** -> Enable.
3. OAuth consent screen (or "Google Auth Platform"): External; app name and your email; scopes `gmail.readonly`,
   `openid`, `email`; add your team's Gmail addresses under **Test users**.
4. Credentials -> Create credentials -> OAuth client ID -> Web application -> redirect URI exactly
   `http://localhost:8000/api/auth/callback`. Copy the Client ID and secret.
5. In `backend\.env` set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `SECRET_KEY`
   (`python -c "import secrets; print(secrets.token_hex(32))"`) and `TOKEN_ENCRYPTION_KEY`
   (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). Restart the backend.
6. **Connect Gmail** now works ("app not verified": Advanced -> Go to PriceWatch). Then **Sync Gmail now**.
Testing-mode sign-ins expire after 7 days. The live Gmail sync has not been tested against real Google (only a fake Gmail).

## 12. Where things are
    backend/app/main.py          web API
    backend/app/explain.py       the explainable-AI view of one subscription
    backend/app/forecast.py      risk score, predicted window and price, walk-away alerts
    backend/app/ml_model.py      the Kaggle-trained logistic regression (features, exact explanation, loader)
    backend/models/              kaggle_logreg.json: the trained model the app loads
    backend/app/history.py       price history of a plan + weighted category prior
    backend/app/datasets.py      Indian CSV + Kaggle loader (kept in sync with the files)
    backend/app/email_parser.py  header check and price extraction
    backend/app/gmail_client.py  Google sign-in and Gmail pipeline
    backend/app/db.py            PostgreSQL tables and privacy audit
    backend/evaluation/          offline accuracy test and Kaggle-model training/test; results in backend/results/
    backend/data/                india_price_events.csv (+ put the Kaggle file here)
    backend/queries.sql          example SQL for pgAdmin
    frontend/src/                React dashboard, detail page and SVG charts

## 13. Troubleshooting
* *"Could not open requirements file"*: wrong folder; `cd backend` first.
* *"password authentication failed"*: wrong password in `DATABASE_URL`. *"connection refused"*: PostgreSQL is not running.
* *"database pricewatch does not exist"*: create it (section 4).
* *Frontend cannot reach the backend*: the backend (terminal 1) is not running on port 8000.
* *Data sources card says "Could not read the file"*: the Kaggle CSV has a different layout; the message lists its columns.
* *redirect_uri_mismatch*: the URI in Google must be exactly `http://localhost:8000/api/auth/callback`.
* *access_denied*: your Gmail is not on the Test users list.
