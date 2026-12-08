"""db.py - the PostgreSQL database layer: tables and helper functions.

Tables
  users            one row per signed-in person (+ encrypted Google token)
  vendors          known vendors (Netflix, Spotify ...) and their category
  plans            a user's subscription (vendor + plan + billing period)
  price_events     the price history we learned from the user's emails
  processed_emails remembers which emails were handled (hash only, NEVER the text)
  market_events    public Indian price-event dataset (data/india_price_events.csv)
  forecasts        latest forecast per plan
  alerts           confirmed / forecast alerts

Relationships:  users 1-n plans 1-n price_events ;  vendors 1-n plans ;  plans 1-1 forecasts ;  plans 1-n alerts.
Deleting a user deletes everything of that user (ON DELETE CASCADE).
"""
from datetime import date

import psycopg

from . import config, datasets

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id                SERIAL PRIMARY KEY,
    email             TEXT UNIQUE NOT NULL,
    refresh_token_enc TEXT,
    is_demo           BOOLEAN NOT NULL DEFAULT FALSE,
    created_at        TIMESTAMP NOT NULL DEFAULT now(),
    last_sync         TIMESTAMP
);
CREATE TABLE IF NOT EXISTS vendors (
    id            SERIAL PRIMARY KEY,
    name          TEXT UNIQUE NOT NULL,
    category      TEXT NOT NULL,
    sender_domain TEXT
);
CREATE TABLE IF NOT EXISTS plans (
    id             SERIAL PRIMARY KEY,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    vendor_id      INTEGER NOT NULL REFERENCES vendors(id),
    plan_name      TEXT NOT NULL,
    billing_period TEXT NOT NULL,
    walk_away_price DOUBLE PRECISION,
    UNIQUE (user_id, vendor_id, plan_name, billing_period)
);
CREATE TABLE IF NOT EXISTS price_events (
    id          SERIAL PRIMARY KEY,
    plan_id     INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    event_date  DATE NOT NULL,
    old_price   DOUBLE PRECISION,
    new_price   DOUBLE PRECISION NOT NULL,
    currency    TEXT NOT NULL DEFAULT 'INR',
    event_type  TEXT NOT NULL CHECK (event_type IN ('launch','increase','restructure_increase','cut')),
    source      TEXT NOT NULL,
    notice_date DATE,
    confidence  DOUBLE PRECISION,
    msg_hash    TEXT
);
CREATE INDEX IF NOT EXISTS idx_price_events_plan ON price_events (plan_id, event_date);
CREATE TABLE IF NOT EXISTS processed_emails (
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    msg_hash     TEXT NOT NULL,
    vendor_name  TEXT,
    email_type   TEXT,
    processed_at TIMESTAMP,
    PRIMARY KEY (user_id, msg_hash)
);
CREATE TABLE IF NOT EXISTS market_events (
    id                  SERIAL PRIMARY KEY,
    vendor              TEXT NOT NULL,
    plan                TEXT NOT NULL,
    billing_period      TEXT NOT NULL,
    event_date          DATE NOT NULL,
    date_precision      TEXT,
    old_price           DOUBLE PRECISION,
    new_price           DOUBLE PRECISION NOT NULL,
    event_type          TEXT NOT NULL,
    event_group         TEXT,
    source_urls         TEXT,
    verification_status TEXT,
    notes               TEXT,
    market              TEXT NOT NULL DEFAULT 'IN',
    currency            TEXT NOT NULL DEFAULT 'INR',
    source              TEXT NOT NULL DEFAULT 'india_csv'
);
CREATE TABLE IF NOT EXISTS dataset_meta (
    name      TEXT PRIMARY KEY,
    sha256    TEXT,
    rows      INTEGER,
    loaded_at TIMESTAMP,
    error     TEXT
);
CREATE INDEX IF NOT EXISTS idx_market_vendor ON market_events (lower(vendor), billing_period);
CREATE TABLE IF NOT EXISTS forecasts (
    plan_id         INTEGER PRIMARY KEY REFERENCES plans(id) ON DELETE CASCADE,
    computed_on     DATE,
    elapsed_months  DOUBLE PRECISION,
    n_intervals     INTEGER,
    prior_source    TEXT,
    history_note    TEXT,
    mu              DOUBLE PRECISION,
    sigma           DOUBLE PRECISION,
    r3              DOUBLE PRECISION,
    r6              DOUBLE PRECISION,
    r12             DOUBLE PRECISION,
    band            TEXT,
    overdue         BOOLEAN,
    pred_date       DATE,
    lo_date         DATE,
    hi_date         DATE,
    last_price      DOUBLE PRECISION,
    pred_price      DOUBLE PRECISION,
    low_confidence  BOOLEAN
);
CREATE TABLE IF NOT EXISTS alerts (
    id         SERIAL PRIMARY KEY,
    plan_id    INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    alert_type TEXT,
    created_on DATE,
    message    TEXT
);
"""


# Lets databases created by an older version of the project catch up (safe to run every time).
MIGRATIONS = """
ALTER TABLE market_events ADD COLUMN IF NOT EXISTS market   TEXT NOT NULL DEFAULT 'IN';
ALTER TABLE market_events ADD COLUMN IF NOT EXISTS currency TEXT NOT NULL DEFAULT 'INR';
ALTER TABLE market_events ADD COLUMN IF NOT EXISTS source   TEXT NOT NULL DEFAULT 'india_csv';
ALTER TABLE plans ADD COLUMN IF NOT EXISTS walk_away_price DOUBLE PRECISION;
"""


class Row(dict):
    """A database row: read it by name (row["id"]) or by position (row[0])."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)

    def __iter__(self):
        """Iterating a row gives its VALUES (like a tuple), so `a, b = row` works as expected."""
        return iter(list(self.values()))


