"""explain.py - Explainable AI (XAI) for ONE subscription: what the dashboard shows when you click a row.

The forecast is a small, transparent model, so it can be explained exactly (no black box):

  * trend      the price history, every change, and the gaps between increases
  * why        the 12-month risk is split into 3 additive steps that add up to the final number:
                 start    a typical vendor of this category, right after a price change
                 + time   the effect of how long ago the last change was
                 + vendor the effect of this vendor's own history
  * what-if    how the risk would change if time passes, or if the vendor behaved a bit differently
  * insights   totals, averages, yearly cost impact, comparison with peers and with the U.S. dataset
  * evidence   every past event with its source and verification status
"""
import math
from datetime import timedelta

import numpy as np

from . import config, datasets, forecast as F, history, ml_model

PERIODS_PER_YEAR = {"monthly": 12, "quarterly": 4, "semiannual": 2, "annual": 1}
LABEL = {"launch": "first price", "increase": "increase", "restructure_increase": "increase (plan restructure)", "cut": "cut"}


def _iso(d):
    return d.isoformat() if d else None


def _rs(x):
    return f"Rs {x:,.0f}"


def _f(x, nd=4):
    return None if x is None else round(float(x), nd)


def _source_label(src):
    return {"market": "public dataset", "notice_email": "your email (notice)", "receipt_email": "your email (receipt)"}.get(src, src)


def ml_block(events, today, survival_r12):
    """Second opinion from the model trained on the Kaggle dataset (None if the model file does not exist).
    The explanation is exact: logit = typical level + the push of every feature. The same pushes are also shown as
    percentage-point steps (largest first) that add up exactly to the final probability."""
    out = ml_model.risk_for_events(events, today)
    if out is None:
        return None
    p = out["typical_risk"]
    steps = [{"label": "A typical Kaggle service on a typical month", "value": _f(p), "kind": "start"}]
    z = out["intercept"]
    for c in out["contributions"]:
        z += c["logit_effect"]
        q = 1.0 / (1.0 + math.exp(-z))
        steps.append({"label": c["label"] + f" ({c['value']:g})", "value": _f(q - p), "kind": "delta", "clipped": c["clipped"]})
        p = q
    diff = out["risk"] - survival_r12
    return {"risk": _f(out["risk"]), "typical_risk": _f(out["typical_risk"]), "threshold": out["threshold"],
            "alert": bool(out["risk"] >= out["threshold"]), "steps": steps, "total": _f(out["risk"]),
            "contributions": out["contributions"], "any_clipped": any(c["clipped"] for c in out["contributions"]),
            "versus_survival": "similar" if abs(diff) < 0.05 else ("higher" if diff > 0 else "lower"),
            "difference_pts": _f(diff * 100, 1), "trained_on": out["trained_on"], "n_train": out["n_train"],
            "n_services": out["n_services"], "feature_set": out["feature_set"], "data_end": out["data_end"],
            "reliability": ml_model.reliability(out["risk"], out["feature_set"]),
            "note": "A second opinion. It was trained only on the Kaggle U.S. price file, so it knows U.S. streaming habits, "
                    "not Indian ones. The headline risk and the alerts come from the survival model."}


