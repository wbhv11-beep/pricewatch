from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app import config, email_parser as P


def read(name):
    return (config.SAMPLE_EMAIL_DIR / name).read_text(encoding="utf-8")


def test_notice_old_new_price_and_date():
    p = P.parse_email(read("01_amazon_prime_notice.txt"))
    assert (p["vendor"], p["email_type"], p["old_price"], p["new_price"]) == ("Amazon Prime", "price_change_notice", 999, 1499)
    assert p["effective_date"].isoformat() == "2021-12-14"
    assert p["billing"] == "annual" and p["plan_name"] == "Prime"


def test_rupee_formats():
    assert P.to_number("1,49,900.00") == 149900.0
    amounts = [P.to_number(x) for x in __import__("re").findall(P.AMT, "₹1,499 Rs. 149 INR 2,199.00 ₹ 499.00")]
    assert amounts == [1499, 149, 2199, 499]


def test_date_formats():
    assert P.pick_effective_date("effective August 15, 2025").isoformat() == "2025-08-15"
    assert P.pick_effective_date("w.e.f. 28 January 2026").isoformat() == "2026-01-28"
    assert P.pick_effective_date("starting 2027-03-01").isoformat() == "2027-03-01"


def test_sender_not_on_allow_list_is_skipped_without_reading_body():
    p = P.parse_email(read("07_shop_offer.txt"))
    assert p["status"] == "skipped_sender" and p["body_read"] is False


def test_subject_without_keyword_is_skipped_without_reading_body():
    p = P.parse_email(read("06_netflix_promo.txt"))
    assert p["status"] == "skipped_subject" and p["body_read"] is False


def test_html_only_email():
    p = P.parse_email(read("12_netflix_receipt_html.txt"))
    assert p["email_type"] == "receipt" and p["new_price"] == 499 and p["plan_name"] == "Standard"


def test_multipart_prefers_plain_text():
    m = MIMEMultipart("alternative")
    m["From"], m["Subject"], m["Date"], m["Message-ID"] = "Spotify <no-reply@spotify.com>", "Your Spotify receipt", "Sat, 05 Sep 2026 07:45:00 +0530", "<x@y>"
    m.attach(MIMEText("Amount charged: ₹139.00\nPlan: Individual (Monthly)", "plain", "utf-8"))
    m.attach(MIMEText("<p>Amount charged: ₹999</p>", "html", "utf-8"))
    p = P.parse_email(m.as_bytes())
    assert p["new_price"] == 139


def test_check_headers():
    vendor, ok = P.check_headers("Spotify <no-reply@spotify.com>", "Your receipt")
    assert vendor[0] == "Spotify" and ok
    assert P.check_headers("x@unknown.com", "Your receipt") == (None, False)


# ---------------- accuracy on the hand-labelled sample emails ----------------
def parser_accuracy():
    """Field-level accuracy against tests/parser_labels.json (labels were written by reading each email)."""
    import json
    from pathlib import Path
    here = Path(__file__).parent
    labels = json.loads((here / "parser_labels.json").read_text(encoding="utf-8"))
    fields = ["vendor", "email_type", "plan_name", "billing", "old_price", "new_price", "effective_date"]
    correct = total = 0
    per_field = {f: [0, 0] for f in fields}
    mistakes = []
    types_true, types_pred = [], []
    for name, want in labels.items():
        got = P.parse_email((here.parent / "sample_emails" / name).read_text(encoding="utf-8"))
        types_true.append(want["email_type"]); types_pred.append(got["email_type"])
        for f in fields:
            g = got[f].isoformat() if f == "effective_date" and got[f] else got[f]
            w = want[f]
            ok = (g == w) or (isinstance(g, float) and w is not None and abs(g - w) < 1e-9)
            per_field[f][1] += 1; total += 1
            if ok:
                per_field[f][0] += 1; correct += 1
            else:
                mistakes.append((name, f, w, g))
    f1s = {}
    for c in sorted(set(types_true)):
        tp = sum(1 for t, p in zip(types_true, types_pred) if t == c and p == c)
        fp = sum(1 for t, p in zip(types_true, types_pred) if t != c and p == c)
        fn = sum(1 for t, p in zip(types_true, types_pred) if t == c and p != c)
        f1s[c] = round(2 * tp / (2 * tp + fp + fn), 3) if (2 * tp + fp + fn) else 1.0
    return {"emails": len(labels), "fields_correct": correct, "fields_total": total,
            "field_accuracy": round(correct / total, 4), "per_field": {f: f"{a}/{b}" for f, (a, b) in per_field.items()},
            "email_type_f1": f1s, "mistakes": mistakes,
            "note": "Emails are synthetic and written by the team, so this measures our own templates only."}


def test_parser_accuracy_on_labelled_samples():
    r = parser_accuracy()
    assert r["field_accuracy"] >= 0.95, r["mistakes"]