def _row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: Row(zip(names, values))


def connect():
    """Open a connection to PostgreSQL (one per request)."""
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set. Copy backend/.env.example to backend/.env and fill it in "
                           "(see the README, section 'PostgreSQL').")
    options = f"-c search_path={config.DB_SCHEMA}" if config.DB_SCHEMA else None
    return psycopg.connect(config.DATABASE_URL, row_factory=_row_factory, options=options)


def init_db():
    """Create the tables (if missing) and load the public dataset."""
    try:
        conn = connect()
    except psycopg.OperationalError as e:
        raise RuntimeError("Cannot connect to PostgreSQL. Is it running, and are the user, password and database "
                           f"name in DATABASE_URL (backend/.env) correct?\nDetails: {e}") from e
    with conn:
        conn.execute(SCHEMA)
        conn.execute(MIGRATIONS)
        conn.commit()
        datasets.sync_datasets(conn)       # India CSV and Kaggle CSV -> market_events
    conn.close()


def get_db():
    """FastAPI dependency: one connection per request."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def get_or_create_vendor(conn, name, category, domain=None):
    row = conn.execute("SELECT id FROM vendors WHERE name=%s", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO vendors(name, category, sender_domain) VALUES (%s,%s,%s) RETURNING id",
                        (name, category, domain)).fetchone()["id"]


def get_or_create_plan(conn, user_id, vendor_id, plan_name, billing):
    row = conn.execute("SELECT id FROM plans WHERE user_id=%s AND vendor_id=%s AND plan_name=%s AND billing_period=%s",
                       (user_id, vendor_id, plan_name, billing)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO plans(user_id, vendor_id, plan_name, billing_period) VALUES (%s,%s,%s,%s) RETURNING id",
                        (user_id, vendor_id, plan_name, billing)).fetchone()["id"]


def add_event(conn, plan_id, event_date, old_price, new_price, event_type, source,
              notice_date=None, confidence=None, msg_hash=None):
    conn.execute(
        "INSERT INTO price_events(plan_id, event_date, old_price, new_price, event_type, source,"
        " notice_date, confidence, msg_hash) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (plan_id, event_date, old_price, new_price, event_type, source, notice_date, confidence, msg_hash))


def audit_no_email_text(conn, sentinel="SENTINEL-DO-NOT-STORE"):
    """Privacy audit: every sample email has a secret marker line in its BODY. If the marker is found in
    ANY table, an email body was stored. Returns (passed, hits)."""
    hits = 0
    tables = [r["table_name"] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'").fetchall()]
    for t in tables:
        for row in conn.execute(f'SELECT * FROM "{t}"'):
            for value in row.values():
                if isinstance(value, str) and sentinel in value:
                    hits += 1
    return hits == 0, hits


def today():
    return date.fromisoformat(config.TODAY_OVERRIDE) if config.TODAY_OVERRIDE else date.today()
