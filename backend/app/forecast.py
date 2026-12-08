"""forecast.py - the forecasting engine (Section 12.2 of the report).

For every subscription we look at how many MONTHS passed between its past price hikes, model those gaps
with a log-normal curve, and ask: "the last hike was e months ago and nothing has happened since; what is
the chance the next hike lands within 3 / 6 / 12 months?"  That chance is the RISK SCORE.
"""
import math
import numpy as np
from scipy.stats import norm
from datetime import timedelta

from . import history

DAYS_PER_MONTH = 30.4375
DEFAULT_PRIOR = (math.log(54), 0.35)   # used when the category has too little data
K = 2             # how strongly we trust the category prior (pseudo-count)
SIGMA_MIN = 0.25  # never be more certain than this
THETA = 0.40      # alert threshold for the 12-month risk score


def months_between(d1, d2):
    return (d2 - d1).days / DAYS_PER_MONTH


def add_months(d, months):
    return d + timedelta(days=months * DAYS_PER_MONTH)


def fit_parameters(own_intervals, prior):
    """Equations (1) and (2): mix the vendor's own history with the category prior."""
    mu_c, sig_c = prior
    n = len(own_intervals)
    logs = [math.log(x) for x in own_intervals]
    mu_v = float(np.mean(logs)) if n else 0.0
    s2_v = float(np.var(logs, ddof=1)) if n >= 2 else 0.0
    mu = (n * mu_v + K * mu_c) / (n + K)
    sigma = max(SIGMA_MIN, math.sqrt((max(n - 1, 0) * s2_v + K * sig_c ** 2) / (max(n - 1, 0) + K)))
    return mu, sigma


def risk_scores(mu, sigma, e):
    """Equation (3): probability that the next hike falls within H months, given none has happened yet."""
    S = lambda x: 1 - norm.cdf((math.log(x) - mu) / sigma)
    e = max(e, 0.01)
    Se = float(S(e))
    overdue = bool(Se < 0.01)
    R = {h: (0.90 if overdue else float((Se - S(e + h)) / Se)) for h in (3, 6, 12)}
    return R, Se, overdue


def predicted_months(mu, sigma, Se, q):
    """Equation (4): month offset (from the last hike) at quantile q of the conditional distribution."""
    return math.exp(mu + sigma * norm.ppf(1 - (1 - q) * Se))


def risk_raw(mu, sigma, e, h=12):
    """Same probability as Equation (3) but without the 'overdue' rule (used to explain the score)."""
    S = lambda x: 1 - norm.cdf((math.log(max(x, 1e-6)) - mu) / sigma)
    e = max(e, 0.01)
    Se = max(S(e), 1e-12)
    return float(min(1.0, max(0.0, (S(e) - S(e + h)) / Se)))


def prior_from_samples(samples):
    """samples = [(ln gap, weight, market)] -> ((mu_c, sigma_c), label, info). Needs at least 3 gaps."""
    n = len(samples)
    n_in = sum(1 for s in samples if s[2] == "IN")
    n_us = n - n_in
    info = {"n_gaps": n, "n_india": n_in, "n_us": n_us}
    if n < 3:
        info["source"] = "default"
        return DEFAULT_PRIOR, "default prior", info
    x = np.array([s[0] for s in samples])
    w = np.array([s[1] for s in samples])
    mean = float(np.average(x, weights=w))
    var = float(np.average((x - mean) ** 2, weights=w)) * n / (n - 1)
    info["source"] = "category"
    label = f"category prior ({n_in} Indian + {n_us} U.S. gaps)" if n_us else f"category prior ({n_in} Indian gaps)"
    return (mean, max(math.sqrt(var), SIGMA_MIN)), label, info


def category_prior(conn, category, vendor, today):
    prior, label, info = prior_from_samples(history.category_samples(conn, category, vendor, today))
    return prior, label


def plan_model(conn, plan_id, today):
    """Everything the forecast (and the explanation) needs about one subscription, or None."""
    vendor, category, plan_name, billing, walk = conn.execute(
        "SELECT v.name, v.category, p.plan_name, p.billing_period, p.walk_away_price FROM plans p "
        "JOIN vendors v ON v.id=p.vendor_id WHERE p.id=%s", (plan_id,)).fetchone().values()
    events, note = history.resolve_history(conn, plan_id)
    xs, last_time, hikes = history.intervals_from_events(events, today)
    if last_time is None:
        return None
    samples = history.category_samples(conn, category, vendor, today)
    prior, prior_label, prior_info = prior_from_samples(samples)
    mu, sigma = fit_parameters(xs, prior)
    return dict(plan_id=plan_id, vendor=vendor, category=category, plan=plan_name, billing=billing, walk_away=walk,
                events=events, history_note=note, xs=xs, last_time=last_time, hikes=hikes, samples=samples,
                prior=prior, prior_label=prior_label, prior_info=prior_info, mu=mu, sigma=sigma,
                elapsed=months_between(last_time, today))


