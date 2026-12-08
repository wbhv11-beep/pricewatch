"""email_parser.py - reads one email and extracts price information.

Step 1  HEADER CHECK   only From / Subject are looked at. If the sender is not on the vendor
                       allow-list, or the subject has no subscription word, the BODY IS NEVER READ.
Step 2  BODY PARSING   only for emails that passed step 1: vendor, plan, old/new price in rupees,
                       effective date. The body is then thrown away (only extracted fields are saved).
"""
import hashlib
import re
from datetime import date
from email import message_from_bytes
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser

# sender domain -> (vendor name as used in the dataset, category)
ALLOW_LIST = {
    "amazon.in": ("Amazon Prime", "video"),
    "netflix.com": ("Netflix India", "video"),
    "hotstar.com": ("JioHotstar", "video"),
    "jiohotstar.com": ("JioHotstar", "video"),
    "sonyliv.com": ("SonyLIV", "video"),
    "zee5.com": ("ZEE5", "video"),
    "youtube.com": ("YouTube Premium", "music"),
    "spotify.com": ("Spotify", "music"),
    "apple.com": ("Apple Music", "music"),
    "jiosaavn.com": ("JioSaavn", "music"),
    "demoflix.example": ("DemoFlix (fictional)", "video"),
}
VENDOR_CATEGORY = {v: c for v, c in ALLOW_LIST.values()}
VENDOR_CATEGORY["YouTube Music"] = "music"

# Google Play / Google Payments send ONE kind of receipt for everything a person buys, and in India a
# YouTube subscription is often billed that way, so its receipt does not come from youtube.com.
# These senders are only accepted when the Gmail search found the word "YouTube" in the message AND the
# message body (read in memory, then discarded) really is about YouTube; everything else is dropped unread.
SHARED_SENDERS = {"google.com": ("YouTube Premium", "music")}
YOUTUBE_VENDORS = ("YouTube Premium", "YouTube Music")

SUBJECT_WORDS = ["price", "receipt", "invoice", "renewal", "membership", "subscription",
                 "billing", "plan", "payment"]

# Rupee amounts:  Rs. 149 | INR 2,199.00 | ₹1,499 | ₹ 1,49,900 (Indian digit grouping)
AMT = r"(?:₹|Rs\.?|INR)\s*(\d+(?:,\d{2,3})*(?:\.\d{1,2})?)"
FROM_TO = re.compile(r"from\s+" + AMT + r".{0,30}?\bto\s+" + AMT, re.IGNORECASE | re.DOTALL)

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_PATTERNS = [
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})"), "dmy"),
    (re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})"), "mdy"),
    (re.compile(r"(\d{4})-(\d{2})-(\d{2})"), "iso"),
]
EFFECTIVE_WORDS = re.compile(r"(effective|w\.e\.f\.?|starting|take effect|applies from|from)\s*$", re.IGNORECASE)


