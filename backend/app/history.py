"""history.py - builds the price history used by the forecast.

History of one user subscription = public market dataset (same vendor, same billing period)
                                   + the events learned from the user's own emails.
Events that describe the same change (same new price, within 45 days) are counted once.
"""
from datetime import date, timedelta

HIKES = ("increase", "restructure_increase")


def _d(value):
    """PostgreSQL DATE columns come back as date objects; accept text too."""
    return value if isinstance(value, date) else date.fromisoformat(value)


def market_series(conn, vendor, plan_name, billing):
    """Return (events, label). Picks the dataset series that matches the plan; falls back to the
    most-populated series of the same vendor and billing period (and says so in the label)."""
    rows = conn.execute("SELECT plan, event_date, old_price, new_price, event_type, verification_status, source_urls, notes "
                        "FROM market_events WHERE market='IN' AND lower(vendor)=lower(%s) AND billing_period=%s "
                        "ORDER BY event_date", (vendor, billing)).fetchall()
    if not rows:
        return [], None
    by_plan = {}
    for r in rows:
        by_plan.setdefault(r["plan"], []).append(r)
    want = plan_name.lower()
    chosen, note = None, ""
    for label in by_plan:
        if label.lower() == want:
            chosen, note = label, f"matched dataset series '{label}'"
            break
    if chosen is None:
        for label in by_plan:
            if label.lower() in want or want in label.lower():
                chosen, note = label, f"matched dataset series '{label}'"
                break
    if chosen is None:
        chosen = max(by_plan, key=lambda k: sum(1 for r in by_plan[k] if r["event_type"] in HIKES))
        note = f"closest dataset series '{chosen}' (no exact plan match)"
    events = [dict(event_date=_d(r["event_date"]), old_price=r["old_price"], new_price=r["new_price"],
                   event_type=r["event_type"], source="market", verification=r["verification_status"],
                   urls=r["source_urls"], notes=r["notes"]) for r in by_plan[chosen]]
    return events, note


def resolve_history(conn, plan_id):
    """Combined, de-duplicated, date-sorted history for one user plan. Returns (events, note)."""
    row = conn.execute(
        "SELECT v.name, p.plan_name, p.billing_period FROM plans p JOIN vendors v ON v.id=p.vendor_id WHERE p.id=%s",
        (plan_id,)).fetchone()
    vendor, plan_name, billing = row["name"], row["plan_name"], row["billing_period"]
    market, label = market_series(conn, vendor, plan_name, billing)
    user = [dict(event_date=_d(r["event_date"]), old_price=r["old_price"], new_price=r["new_price"],
                 event_type=r["event_type"], source=r["source"])
            for r in conn.execute("SELECT event_date, old_price, new_price, event_type, source FROM price_events "
                                  "WHERE plan_id=%s ORDER BY event_date, id", (plan_id,))]
    merged = list(market)
    for u in user:
        dup = any(m["new_price"] == u["new_price"] and abs((m["event_date"] - u["event_date"]).days) <= 45
                  for m in market)
        if not dup:
            merged.append(u)
    merged.sort(key=lambda e: e["event_date"])
    parts = []
    if label:
        parts.append(f"public dataset: {label}")
    if user:
        parts.append(f"{len(user)} event(s) from your emails")
    return merged, "; ".join(parts) or "no history yet"


def last_known_price(conn, plan_id, as_of):
    """Price of a plan on or before the date `as_of` (a date)."""
    events, _ = resolve_history(conn, plan_id)
    prior = [e for e in events if e["event_date"] <= as_of]
    return prior[-1]["new_price"] if prior else None


def intervals_from_events(events, today):
    """Months between the first event and each hike that already happened.
    Returns (intervals_in_months, last_time, hikes)."""
    past = [e for e in events if e["event_date"] <= today]
    if not past:
        return [], None, []
    t0 = past[0]["event_date"]
    hikes = [e for e in past[1:] if e["event_type"] in HIKES]
    times = [t0] + [h["event_date"] for h in hikes]
    xs = []
    for a, b in zip(times, times[1:]):
        m = (b - a).days / 30.4375
        if m > 0:
            xs.append(m)
    return xs, times[-1], hikes


def pick_primary(series):
    """series = {(market, vendor, plan, billing): events}. Keep ONE series per (market, vendor): the one with the most
    hikes (then the longest). Plan variants that changed on the same day (annual/monthly, family/student ...) would
    otherwise count the same business decision several times."""
    best = {}
    for (market, vendor, plan, billing), events in series.items():
        hikes = sum(1 for e in events if e["event_type"] in HIKES)
        score = (hikes, len(events))
        if (market, vendor) not in best or score > best[(market, vendor)][0]:
            best[(market, vendor)] = (score, events)
    return {k: v[1] for k, v in best.items()}


def category_samples(conn, category, exclude_vendor, today):
    """Gaps (in months) between hikes of OTHER vendors in the same category, as (ln gap, weight, market).
    India gaps weigh 1.0, U.S. (Kaggle) gaps weigh KAGGLE_WEIGHT; config.PRIOR_MODE chooses what is used.
    Vendors of the same company (e.g. Netflix India and Netflix U.S.) are excluded to avoid leakage."""
    import math
    from . import config, datasets
    mode = config.PRIOR_MODE
    fam = datasets.family_key(exclude_vendor)
    rows = conn.execute("SELECT vendor, plan, billing_period, market, event_date, old_price, new_price, event_type "
                        "FROM market_events WHERE event_type<>'cut' ORDER BY vendor, plan, billing_period, event_date").fetchall()
    series = {}
    for r in rows:
        if datasets.family_key(r["vendor"]) == fam or datasets.category_of(r["vendor"]) != category:
            continue
        if (r["market"] == "IN" and mode == "kaggle") or (r["market"] == "US" and mode == "india"):
            continue
        series.setdefault((r["market"], r["vendor"], r["plan"], r["billing_period"]), []).append(
            dict(event_date=_d(r["event_date"]), old_price=r["old_price"], new_price=r["new_price"], event_type=r["event_type"]))
    samples = []
    for (market, vendor), events in pick_primary(series).items():
        weight = 1.0 if market == "IN" else config.KAGGLE_WEIGHT
        gaps, _, _ = intervals_from_events(events, today)
        samples += [(math.log(g), weight, market) for g in gaps]
    return samples


def us_counterpart(conn, vendor):
    """The same service's U.S. price series from the Kaggle dataset (for the comparison chart), or None."""
    from . import datasets
    name = datasets.US_COUNTERPART.get(vendor)
    if not name:
        return None
    rows = conn.execute("SELECT event_date, old_price, new_price, event_type FROM market_events "
                        "WHERE market='US' AND vendor=%s ORDER BY event_date", (name,)).fetchall()
    if not rows:
        return None
    return name, [dict(event_date=_d(r["event_date"]), old_price=r["old_price"], new_price=r["new_price"],
                       event_type=r["event_type"]) for r in rows]
