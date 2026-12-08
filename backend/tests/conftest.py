"""Test setup: every test run creates its OWN temporary schema inside your PostgreSQL database and
deletes it afterwards, so the tests never touch your real PriceWatch data."""
import os
import sys
import uuid
from pathlib import Path

import pytest
from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
load_dotenv(BACKEND / ".env")

URL = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
if not URL:
    pytest.exit("DATABASE_URL is not set. Copy backend/.env.example to backend/.env and put your PostgreSQL "
                "password in it (see the README).", returncode=2)

import psycopg  # noqa: E402

SCHEMA = "pwtest_" + uuid.uuid4().hex[:8]
try:
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {SCHEMA}")
except Exception as e:  # noqa: BLE001
    pytest.exit(f"Cannot connect to PostgreSQL with DATABASE_URL. Is PostgreSQL running and is the password right?\n{e}",
                returncode=2)

os.environ["DATABASE_URL"] = URL
os.environ["DB_SCHEMA"] = SCHEMA
os.environ["DEMO_MODE"] = "true"
os.environ["TODAY_OVERRIDE"] = "2026-10-25"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""


@pytest.fixture(scope="session", autouse=True)
def _drop_schema_at_end():
    yield
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
