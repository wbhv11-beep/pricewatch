"""ingest.py - stores ONLY the extracted fields of an email (never its text)."""
from datetime import datetime
from . import db, history
from .email_parser import parse_email


def ingest_parsed(conn, user_id, p):
    """Store the result of parse_email(). Returns a small log dictionary."""
    log = {"vendor": p["vendor"], "subject": p["subject"], "status": p["status"],
           "email_type": p["email_type"], "detail": ""}
    if p["status"] != "ok":
        log["detail"] = ("read in memory, not a subscription email for a tracked service" if p.get("body_read")
                         else "body never read")
        return log
    if conn.execute("SELECT 1 FROM processed_emails WHERE user_id=%s AND msg_hash=%s", (user_id, p["msg_hash"])).fetchone():
        log.update(status="duplicate", detail="already processed")
        return log

    vendor_id = db.get_or_create_vendor(conn, p["vendor"], p["category"], p["domain"])
    iso_email = p["email_date"].isoformat()
    if p["email_type"] == "price_change_notice" and p["new_price"] and p["effective_date"]:
        plan_id = db.get_or_create_plan(conn, user_id, vendor_id, p["plan_name"], p["billing"])
        old = p["old_price"] or history.last_known_price(conn, plan_id, p["email_date"])
        etype = "cut" if (old and p["new_price"] < old) else "increase"
        db.add_event(conn, plan_id, p["effective_date"].isoformat(), old, p["new_price"], etype,
                     "notice_email", iso_email, 0.95 if p["old_price"] else 0.7, p["msg_hash"])
        log["detail"] = f"{etype}: Rs {old} -> Rs {p['new_price']} effective {p['effective_date']}"
    elif p["email_type"] == "receipt" and p["new_price"]:
        plan_id = db.get_or_create_plan(conn, user_id, vendor_id, p["plan_name"], p["billing"])
        last = history.last_known_price(conn, plan_id, p["email_date"])
        if last is None:
            db.add_event(conn, plan_id, iso_email, None, p["new_price"], "launch", "receipt_email", iso_email, 0.6, p["msg_hash"])
            log["detail"] = f"first price seen: Rs {p['new_price']}"
        elif p["new_price"] != last:
            etype = "increase" if p["new_price"] > last else "cut"
            db.add_event(conn, plan_id, iso_email, last, p["new_price"], etype, "receipt_email", iso_email, 0.6, p["msg_hash"])
            log["detail"] = f"price changed: Rs {last} -> Rs {p['new_price']}"
        else:
            log["detail"] = f"price unchanged (Rs {last})"
    else:
        log["detail"] = "nothing to store"

    conn.execute("INSERT INTO processed_emails VALUES (%s,%s,%s,%s,%s)",
                 (user_id, p["msg_hash"], p["vendor"], p["email_type"], datetime.now()))
    conn.commit()
    log["status"] = "stored"
    return log


def ingest_raw(conn, user_id, raw):
    p = parse_email(raw)
    return ingest_parsed(conn, user_id, p), p
