"""demo.py - demo mode: loads the sample emails for a fake user (no Google account needed)."""
from datetime import datetime
from . import config, db, email_parser, forecast, ingest

DEMO_EMAIL = "demo@pricewatch.local"


def start_demo(conn):
    """(Re)create the demo user, ingest all sample emails oldest-first, run the forecast."""
    row = conn.execute("SELECT id FROM users WHERE email=%s", (DEMO_EMAIL,)).fetchone()
    if row:
        conn.execute("DELETE FROM users WHERE id=%s", (row["id"],))     # cascades to all its data
    uid = conn.execute("INSERT INTO users(email, is_demo, created_at) VALUES (%s, TRUE, %s) RETURNING id",
                       (DEMO_EMAIL, datetime.now())).fetchone()["id"]
    conn.commit()
    files = sorted(config.SAMPLE_EMAIL_DIR.glob("*.txt"))
    parsed = [(f, email_parser.parse_email(f.read_text(encoding="utf-8"))) for f in files]
    parsed.sort(key=lambda fp: fp[1]["email_date"])               # oldest first so history builds up correctly
    stats = {"listed": len(files), "header_checked": len(files), "bodies_fetched": 0, "stored": 0, "duplicates": 0, "skipped": 0}
    log = []
    for f, p in parsed:
        entry = ingest.ingest_parsed(conn, uid, p)
        entry["file"] = f.name
        log.append(entry)
        stats["bodies_fetched"] += int(p["body_read"])
        if entry["status"] == "stored":
            stats["stored"] += 1
        elif entry["status"] == "duplicate":
            stats["duplicates"] += 1
        else:
            stats["skipped"] += 1
    forecast.run_all(conn, uid, db.today())
    return uid, stats, log
