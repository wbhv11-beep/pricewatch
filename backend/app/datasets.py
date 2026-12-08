"""datasets.py - reads the two public price datasets and keeps the database in sync with the files.

India dataset   backend/data/india_price_events.csv        built by the team, prices in INR
Kaggle dataset  backend/data/kaggle_streaming_prices.csv   public "Streaming Service Price History"
                (U.S., lowest-cost ad-free monthly plan, USD, columns: service, date, price)

If a file changes (or is added/removed) the database is refreshed automatically when the backend starts.
"""
import csv
import hashlib
import re
from datetime import date, datetime

from . import config
from .email_parser import VENDOR_CATEGORY

INDIA = "india_csv"
KAGGLE = "kaggle"
KAGGLE_URL = "https://baselight.app/u/kaggle/dataset/webdevbadger_streaming_service_prices"


class DatasetError(Exception):
    """The file exists but cannot be understood (the message says what to fix)."""


# ---------------------------------------------------------------- naming helpers
_KAGGLE_NAMES = {
    "netflix": "Netflix (U.S.)",
    "amazon prime video": "Amazon Prime Video (U.S.)", "prime video": "Amazon Prime Video (U.S.)",
    "amazon prime": "Amazon Prime Video (U.S.)", "prime": "Amazon Prime Video (U.S.)", "amazon": "Amazon Prime Video (U.S.)",
    "hulu": "Hulu (U.S.)", "disney+": "Disney+ (U.S.)", "disney": "Disney+ (U.S.)",
    "hbo max": "HBO Max (U.S.)", "hbo": "HBO Max (U.S.)", "max": "HBO Max (U.S.)",
    "apple tv+": "Apple TV+ (U.S.)", "apple tv": "Apple TV+ (U.S.)",
    "peacock": "Peacock (U.S.)", "paramount+": "Paramount+ (U.S.)", "paramount": "Paramount+ (U.S.)",
    "shudder": "Shudder (U.S.)", "crunchyroll": "Crunchyroll (U.S.)",
}
# The same service in the Indian dataset -> its U.S. series in the Kaggle dataset (used for comparison charts)
US_COUNTERPART = {"Netflix India": "Netflix (U.S.)", "Amazon Prime": "Amazon Prime Video (U.S.)",
                  "JioHotstar": "Disney+ (U.S.)"}
# Vendors that belong to the same company/service: never used as each other's "peers" (avoids data leakage)
_FAMILY = {"netflix india": "netflix", "netflix (u.s.)": "netflix",
           "amazon prime": "amazon", "amazon prime video (u.s.)": "amazon",
           "jiohotstar": "disney", "disney+ (u.s.)": "disney"}


def kaggle_display_name(raw):
    key = re.sub(r"\s+", " ", raw.strip().lower()).replace(" plus", "+")
    return _KAGGLE_NAMES.get(key, f"{raw.strip()} (U.S.)")


def family_key(vendor):
    return _FAMILY.get(vendor.lower(), vendor.lower())


def category_of(vendor):
    if vendor in VENDOR_CATEGORY:
        return VENDOR_CATEGORY[vendor]
    return "music" if any(w in vendor.lower() for w in ("music", "spotify", "audio", "podcast")) else "video"


# ---------------------------------------------------------------- date parsing
_DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%m-%d-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
                 "%Y-%m", "%Y/%m", "%b %Y", "%B %Y", "%b-%Y", "%b-%y", "%Y"]


def normalize_date(text, precision=None):
    """'2017' -> 2017-07-01, '2024-10' -> 2024-10-15, '2021-12-14' stays (used for the India CSV)."""
    text = text.strip()
    if len(text) == 4:
        return f"{text}-07-01"
    if len(text) == 7:
        return f"{text}-15"
    return text


def parse_date(text):
    """Returns (date, precision). Understands many layouts; month-only dates become the 15th."""
    t = text.strip().strip('"')
    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(t, fmt)
        except ValueError:
            continue
        precision = "year" if fmt == "%Y" else ("month" if fmt in ("%Y-%m", "%Y/%m", "%b %Y", "%B %Y", "%b-%Y", "%b-%y") else "day")
        if precision == "year":
            return date(d.year, 7, 1), precision
        if precision == "month":
            return date(d.year, d.month, 15), precision
        return d.date(), precision
    raise ValueError(f"unrecognised date '{text}'")


# ---------------------------------------------------------------- readers
def _norm_header(h):
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def _find(headers, candidates):
    for h in headers:
        if _norm_header(h) in candidates:
            return h
    return None


def read_india_csv(path):
    events = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            d = date.fromisoformat(normalize_date(r["effective_date"]))
            events.append(dict(
                vendor=r["vendor"], plan=r["plan"], billing_period=r["billing_period"], event_date=d,
                date_precision=r["date_precision"], old_price=float(r["old_price"]) if r["old_price"] else None,
                new_price=float(r["new_price"]), event_type=r["event_type"], event_group=r["event_group"],
                source_urls=r["source_urls"], verification_status=r["verification_status"], notes=r["notes"],
                market="IN", currency="INR", source=INDIA))
    return events


