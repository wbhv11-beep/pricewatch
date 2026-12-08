"""main.py - the PriceWatch web API (FastAPI).   Run:  uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager

import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

import json
from typing import Optional

from pydantic import BaseModel

from . import config, datasets, db, demo, explain, forecast, gmail_client, history, security


@asynccontextmanager
async def lifespan(app):
    db.init_db()          # create tables + load the public price-event dataset
    yield


app = FastAPI(title="PriceWatch API", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, same_site="lax", https_only=False,
                   max_age=60 * 60 * 8)
app.add_middleware(CORSMiddleware, allow_origins=[config.FRONTEND_URL], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


def current_user(request: Request, conn=Depends(db.get_db)):
    uid = request.session.get("user_id")
    row = conn.execute("SELECT * FROM users WHERE id=%s", (uid,)).fetchone() if uid else None
    if not row:
        raise HTTPException(status_code=401, detail="Not signed in")
    return row


@app.get("/api/health")
def health(conn=Depends(db.get_db)):
    try:
        conn.execute("SELECT 1").fetchone()
        database = "ok"
    except Exception as exc:  # report, never crash: this endpoint is how you diagnose a blank page
        database = f"error: {exc}"
    return {"status": "ok", "database": database, "demo_mode": config.DEMO_MODE,
            "google_configured": config.GOOGLE_CONFIGURED}


@app.get("/api/me")
def me(request: Request, conn=Depends(db.get_db)):
    uid = request.session.get("user_id")
    row = conn.execute("SELECT email, is_demo, last_sync FROM users WHERE id=%s", (uid,)).fetchone() if uid else None
    return {"logged_in": bool(row), "email": row["email"] if row else None, "is_demo": bool(row and row["is_demo"]),
            "last_sync": row["last_sync"] if row else None,
            "demo_mode_available": config.DEMO_MODE, "auto_demo": config.DEMO_MODE and config.AUTO_DEMO, "google_configured": config.GOOGLE_CONFIGURED}


# ---------------- demo mode (no Google account needed) ----------------
@app.post("/api/demo/start")
def demo_start(request: Request, conn=Depends(db.get_db)):
    if not config.DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo mode is switched off (DEMO_MODE=false)")
    uid, stats, log = demo.start_demo(conn)
    request.session["user_id"] = uid
    return {"stats": stats, "log": log}


# ---------------- Google sign-in ----------------
@app.get("/api/auth/login")
def login(request: Request):
    if not config.GOOGLE_CONFIGURED:
        raise HTTPException(status_code=503, detail="Google sign-in is not configured. Fill GOOGLE_CLIENT_ID and "
                                                    "GOOGLE_CLIENT_SECRET in backend/.env (see README), or use the demo.")
    flow = gmail_client.build_flow()
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true")
    request.session["oauth_state"] = state
    request.session["code_verifier"] = flow.code_verifier
    return RedirectResponse(url)


@app.get("/api/auth/callback")
def callback(request: Request, conn=Depends(db.get_db)):
    state = request.session.get("oauth_state")
    if not state or request.query_params.get("state") != state:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")
    flow = gmail_client.build_flow(state=state)
    flow.code_verifier = request.session.get("code_verifier")
    flow.fetch_token(authorization_response=str(request.url))
    creds = flow.credentials
    if not creds.refresh_token:
        raise HTTPException(status_code=400, detail="Google did not return a refresh token; revoke the app in your "
                                                    "Google account permissions and sign in again.")
    email = gmail_client.user_email_from_credentials(creds)
    uid = gmail_client.store_user(conn, email, creds.refresh_token)
    request.session.pop("oauth_state", None)
    request.session.pop("code_verifier", None)
    request.session["user_id"] = uid
    return RedirectResponse(config.FRONTEND_URL)


def explain_sync_error(exc):
    """Plain-language reason for a failed Gmail sync (the full traceback goes to the backend terminal)."""
    text = str(exc)
    low = text.lower()
    if "accessnotconfigured" in low or "has not been used" in low or "api is disabled" in low or "is disabled" in low:
        return ("The Gmail API is not switched on for your Google Cloud project. In Google Cloud Console open "
                "APIs & Services > Library > Gmail API and click Enable, wait a minute, then try again.")
    if "insufficient" in low or "forbidden" in low or "403" in low:
        return ("Google did not give PriceWatch permission to read Gmail. Click Sign out, then Connect Gmail again and "
                "tick the Gmail (read-only) checkbox on Google's permission screen.")
    if "invalid_scope" in low:
        return ("Google says the saved sign-in does not include the Gmail permission. Click Sign out, then Connect Gmail "
                "again, and tick the Gmail (read-only) checkbox on Google's permission screen. Also check that "
                "Data Access in Google Auth Platform lists gmail.readonly.")
    if "invalid_grant" in low:
        return "Google rejected the saved sign-in (expired or revoked). Click Sign out, then Connect Gmail again."
    if exc.__class__.__name__ == "InvalidToken":
        return ("The saved Gmail token cannot be decrypted, probably because SECRET_KEY or TOKEN_ENCRYPTION_KEY changed. "
                "Click Sign out, then Connect Gmail again.")
    return f"Gmail sync failed ({exc.__class__.__name__}): {text[:300]}"


@app.post("/api/sync")
def sync(user=Depends(current_user), conn=Depends(db.get_db)):
    if user["is_demo"]:
        raise HTTPException(status_code=400, detail="Demo user has no Gmail; use Restart demo instead")
    if not user["refresh_token_enc"]:
        raise HTTPException(status_code=400, detail="No Gmail token stored; sign in again")
    try:
        creds = gmail_client.credentials_from_refresh_token(security.decrypt(user["refresh_token_enc"]))
        service = gmail_client.gmail_service(creds)
        stats = gmail_client.sync_mailbox(conn, user["id"], service)
        forecast.run_all(conn, user["id"], db.today())
    except Exception as exc:  # turn Google errors into a message a person can act on
        logging.getLogger("pricewatch").exception("Gmail sync failed")
        raise HTTPException(status_code=502, detail=explain_sync_error(exc))
    return {"stats": stats}


# ---------------- dashboard data ----------------
_PPY = {"monthly": 12, "quarterly": 4, "yearly": 1, "annual": 1, "half-yearly": 2}


def _monthly(price, billing):
    return round(price * _PPY.get(billing, 12) / 12, 2) if price else 0


def _spark(conn, plan_id):
    """Last 14 price points of the merged history, for the small trend line on each card."""
    try:
        events, _ = history.resolve_history(conn, plan_id)
    except Exception:
        return []
    return [float(e["new_price"]) for e in events if e.get("new_price")][-14:]


def _summary(subs):
    by_band = {"Low": 0, "Medium": 0, "High": 0}
    by_cat = {}
    spend = extra = 0.0
    for s in subs:
        m = s["monthly_equivalent"] or 0
        spend += m
        by_cat[s["category"]] = round(by_cat.get(s["category"], 0) + m, 2)
        if s["band"] in by_band:
            by_band[s["band"]] += 1
        if s["has_forecast"] and s["pred_price"] and s["last_price"] and (s["r12"] or 0) > 0:
            extra += max(0, s["pred_price"] - s["last_price"]) * s["periods_per_year"] * s["r12"]
    return {"monthly_spend": round(spend, 2), "predicted_extra_per_year": round(extra, 2),
            "needs_attention": by_band["High"], "by_band": by_band, "by_category": by_cat}

@app.get("/api/dashboard")
def dashboard(user=Depends(current_user), conn=Depends(db.get_db)):
    subs = []
    for r in conn.execute(
            "SELECT p.id, v.name AS vendor, v.category, p.plan_name, p.billing_period, p.walk_away_price, f.* FROM plans p "
            "JOIN vendors v ON v.id=p.vendor_id LEFT JOIN forecasts f ON f.plan_id=p.id WHERE p.user_id=%s "
            "ORDER BY COALESCE(f.r12, -1) DESC", (user["id"],)):
        subs.append({"plan_id": r["id"], "vendor": r["vendor"], "category": r["category"], "plan": r["plan_name"],
                     "billing": r["billing_period"], "walk_away_price": r["walk_away_price"], "has_forecast": r["computed_on"] is not None,
                     "last_price": r["last_price"], "pred_price": r["pred_price"], "elapsed_months": r["elapsed_months"],
                     "r3": r["r3"], "r6": r["r6"], "r12": r["r12"], "band": r["band"], "overdue": bool(r["overdue"]),
                     "pred_date": r["pred_date"], "lo_date": r["lo_date"], "hi_date": r["hi_date"],
                     "n_intervals": r["n_intervals"], "prior_source": r["prior_source"],
                     "history_note": r["history_note"], "low_confidence": bool(r["low_confidence"]),
                     "spark": _spark(conn, r["id"]), "periods_per_year": _PPY.get(r["billing_period"], 12),
                     "monthly_equivalent": _monthly(r["last_price"], r["billing_period"])})
    alerts = [dict(a) for a in conn.execute(
        "SELECT a.alert_type, a.message FROM alerts a JOIN plans p ON p.id=a.plan_id WHERE p.user_id=%s "
        "ORDER BY a.alert_type", (user["id"],))]
    events = [dict(e) for e in conn.execute(
        "SELECT v.name AS vendor, p.plan_name AS plan, e.event_date, e.old_price, e.new_price, e.event_type, e.source "
        "FROM price_events e JOIN plans p ON p.id=e.plan_id JOIN vendors v ON v.id=p.vendor_id "
        "WHERE p.user_id=%s ORDER BY e.event_date DESC", (user["id"],))]
    n_emails = conn.execute("SELECT COUNT(*) FROM processed_emails WHERE user_id=%s", (user["id"],)).fetchone()[0]
    ok, hits = db.audit_no_email_text(conn)
    return {"email": user["email"], "is_demo": bool(user["is_demo"]), "last_sync": user["last_sync"],
            "subscriptions": subs, "summary": _summary(subs), "alerts": alerts, "events": events,
            "privacy": {"emails_processed": n_emails, "email_text_stored": not ok, "audit_passed": ok}}


class WalkAway(BaseModel):
    price: Optional[float] = None


def _own_plan(conn, user, plan_id):
    if not conn.execute("SELECT 1 FROM plans WHERE id=%s AND user_id=%s", (plan_id, user["id"])).fetchone():
        raise HTTPException(status_code=404, detail="Subscription not found")


@app.get("/api/subscriptions/{plan_id}/explain")
def explain_subscription(plan_id: int, user=Depends(current_user), conn=Depends(db.get_db)):
    """Explainable-AI view of one subscription: trend, why the risk is what it is, what-ifs, insights, evidence."""
    _own_plan(conn, user, plan_id)
    result = explain.explain_plan(conn, plan_id, db.today())
    if result is None:
        raise HTTPException(status_code=404, detail="Not enough price history for this subscription yet")
    return result


@app.put("/api/subscriptions/{plan_id}/walk-away")
def set_walk_away(plan_id: int, body: WalkAway, user=Depends(current_user), conn=Depends(db.get_db)):
    """Set (or clear) the maximum price the user is willing to pay; alerts are recalculated."""
    _own_plan(conn, user, plan_id)
    if body.price is not None and body.price <= 0:
        raise HTTPException(status_code=400, detail="The price limit must be more than 0")
    conn.execute("UPDATE plans SET walk_away_price=%s WHERE id=%s", (body.price, plan_id))
    conn.commit()
    forecast.run_all(conn, user["id"], db.today())
    return {"plan_id": plan_id, "walk_away_price": body.price}


@app.get("/api/datasets")
def dataset_info(conn=Depends(db.get_db)):
    """Which public datasets are loaded (Indian price events, Kaggle U.S. prices) and how they are used."""
    return {"datasets": datasets.dataset_status(conn), "prior_mode": config.PRIOR_MODE, "kaggle_weight": config.KAGGLE_WEIGHT}


@app.get("/api/evaluation")
def evaluation():
    """Results of the offline evaluation script (python -m evaluation.run_evaluation), if it has been run."""
    path = config.RESULTS_DIR / "evaluation.json"
    if not path.exists():
        return {"available": False}
    out = {"available": True, **json.loads(path.read_text(encoding="utf-8"))}
    ml_path = config.RESULTS_DIR / "ml_evaluation.json"
    if ml_path.exists():
        out["ml"] = json.loads(ml_path.read_text(encoding="utf-8"))
    return out


@app.get("/api/market")
def market(conn=Depends(db.get_db)):
    """The public Indian price-event dataset (no personal data)."""
    return [dict(r) for r in conn.execute("SELECT vendor, plan, billing_period, event_date, old_price, new_price, "
                                           "event_type, verification_status, market, currency FROM market_events ORDER BY market, vendor, event_date")]


# ---------------- user control ----------------
@app.post("/api/disconnect")
def disconnect(request: Request, user=Depends(current_user), conn=Depends(db.get_db)):
    """Revoke the Google token and hard-delete every record of this user."""
    if user["refresh_token_enc"]:
        gmail_client.revoke_token(security.decrypt(user["refresh_token_enc"]))
    conn.execute("DELETE FROM users WHERE id=%s", (user["id"],))   # cascades to plans, events, forecasts, alerts, emails
    conn.commit()
    request.session.clear()
    return {"deleted": True}


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}
