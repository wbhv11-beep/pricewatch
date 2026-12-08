"""config.py - all settings come from environment variables (.env file)."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# PostgreSQL connection, e.g. postgresql://postgres:PASSWORD@localhost:5432/pricewatch
DATABASE_URL = os.getenv("DATABASE_URL") or ""
# Optional: use a separate schema (the tests do this so they never touch your real data).
DB_SCHEMA = os.getenv("DB_SCHEMA") or ""
SECRET_KEY = os.getenv("SECRET_KEY") or "dev-secret-change-me"
TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY") or ""
FRONTEND_URL = os.getenv("FRONTEND_URL") or "http://localhost:5173"
DEMO_MODE = (os.getenv("DEMO_MODE") or "true").lower() == "true"
# Open the demo dashboard automatically on the first visit, so the dashboard is never an empty page.
AUTO_DEMO = (os.getenv("AUTO_DEMO") or "true").lower() == "true"

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID") or ""
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET") or ""
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI") or "http://localhost:8000/api/auth/callback"
GOOGLE_CONFIGURED = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)

TODAY_OVERRIDE = os.getenv("TODAY_OVERRIDE") or ""
MARKET_CSV = BASE_DIR / "data" / "india_price_events.csv"
# The public Kaggle dataset "Streaming Service Price History" (download it and save it here).
KAGGLE_CSV = Path(os.getenv("KAGGLE_CSV") or BASE_DIR / "data" / "kaggle_streaming_prices.csv")
# Which price events build the "typical gap" prior: india | combined | kaggle
PRIOR_MODE = (os.getenv("PRIOR_MODE") or "combined").lower()
KAGGLE_WEIGHT = float(os.getenv("KAGGLE_WEIGHT") or 0.5)   # how much one U.S. gap counts relative to an Indian gap
RESULTS_DIR = BASE_DIR / "results"
SAMPLE_EMAIL_DIR = BASE_DIR / "sample_emails"

# Google OAuth over plain http://localhost is allowed in development only.
if FRONTEND_URL.startswith("http://localhost"):
    os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
