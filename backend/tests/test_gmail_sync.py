"""Tests the Gmail pipeline with a FAKE Gmail service (no Google account needed)."""
import base64

from app import config, db, gmail_client


class _Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeMessages:
    def __init__(self, mailbox):
        self.mailbox = mailbox          # id -> raw bytes
        self.calls = {"list": 0, "metadata": 0, "raw": 0}

    def list(self, userId, q, maxResults, pageToken=None):
        self.calls["list"] += 1
        self.q = q
        return _Exec({"messages": [{"id": i} for i in self.mailbox]})

    def get(self, userId, id, format, metadataHeaders=None):
        raw = self.mailbox[id]
        if format == "metadata":
            self.calls["metadata"] += 1
            from email import message_from_bytes
            m = message_from_bytes(raw)
            return _Exec({"payload": {"headers": [{"name": "From", "value": m["From"]}, {"name": "Subject", "value": m["Subject"]}]}})
        self.calls["raw"] += 1
        return _Exec({"raw": base64.urlsafe_b64encode(raw).decode().rstrip("=")})


class FakeService:
    def __init__(self, mailbox):
        self.msgs = FakeMessages(mailbox)

    def users(self):
        return self

    def messages(self):
        return self.msgs


def test_bodies_fetched_only_for_matching_emails():
    db.init_db()
    conn = db.connect()
    uid = conn.execute("INSERT INTO users(email, is_demo, created_at) VALUES ('t@x.com', FALSE, now()) RETURNING id").fetchone()[0]
    names = ["03_spotify_notice.txt", "06_netflix_promo.txt", "07_shop_offer.txt", "05_spotify_receipt.txt"]
    mailbox = {n: (config.SAMPLE_EMAIL_DIR / n).read_bytes() for n in names}
    svc = FakeService(mailbox)
    stats = gmail_client.sync_mailbox(conn, uid, svc)
    assert stats["listed"] == 4 and stats["header_checked"] == 4
    assert stats["bodies_fetched"] == 2             # only the two Spotify emails passed the header check
    assert svc.msgs.calls["raw"] == 2
    assert stats["stored"] == 2
    assert "from:(" in svc.msgs.q and "@spotify.com" in svc.msgs.q and "newer_than:5y" in svc.msgs.q
    ok, hits = db.audit_no_email_text(conn)
    assert ok and hits == 0
    again = gmail_client.sync_mailbox(conn, uid, FakeService(mailbox))
    assert again["duplicates"] == 2 and again["stored"] == 0     # second sync adds nothing
    conn.close()


def _mail(sender, subject, body, n):
    return (f"From: {sender}\nTo: a@b.com\nSubject: {subject}\nDate: Thu, 12 Nov 2026 10:00:00 +0530\n"
            f"Message-ID: <yt-{n}@test>\n\n{body}\n").encode()


def test_youtube_billed_through_google_is_found_and_other_google_mail_is_dropped():
    """In India YouTube Premium / Music receipts often come from Google Play or Google Payments, not youtube.com."""
    from app.email_parser import parse_email
    play = parse_email(_mail("Google Play <googleplay-noreply@google.com>", "Your Google Play Order Receipt",
                             "YouTube Premium Individual membership\nTotal: ₹149.00 / month", 1))
    assert (play["status"], play["vendor"], play["plan_name"], play["new_price"]) == ("ok", "YouTube Premium", "Individual", 149.0)
    music = parse_email(_mail("Google Payments <payments-noreply@google.com>", "Receipt for YouTube Music Premium",
                              "YouTube Music Premium\n₹119.00 per month", 2))
    assert (music["vendor"], music["category"], music["new_price"]) == ("YouTube Music", "music", 119.0)
    other = parse_email(_mail("Google Play <googleplay-noreply@google.com>", "Your Google Play Order Receipt",
                              "Candy Game coins\nTotal: ₹75.00", 3))
    assert other["status"] == "skipped_not_youtube" and other["vendor"] is None and other["new_price"] is None
    assert gmail_client.build_query().count("YouTube") == 1 and "from:(@google.com)" in gmail_client.build_query()


def test_youtube_premium_and_music_become_two_subscriptions():
    db.init_db()
    conn = db.connect()
    uid = conn.execute("INSERT INTO users(email, is_demo, created_at) VALUES ('yt@x.com', FALSE, now()) RETURNING id").fetchone()[0]
    mailbox = {"a": _mail("Google Play <googleplay-noreply@google.com>", "Your Google Play Order Receipt",
                          "YouTube Premium Individual membership\nTotal: ₹149.00 / month", 10),
               "b": _mail("Google Payments <payments-noreply@google.com>", "Receipt for YouTube Music Premium",
                          "YouTube Music Premium\n₹119.00 per month", 11)}
    stats = gmail_client.sync_mailbox(conn, uid, FakeService(mailbox))
    assert stats["stored"] == 2 and sorted(stats["vendors"]) == ["YouTube Music", "YouTube Premium"]
    names = {r[0] for r in conn.execute("SELECT v.name FROM plans p JOIN vendors v ON v.id=p.vendor_id WHERE p.user_id=%s", (uid,))}
    assert names == {"YouTube Music", "YouTube Premium"}