def read_kaggle_csv(path):
    """Turn the Kaggle price table (service, date, price) into price EVENTS:
    first row of a service = launch; a later row with a different price = increase or cut."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        svc = _find(headers, {"service", "streaming_service", "platform", "name", "provider", "streamingservice"})
        dat = _find(headers, {"date", "month", "period", "effective_date", "time", "year_month"})
        pri = _find(headers, {"price", "cost", "monthly_price", "fee", "amount", "price_usd", "usd"})
        if not (svc and dat and pri):
            raise DatasetError(f"Could not find the service/date/price columns. Columns found: {headers}. "
                               "Rename them to service, date, price (or send the first rows to your teammate).")
        rows = {}
        bad = 0
        for r in reader:
            try:
                d, prec = parse_date(r[dat])
                p = float(str(r[pri]).replace("$", "").replace(",", "").strip())
            except (ValueError, TypeError, AttributeError):
                bad += 1
                continue
            rows.setdefault(kaggle_display_name(r[svc]), {})[d] = (p, prec)   # one price per date
    if not rows:
        raise DatasetError(f"No usable rows found ({bad} rows could not be read). Check the date and price columns.")
    events = []
    for vendor, by_date in rows.items():
        prev = None
        for d in sorted(by_date):
            price, prec = by_date[d]
            if prev is None:
                etype, old = "launch", None
            elif price > prev + 1e-9:
                etype, old = "increase", prev
            elif price < prev - 1e-9:
                etype, old = "cut", prev
            else:
                continue
            events.append(dict(
                vendor=vendor, plan="Lowest-cost ad-free", billing_period="monthly", event_date=d, date_precision=prec,
                old_price=old, new_price=round(price, 2), event_type=etype, event_group=f"KG-{vendor}-{d.isoformat()}",
                source_urls=KAGGLE_URL, verification_status="public dataset (not independently verified)",
                notes="U.S. price, lowest-cost, ad-free, no bundle", market="US", currency="USD", source=KAGGLE))
            prev = price
    return events


def kaggle_last_date(path):
    """Date of the LAST row of the Kaggle file. The file says nothing about later months, so an evaluation must not
    treat 'no increase recorded after this date' as 'no increase happened'."""
    last = None
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        dat = _find(reader.fieldnames or [], {"date", "month", "period", "effective_date", "time", "year_month"})
        for r in reader:
            try:
                d, _ = parse_date(r[dat])
            except (ValueError, TypeError, AttributeError, KeyError):
                continue
            last = d if last is None or d > last else last
    return last


# ---------------------------------------------------------------- database sync
_SOURCES = [(INDIA, lambda: config.MARKET_CSV, read_india_csv), (KAGGLE, lambda: config.KAGGLE_CSV, read_kaggle_csv)]


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _insert(conn, e):
    conn.execute(
        "INSERT INTO market_events(vendor, plan, billing_period, event_date, date_precision, old_price, new_price,"
        " event_type, event_group, source_urls, verification_status, notes, market, currency, source)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (e["vendor"], e["plan"], e["billing_period"], e["event_date"], e["date_precision"], e["old_price"], e["new_price"],
         e["event_type"], e["event_group"], e["source_urls"], e["verification_status"], e["notes"],
         e["market"], e["currency"], e["source"]))


def sync_datasets(conn):
    """Make the market_events table match the dataset files. Never crashes the app on a bad file."""
    summary = {}
    for name, path_fn, reader in _SOURCES:
        path = path_fn()
        meta = conn.execute("SELECT sha256 FROM dataset_meta WHERE name=%s", (name,)).fetchone()
        if not path.exists():
            if meta:
                conn.execute("DELETE FROM market_events WHERE source=%s", (name,))
                conn.execute("DELETE FROM dataset_meta WHERE name=%s", (name,))
            summary[name] = {"loaded": False, "error": None}
            continue
        sha = _sha(path)
        if meta and meta["sha256"] == sha:
            summary[name] = {"loaded": True, "unchanged": True}
            continue
        try:
            events = reader(path)
            error = None
        except (DatasetError, KeyError, ValueError, OSError) as ex:
            events, error = [], f"{type(ex).__name__}: {ex}"
        conn.execute("DELETE FROM market_events WHERE source=%s", (name,))
        for e in events:
            _insert(conn, e)
        conn.execute(
            "INSERT INTO dataset_meta(name, sha256, rows, loaded_at, error) VALUES (%s,%s,%s,now(),%s) "
            "ON CONFLICT (name) DO UPDATE SET sha256=EXCLUDED.sha256, rows=EXCLUDED.rows, loaded_at=now(), error=EXCLUDED.error",
            (name, sha, len(events), error))
        summary[name] = {"loaded": error is None, "rows": len(events), "error": error}
    conn.commit()
    return summary


def dataset_status(conn):
    """What is loaded, for the dashboard's 'Data sources' card."""
    out = {}
    for name, path_fn, _ in _SOURCES:
        path = path_fn()
        meta = conn.execute("SELECT rows, loaded_at, error FROM dataset_meta WHERE name=%s", (name,)).fetchone()
        vendors = [dict(r) for r in conn.execute(
            "SELECT vendor, COUNT(*) AS events, SUM(CASE WHEN event_type IN ('increase','restructure_increase') THEN 1 ELSE 0 END) AS hikes, "
            "MIN(event_date) AS first_date, MAX(event_date) AS last_date FROM market_events WHERE source=%s "
            "GROUP BY vendor ORDER BY vendor", (name,))]
        out[name] = {"file": f"backend/data/{path.name}", "file_found": path.exists(),
                     "loaded": bool(meta and not meta["error"]), "rows": meta["rows"] if meta else 0,
                     "error": meta["error"] if meta else None, "vendors": vendors,
                     "currency": "INR" if name == INDIA else "USD",
                     "label": "Indian price events (team-built)" if name == INDIA else "Kaggle: Streaming Service Price History (U.S.)"}
    return out