class _Stripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag in ("br", "p", "div", "tr", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def strip_html(html):
    s = _Stripper()
    s.feed(html)
    return re.sub(r"[ \t\r\f\v\xa0]+", " ", "".join(s.parts))


def _decode_part(part):
    """Decode one MIME part to text (handles base64 / quoted-printable and the charset)."""
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    try:
        return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def extract_text(msg):
    """Prefer the text/plain part; otherwise strip tags from the HTML part."""
    if msg.is_multipart():
        plain = html = None
        for part in msg.walk():
            if part.is_multipart() or part.get_content_disposition() == "attachment":
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain" and plain is None:
                plain = _decode_part(part)
            elif ctype == "text/html" and html is None:
                html = _decode_part(part)
        return plain if plain else strip_html(html or "")
    text = _decode_part(msg)
    return strip_html(text) if msg.get_content_type() == "text/html" else text


def to_number(text):
    return float(text.replace(",", ""))


def find_dates(text):
    found = []
    for pattern, kind in DATE_PATTERNS:
        for m in pattern.finditer(text):
            try:
                if kind == "dmy":
                    d, mon, y = int(m.group(1)), MONTHS[m.group(2)[:3].lower()], int(m.group(3))
                elif kind == "mdy":
                    mon, d, y = MONTHS[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(3))
                else:
                    y, mon, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                found.append((m.start(), date(y, mon, d)))
            except (KeyError, ValueError):
                continue
    return sorted(found)


def pick_effective_date(text):
    dates = find_dates(text)
    for pos, d in dates:
        if EFFECTIVE_WORDS.search(text[max(0, pos - 25):pos]):
            return d
    return dates[0][1] if dates else None


def classify(subject, body):
    s, t = subject.lower(), (subject + " " + body).lower()
    if "price" in s or FROM_TO.search(subject + " " + body) or "new price" in t:
        return "price_change_notice"
    if "receipt" in s or "invoice" in s or "payment received" in t:
        return "receipt"
    if "renewal" in s:
        return "renewal"
    return "other"


def vendor_for_domain(domain):
    found = next((v for d, v in ALLOW_LIST.items() if domain == d or domain.endswith("." + d)), None)
    if found:
        return found
    return next((v for d, v in SHARED_SENDERS.items() if domain == d or domain.endswith("." + d)), None)


def refine_youtube(out, subject, body):
    """YouTube Premium and YouTube Music Premium are two different subscriptions: tell them apart from the text.
    Returns False when the message turns out not to be about YouTube at all (e.g. another Google Play purchase)."""
    low = (subject + " " + body).lower()
    if "youtube" not in low:
        return False
    music_only = "youtube music premium" in low or ("youtube music" in low and "youtube premium" not in low)
    out["vendor"] = "YouTube Music" if music_only else "YouTube Premium"
    out["category"] = "music"
    return True


def youtube_plan(text):
    m = re.search(r"\b(family|student|individual|duo)\s+(?:plan|membership)|youtube (?:music )?premium\s*[-:(]?\s*(family|student|individual|duo)\b",
                  text.lower())
    return (m.group(1) or m.group(2)).title() if m else "Individual"


def check_headers(from_value, subject):
    """STEP 1 on its own (used by the Gmail sync before any body is fetched).
    Returns (vendor_tuple or None, ok)."""
    sender = parseaddr(from_value or "")[1].lower()
    domain = sender.split("@")[-1] if "@" in sender else ""
    vendor = vendor_for_domain(domain)
    ok = bool(vendor) and any(w in (subject or "").lower() for w in SUBJECT_WORDS)
    return vendor, ok


def detect_billing(text):
    low = text.lower()
    if re.search(r"annual|per year|yearly|/year|12 months", low):
        return "annual"
    if re.search(r"quarter|3 months|three months", low):
        return "quarterly"
    if re.search(r"6 months|six months|half[- ]year|semi", low):
        return "semiannual"
    return "monthly"


def parse_email(raw):
    """Pure function: raw email (str or bytes) in -> dictionary of extracted fields out."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    msg = message_from_bytes(bytes(raw))
    from_value = msg.get("From", "")
    subject = msg.get("Subject", "") or ""
    domain = parseaddr(from_value)[1].lower().split("@")[-1]
    try:
        email_date = parsedate_to_datetime(msg.get("Date")).date()
    except Exception:
        email_date = date.today()
    key = msg.get("Message-ID") or f"{subject}|{msg.get('Date')}|{from_value}"
    msg_hash = hashlib.sha256(key.encode()).hexdigest()[:16]
    out = {"status": "ok", "vendor": None, "category": None, "domain": domain, "subject": subject,
           "email_date": email_date, "msg_hash": msg_hash, "email_type": None, "plan_name": None,
           "billing": None, "old_price": None, "new_price": None, "effective_date": None, "body_read": False}

    vendor, ok = check_headers(from_value, subject)           # ---- step 1: header check
    if not vendor:
        out.update(status="skipped_sender", email_type="skipped")
        return out
    out["vendor"], out["category"] = vendor
    if not ok:
        out.update(status="skipped_subject", email_type="skipped")
        return out

    body = extract_text(msg)                                   # ---- step 2: body parsing
    out["body_read"] = True
    if out["vendor"] in YOUTUBE_VENDORS and not refine_youtube(out, subject, body):
        out.update(status="skipped_not_youtube", email_type="skipped", vendor=None, category=None)  # other Google product
        return out
    out["email_type"] = classify(subject, body)
    text = subject + "\n" + body
    plan_line = re.search(r"^Plan:\s*(.+)$", body, re.MULTILINE)
    plan_text = plan_line.group(1) if plan_line else ""
    out["plan_name"] = re.sub(r"\(.*?\)", "", plan_text).strip() or (
        youtube_plan(subject + " " + body) if out["vendor"] in YOUTUBE_VENDORS else "Standard")
    out["billing"] = detect_billing(plan_text + " " + body)
    m = FROM_TO.search(text)
    if m:
        out["old_price"], out["new_price"] = to_number(m.group(1)), to_number(m.group(2))
    else:
        amounts = re.findall(AMT, text, re.IGNORECASE)
        if amounts:
            out["new_price"] = to_number(amounts[0])
    out["effective_date"] = pick_effective_date(body)
    return out
