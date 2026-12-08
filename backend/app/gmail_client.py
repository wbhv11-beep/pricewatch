"""gmail_client.py - Google sign-in (OAuth 2.0) and the Gmail search described in Section 8 of the report.

Scope requested:  gmail.readonly  (read-only). gmail.metadata is NOT enough: it cannot read bodies and
cannot use the search parameter q.  Minimising access is therefore enforced by THIS code:

  1. search only emails from allow-listed vendor domains            (messages.list with q)
  2. check From + Subject with format=metadata                      (no body)
  3. fetch the full message ONLY for emails that pass step 2        (format=raw)
  4. parse in memory, store extracted fields only, throw the text away
"""
import base64
from datetime import datetime

from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from . import config, email_parser, ingest, security

SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email",
          "https://www.googleapis.com/auth/gmail.readonly"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def client_config():
    return {"web": {"client_id": config.GOOGLE_CLIENT_ID, "client_secret": config.GOOGLE_CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": TOKEN_URI,
                    "redirect_uris": [config.GOOGLE_REDIRECT_URI]}}


def build_flow(state=None):
    return Flow.from_client_config(client_config(), scopes=SCOPES, state=state, redirect_uri=config.GOOGLE_REDIRECT_URI)


def credentials_from_refresh_token(refresh_token):
    # No scopes here on purpose: when refreshing, Google uses the permissions that were granted at sign-in.
    # Sending a scope list again can be rejected with "invalid_scope" if it differs even slightly from the grant.
    return Credentials(None, refresh_token=refresh_token, token_uri=TOKEN_URI, client_id=config.GOOGLE_CLIENT_ID,
                       client_secret=config.GOOGLE_CLIENT_SECRET)


def gmail_service(credentials):
    credentials.refresh(GoogleRequest())
    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


def build_query(years=5):
    domains = sorted({d for d in email_parser.ALLOW_LIST if not d.endswith(".example")})
    senders = " OR ".join(f"@{d}" for d in domains)
    # second clause: Google Play / Payments receipts, but only those that mention YouTube (searched by Gmail itself)
    return f"(from:({senders}) OR (from:(@google.com) YouTube)) newer_than:{years}y"


def list_message_ids(service, query, limit=500):
    ids, token = [], None
    while len(ids) < limit:
        resp = service.users().messages().list(userId="me", q=query, maxResults=100, pageToken=token).execute()
        ids += [m["id"] for m in resp.get("messages", [])]
        token = resp.get("nextPageToken")
        if not token:
            break
    return ids[:limit]


def fetch_headers(service, msg_id):
    msg = service.users().messages().get(userId="me", id=msg_id, format="metadata",
                                         metadataHeaders=["From", "Subject"]).execute()
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}


def fetch_raw(service, msg_id):
    msg = service.users().messages().get(userId="me", id=msg_id, format="raw").execute()
    raw = msg["raw"]
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def sync_mailbox(conn, user_id, service, years=5, limit=500):
    """Run the 4-step pipeline for one user. Returns counters for the dashboard."""
    stats = {"listed": 0, "header_checked": 0, "bodies_fetched": 0, "stored": 0, "duplicates": 0, "skipped": 0,
             "vendors": []}
    ids = list_message_ids(service, build_query(years), limit)
    stats["listed"] = len(ids)
    for mid in ids:
        h = fetch_headers(service, mid)                              # step 2: headers only
        stats["header_checked"] += 1
        _, ok = email_parser.check_headers(h.get("from", ""), h.get("subject", ""))
        if not ok:
            stats["skipped"] += 1
            continue
        raw = fetch_raw(service, mid)                                # step 3: body, matches only
        stats["bodies_fetched"] += 1
        log, _ = ingest.ingest_raw(conn, user_id, raw)               # step 4: parse, store fields, discard text
        if log["status"] == "stored":
            stats["stored"] += 1
            if log["vendor"] and log["vendor"] not in stats["vendors"]:
                stats["vendors"].append(log["vendor"])
        elif log["status"] == "duplicate":
            stats["duplicates"] += 1
        else:
            stats["skipped"] += 1
        del raw
    conn.execute("UPDATE users SET last_sync=%s WHERE id=%s", (datetime.now(), user_id))
    conn.commit()
    return stats


def revoke_token(refresh_token):
    """Ask Google to revoke the token (best effort)."""
    try:
        import requests
        requests.post("https://oauth2.googleapis.com/revoke", params={"token": refresh_token},
                      headers={"content-type": "application/x-www-form-urlencoded"}, timeout=10)
    except Exception:
        pass


def user_email_from_credentials(credentials):
    """The id_token returned by Google contains the user's email."""
    from google.oauth2 import id_token
    info = id_token.verify_oauth2_token(credentials.id_token, GoogleRequest(), config.GOOGLE_CLIENT_ID)
    return info["email"]


def store_user(conn, email, refresh_token):
    enc = security.encrypt(refresh_token)
    row = conn.execute("SELECT id FROM users WHERE email=%s", (email,)).fetchone()
    if row:
        conn.execute("UPDATE users SET refresh_token_enc=%s WHERE id=%s", (enc, row["id"]))
        uid = row["id"]
    else:
        uid = conn.execute("INSERT INTO users(email, refresh_token_enc, is_demo, created_at) VALUES (%s,%s,FALSE,%s) RETURNING id",
                           (email, enc, datetime.now())).fetchone()["id"]
    conn.commit()
    return uid