def forecast_from_model(m, today):
    e = m["elapsed"]
    R, Se, overdue = risk_scores(m["mu"], m["sigma"], e)
    band = "High" if R[12] >= THETA else ("Medium" if R[12] >= 0.20 else "Low")
    pred = lo = hi = None
    if not overdue:
        pred, lo, hi = (add_months(m["last_time"], predicted_months(m["mu"], m["sigma"], Se, q)) for q in (0.5, 0.1, 0.9))
    past = [ev for ev in m["events"] if ev["event_date"] <= today]
    last_price = past[-1]["new_price"]
    pcts = [h["new_price"] / h["old_price"] - 1 for h in m["hikes"] if h["old_price"]]
    g = float(np.median(pcts)) if pcts else 0.15
    return dict(elapsed=e, n=len(m["xs"]), prior=m["prior_label"], history_note=m["history_note"], mu=m["mu"],
                sigma=m["sigma"], r3=R[3], r6=R[6], r12=R[12], band=band, overdue=overdue, pred=pred, lo=lo, hi=hi,
                last_price=last_price, pred_price=last_price * (1 + g), median_pct=g, low_confidence=(len(m["xs"]) == 0), Se=Se)


def forecast_plan(conn, plan_id, today):
    m = plan_model(conn, plan_id, today)
    if m is None:
        return None, history.resolve_history(conn, plan_id)[1]
    return forecast_from_model(m, today), m["history_note"]


def _walk_away_messages(name, limit, res, confirmed, today):
    """Recommendations when a confirmed or predicted price crosses the user's walk-away price."""
    out = []
    if limit is None:
        return out
    for (d, price) in confirmed:
        if price > limit:
            out.append(f"{name}: the announced price Rs {price:,.0f} (from {d}) is above your limit of Rs {limit:,.0f}. "
                       "Consider downgrading, switching or cancelling before that date.")
    if res and not out:
        if res["last_price"] > limit:
            out.append(f"{name}: the current price Rs {res['last_price']:,.0f} is already above your limit of Rs {limit:,.0f}.")
        elif (res["band"] == "High" or res["overdue"]) and res["pred_price"] > limit:
            out.append(f"{name}: a price rise is likely and the predicted price Rs {res['pred_price']:,.0f} would pass your "
                       f"limit of Rs {limit:,.0f}. Decide in advance whether to keep it.")
    return out


def run_all(conn, user_id, today):
    """Forecast every plan of one user, store results, create alerts."""
    plan_ids = [r["id"] for r in conn.execute("SELECT id FROM plans WHERE user_id=%s", (user_id,))]
    for pid in plan_ids:
        conn.execute("DELETE FROM forecasts WHERE plan_id=%s", (pid,))
        conn.execute("DELETE FROM alerts WHERE plan_id=%s", (pid,))
    for pid in plan_ids:
        m = plan_model(conn, pid, today)
        res = forecast_from_model(m, today) if m else None
        row = conn.execute("SELECT v.name || ' - ' || p.plan_name || ' (' || p.billing_period || ')' AS name, p.walk_away_price AS walk "
                           "FROM plans p JOIN vendors v ON v.id=p.vendor_id WHERE p.id=%s", (pid,)).fetchone()
        name, walk = row["name"], row["walk"]
        confirmed = [(r["event_date"], r["new_price"]) for r in conn.execute(
            "SELECT event_date, new_price FROM price_events WHERE plan_id=%s AND source='notice_email' AND event_date>%s",
            (pid, today)).fetchall()]
        for d, price in confirmed:
            conn.execute("INSERT INTO alerts(plan_id, alert_type, created_on, message) VALUES (%s,%s,%s,%s)",
                         (pid, "confirmed", today, f"{name}: price changes to Rs {price:,.0f} on {d} (from the vendor's notice)."))
        if res is not None:
            conn.execute(
                "INSERT INTO forecasts(plan_id, computed_on, elapsed_months, n_intervals, prior_source, history_note, mu, sigma,"
                " r3, r6, r12, band, overdue, pred_date, lo_date, hi_date, last_price, pred_price, low_confidence)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (pid, today, res["elapsed"], res["n"], res["prior"], res["history_note"], res["mu"], res["sigma"],
                 res["r3"], res["r6"], res["r12"], res["band"], bool(res["overdue"]), res["pred"], res["lo"], res["hi"],
                 res["last_price"], res["pred_price"], bool(res["low_confidence"])))
            if res["band"] == "High" or res["overdue"]:
                conn.execute("INSERT INTO alerts(plan_id, alert_type, created_on, message) VALUES (%s,%s,%s,%s)",
                             (pid, "forecast", today, f"{name}: {res['r12']:.0%} chance of a price hike within 12 months "
                                                      f"({res['elapsed']:.0f} months since the last change)."))
        for msg in _walk_away_messages(name, walk, res, confirmed, today):
            conn.execute("INSERT INTO alerts(plan_id, alert_type, created_on, message) VALUES (%s,%s,%s,%s)",
                         (pid, "recommendation", today, msg))
    conn.commit()