def explain_plan(conn, plan_id, today):
    m = F.plan_model(conn, plan_id, today)
    if m is None:
        return None
    res = F.forecast_from_model(m, today)
    mu, sigma = m["mu"], m["sigma"]
    mu_c, sig_c = m["prior"]
    e, n = m["elapsed"], len(m["xs"])
    past = [ev for ev in m["events"] if ev["event_date"] <= today]
    first, last = past[0], past[-1]

    # ------------------------------------------------------------ 1. trend
    series = [{"date": _iso(ev["event_date"]), "price": ev["new_price"], "old_price": ev["old_price"], "type": ev["event_type"],
               "source": _source_label(ev["source"]), "future": ev["event_date"] > today} for ev in m["events"]]
    times = [first["event_date"]] + [h["event_date"] for h in m["hikes"]]
    gaps = []
    for i, h in enumerate(m["hikes"]):
        months = (h["event_date"] - times[i]).days / F.DAYS_PER_MONTH
        gaps.append({"from": _iso(times[i]), "to": _iso(h["event_date"]), "months": round(months, 1),
                     "price_change_pct": _f(h["new_price"] / h["old_price"] - 1) if h["old_price"] else None,
                     "new_price": h["new_price"]})

    # ------------------------------------------------------------ 2. risk curve (risk vs months since the last change)
    max_e = max(96, int(e) + 37)
    curve = [{"e": k, "vendor_model": _f(F.risk_raw(mu, sigma, k)), "category_only": _f(F.risk_raw(mu_c, sig_c, k))}
             for k in range(0, max_e + 1, 1)]

    # ------------------------------------------------------------ 3. why: additive decomposition of the 12-month risk
    base = F.risk_raw(mu_c, sig_c, 0.01)
    after_time = F.risk_raw(mu_c, sig_c, e)
    final_raw = F.risk_raw(mu, sigma, e)
    steps = [
        {"label": "Typical " + m["category"] + " vendor, right after a price change", "value": _f(base), "kind": "start"},
        {"label": f"Time since your last change ({e:.0f} months)", "value": _f(after_time - base), "kind": "delta"},
        {"label": "This vendor's own history" if n else "This vendor's own history (none yet)", "value": _f(final_raw - after_time), "kind": "delta"},
    ]
    if res["overdue"]:
        steps.append({"label": "Overdue rule (far beyond the usual gap)", "value": _f(res["r12"] - final_raw), "kind": "delta"})
    decomposition = {"steps": steps, "total": _f(res["r12"]),
                     "note": "start + effects = final risk. A positive effect pushes the risk up, a negative one pulls it down."}

    # ------------------------------------------------------------ 4. what-if
    def r12(mu_, sigma_, e_):
        return F.risk_scores(mu_, sigma_, e_)[0][12]
    what_if = [{"label": f"If {k} more months pass with no price change", "risk": _f(r12(mu, sigma, e + k))} for k in (3, 6, 12)]
    what_if.append({"label": "If this vendor's gaps were 20% shorter (raises prices sooner)", "risk": _f(r12(mu - math.log(1.2), sigma, e))})
    what_if.append({"label": "If this vendor's gaps were 20% longer (raises prices later)", "risk": _f(r12(mu + math.log(1.2), sigma, e))})
    if n >= 1:
        logs = [math.log(x) for x in m["xs"]]
        s_v = max(F.SIGMA_MIN, math.sqrt(float(np.var(logs, ddof=1)))) if n >= 2 else sig_c
        what_if.append({"label": "Using only this vendor's own gaps (ignoring the category)", "risk": _f(r12(float(np.mean(logs)), s_v, e))})
    what_if.append({"label": "Using only the category's typical gaps", "risk": _f(r12(mu_c, sig_c, e))})

    # ------------------------------------------------------------ 5. drivers (plain language)
    median_gap = math.exp(mu)
    w_own = n / (n + F.K)
    info = m["prior_info"]
    drivers = [
        {"factor": "Time since last change", "value": f"{e:.0f} months",
         "meaning": f"The model's typical gap is about {median_gap:.0f} months, so you are {min(e / median_gap, 9.99):.0%} of the way there."},
        {"factor": "Weight of this vendor's own history", "value": f"{w_own:.0%}",
         "meaning": (f"{n} past gap(s) are known for this vendor; the rest of the estimate comes from the category prior."
                     if n else "No past gap is known yet, so the estimate comes entirely from the category prior.")},
        {"factor": "How regular the gaps are", "value": f"spread {sigma:.2f}",
         "meaning": f"Gaps typically vary by a factor of about {math.exp(sigma):.1f}x, so the exact timing is uncertain."},
        {"factor": "Category prior", "value": m["prior_label"],
         "meaning": ("Built from other vendors of the same category." if info["source"] == "category"
                     else "Too few peer gaps are known, so a default (median 54 months) is used.")},
    ]
    statuses = {}
    for ev in m["events"]:
        key = ev.get("verification") or ("from your emails" if ev["source"] != "market" else "unknown")
        statuses[key] = statuses.get(key, 0) + 1
    confidence = "High" if n >= 4 else ("Medium" if n >= 2 else "Low")

    # ------------------------------------------------------------ 6. insights
    years = max((today - first["event_date"]).days / 365.25, 1e-9)
    total_pct = last["new_price"] / first["new_price"] - 1 if first["new_price"] else None
    cagr = (last["new_price"] / first["new_price"]) ** (1 / years) - 1 if years >= 0.5 and first["new_price"] else None
    pcts = [h["new_price"] / h["old_price"] - 1 for h in m["hikes"] if h["old_price"]]
    n_cuts = sum(1 for ev in past if ev["event_type"] == "cut")
    periods = PERIODS_PER_YEAR.get(m["billing"], 12)
    extra_year = (res["pred_price"] - res["last_price"]) * periods
    peer_gaps = [math.exp(s[0]) for s in m["samples"]]
    peers = None
    if len(peer_gaps) >= 3 and m["xs"]:
        own_med = float(np.median(m["xs"]))
        peers = {"category_median_gap_months": round(float(np.median(peer_gaps)), 1), "own_median_gap_months": round(own_med, 1),
                 "share_of_peer_gaps_longer": _f(sum(1 for g in peer_gaps if g > own_med) / len(peer_gaps), 2),
                 "n_peer_gaps": len(peer_gaps)}
    last_change = None
    if len(past) > 1:
        lc = past[-1]
        last_change = {"date": _iso(lc["event_date"]), "type": lc["event_type"], "old_price": lc["old_price"], "new_price": lc["new_price"],
                       "pct": _f(lc["new_price"] / lc["old_price"] - 1) if lc["old_price"] else None}
    insights = {
        "first_price": first["new_price"], "first_date": _iso(first["event_date"]), "current_price": res["last_price"],
        "total_change_pct": _f(total_pct), "yearly_growth_pct": _f(cagr), "n_hikes": len(m["hikes"]), "n_cuts": n_cuts,
        "avg_gap_months": _f(np.mean(m["xs"]), 1) if m["xs"] else None,
        "median_gap_months": _f(np.median(m["xs"]), 1) if m["xs"] else None,
        "avg_hike_pct": _f(np.mean(pcts)) if pcts else None, "max_hike_pct": _f(max(pcts)) if pcts else None,
        "min_hike_pct": _f(min(pcts)) if pcts else None,
        "last_change": last_change, "predicted_price": _f(res["pred_price"], 2), "predicted_extra_per_year": _f(extra_year, 0),
        "periods_per_year": periods, "peers": peers, "walk_away_price": m["walk_away"],
    }

    # ------------------------------------------------------------ 7. U.S. (Kaggle) comparison
    us = None
    cp = history.us_counterpart(conn, m["vendor"])
    if cp:
        name, uev = cp
        uh = [x for x in uev if x["event_type"] in ("increase", "restructure_increase")]
        ugaps = [(b["event_date"] - a["event_date"]).days / F.DAYS_PER_MONTH for a, b in zip(uev, uev[1:])
                 if b["event_type"] in ("increase", "restructure_increase")]
        us = {"service": name, "currency": "USD", "source": "Kaggle: Streaming Service Price History",
              "first_price": uev[0]["new_price"], "current_price": uev[-1]["new_price"], "n_hikes": len(uh),
              "total_change_pct": _f(uev[-1]["new_price"] / uev[0]["new_price"] - 1),
              "avg_gap_months": _f(np.mean(ugaps), 1) if ugaps else None,
              "data_through": _iso(conn.execute("SELECT MAX(event_date) FROM market_events WHERE market='US'").fetchone()[0]),
              "series": [{"date": _iso(x["event_date"]), "price": x["new_price"], "type": x["event_type"]} for x in uev]}

    # ------------------------------------------------------------ 8. evidence
    evidence = [{"date": _iso(ev["event_date"]), "type": ev["event_type"], "old_price": ev["old_price"], "new_price": ev["new_price"],
                 "source": _source_label(ev["source"]), "verification": ev.get("verification"), "urls": ev.get("urls"), "notes": ev.get("notes")}
                for ev in m["events"]]

    # ------------------------------------------------------------ 9. narrative
    lines = []
    head = f"{m['vendor']} ({m['plan']}, {m['billing']}) costs {_rs(res['last_price'])}."
    if last_change and last_change["old_price"]:
        head += (f" The last change was {e:.0f} months ago ({last_change['date']}: {_rs(last_change['old_price'])} to "
                 f"{_rs(last_change['new_price'])}).")
    else:
        head += f" No price increase is recorded since the first price on {first['event_date']} ({e:.0f} months)."
    lines.append(head)
    if gaps:
        lines.append("Gaps between its increases were " + ", ".join(f"{g['months']:.0f}" for g in gaps) +
                     f" months (average {np.mean(m['xs']):.0f}). Increases averaged {np.mean(pcts):.0%}." if pcts else
                     "Gaps between its increases were " + ", ".join(f"{g['months']:.0f}" for g in gaps) + " months.")
    lines.append(f"The model combines this vendor's history (weight {w_own:.0%}) with the typical gap of its category "
                 f"(about {math.exp(mu_c):.0f} months) and estimates a {res['r12']:.0%} chance of a price rise within 12 months "
                 f"({res['band']} risk).")
    effects = {"time since the last change": after_time - base, "this vendor's own history": final_raw - after_time}
    top = max(effects, key=lambda k: abs(effects[k]))
    lines.append(f"The biggest driver is {top} ({effects[top]:+.0%} points). Start value {base:.0%} for a typical vendor right after a change.")
    if res["pred"]:
        lines.append(f"The most likely time of the next increase is around {res['pred']:%b %Y} (80% range {res['lo']:%b %Y} to "
                     f"{res['hi']:%b %Y}); the predicted new price is about {_rs(res['pred_price'])}, roughly {_rs(max(extra_year, 0))} more per year.")
    lines.append(f"Confidence: {confidence}. " + ("Few past gaps exist, so treat this as a rough guide." if confidence == "Low" else
                 "A few past gaps exist, but timing remains uncertain." if confidence == "Medium" else "Several past gaps support this estimate."))

    return {
        "plan_id": plan_id, "vendor": m["vendor"], "plan": m["plan"], "billing": m["billing"], "category": m["category"],
        "currency": "INR", "today": _iso(today),
        "forecast": {"r3": _f(res["r3"]), "r6": _f(res["r6"]), "r12": _f(res["r12"]), "band": res["band"], "overdue": res["overdue"],
                     "pred_date": _iso(res["pred"]), "lo_date": _iso(res["lo"]), "hi_date": _iso(res["hi"]),
                     "pred_price": _f(res["pred_price"], 2), "last_price": res["last_price"], "elapsed_months": _f(e, 1)},
        "series": series, "gaps": gaps, "risk_curve": curve, "current": {"e": _f(e, 2), "risk": _f(res["r12"])},
        "decomposition": decomposition, "what_if": what_if, "drivers": drivers, "confidence": confidence,
        "data_quality": statuses, "insights": insights, "us_comparison": us, "evidence": evidence, "narrative": lines,
        "ml": ml_block(m["events"], today, res["r12"]),
        "model": {"gap_model": "log-normal", "pseudo_count_k": F.K, "min_spread": F.SIGMA_MIN, "alert_threshold": F.THETA,
                  "bands": {"low": "< 20%", "medium": "20% to 40%", "high": ">= 40%"}, "prior_mode": config.PRIOR_MODE,
                  "kaggle_weight": config.KAGGLE_WEIGHT, "prior": m["prior_label"], "history": m["history_note"]},
    }
