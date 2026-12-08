"""run_evaluation.py - Section 12.4 of the report: how good are the forecasts?   Run:  python -m evaluation.run_evaluation

Method (leave-one-vendor-out, rolling origin, no future information):
  * every vendor is held out in turn; its category prior is built from the OTHER vendors only
  * for every month-end snapshot d the model sees only events up to d and predicts "price hike within 12 months?"
  * the label is what really happened in the next 12 months
  * the alert threshold is tuned on the other vendors' predictions (approximate nested tuning)
  * baselines: B1 category rule, B2 vendor rule, B3 constant base rate (reference for the Brier skill score)
Assumption: the price-event data are complete (a missing hike would be counted as "no hike").
Needs no database: it reads the CSV files directly.
"""
import json
import math
import random
import sys
from datetime import date

import numpy as np

from app import config, datasets, forecast as F, history

HORIZON = 12
N_BOOT = 500                                              # bootstrap resamples for the confidence intervals
GRID = [round(0.10 + 0.05 * i, 2) for i in range(15)]      # alert thresholds 0.10 ... 0.80
HIKES = history.HIKES


def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, min(d.day, 28))


# ----------------------------------------------------------------------------- data
def load_series(include_kaggle=True):
    events = datasets.read_india_csv(config.MARKET_CSV)
    kaggle_loaded = False
    if include_kaggle and config.KAGGLE_CSV.exists():
        try:
            events += datasets.read_kaggle_csv(config.KAGGLE_CSV)
            kaggle_loaded = True
        except datasets.DatasetError as e:
            print("Kaggle file ignored:", e, file=sys.stderr)
    groups = {}
    for e in events:
        if e["event_type"] == "cut":
            continue
        groups.setdefault((e["market"], e["vendor"], e["plan"], e["billing_period"]), []).append(
            dict(event_date=e["event_date"], old_price=e["old_price"], new_price=e["new_price"], event_type=e["event_type"]))
    for evs in groups.values():
        evs.sort(key=lambda x: x["event_date"])
    primary = history.pick_primary(groups)
    series = [dict(id=f"{m}:{v}", market=m, vendor=v, family=datasets.family_key(v), category=datasets.category_of(v), events=evs)
              for (m, v), evs in sorted(primary.items())]
    return series, kaggle_loaded


def prior_samples(target, d, all_series, mode):
    out = []
    for s in all_series:
        if s["family"] == target["family"] or s["category"] != target["category"]:
            continue
        if (s["market"] == "IN" and mode == "kaggle") or (s["market"] == "US" and mode == "india"):
            continue
        gaps, _, _ = history.intervals_from_events(s["events"], d)
        w = 1.0 if s["market"] == "IN" else config.KAGGLE_WEIGHT
        out += [(math.log(g), w, s["market"]) for g in gaps]
    return out


def snapshot_rows(target, all_series, mode, end):
    """One row per monthly snapshot of the held-out vendor."""
    rows = []
    t0 = target["events"][0]["event_date"]
    d = add_months(t0, 6)
    while add_months(d, HORIZON) <= end:
        xs, last_time, hikes = history.intervals_from_events(target["events"], d)
        samples = prior_samples(target, d, all_series, mode)
        prior, _, _ = F.prior_from_samples(samples)
        mu, sigma = F.fit_parameters(xs, prior)
        e = F.months_between(last_time, d)
        R, Se, overdue = F.risk_scores(mu, sigma, e)
        horizon_end = add_months(d, HORIZON)
        future = [h["event_date"] for h in target["events"] if h["event_type"] in HIKES and h["event_date"] > d]
        cat_gaps = [math.exp(s[0]) for s in samples]
        b1_cut = (float(np.median(cat_gaps)) if len(cat_gaps) >= 3 else 54.0) - HORIZON
        b2_cut = (float(np.median(xs)) - HORIZON) if xs else b1_cut
        pred = lo = hi = None
        if not overdue:
            pred, lo, hi = (F.add_months(last_time, F.predicted_months(mu, sigma, Se, q)) for q in (0.5, 0.1, 0.9))
        rows.append(dict(d=d, r12=R[12], y=int(any(f <= horizon_end for f in future)), next_hike=future[0] if future else None,
                         b1=int(e >= b1_cut), b2=int(e >= b2_cut), pred=pred, lo=lo, hi=hi))
        d = add_months(d, 1)
    return rows


# ----------------------------------------------------------------------------- metrics
def prf(pairs):
    """pairs = [(predicted 0/1, truth 0/1)] -> precision, recall, f1"""
    tp = sum(1 for p, y in pairs if p and y)
    fp = sum(1 for p, y in pairs if p and not y)
    fn = sum(1 for p, y in pairs if not p and y)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return prec, rec, f1


def average_precision(scores, labels):
    order = np.argsort(-np.array(scores), kind="stable")
    y = np.array(labels)[order]
    if y.sum() == 0:
        return 0.0
    tp = np.cumsum(y)
    precision = tp / np.arange(1, len(y) + 1)
    return float((precision * y).sum() / y.sum())


def tune_threshold(other_rows):
    best, best_f1 = 0.40, -1.0
    if not any(r["y"] for r in other_rows):
        return best
    for th in GRID:
        f1 = prf([(int(r["r12"] >= th), r["y"]) for r in other_rows])[2]
        if f1 > best_f1 + 1e-12:
            best, best_f1 = th, f1
    return best


def episodes(rows, th):
    """Alert episodes for one vendor: an alert fires when the risk first reaches th; it re-arms after a hike or 12 months."""
    alerts, last_alert = [], None
    hikes_seen = set()
    armed = True
    for r in rows:
        for h in {x["next_hike"] for x in rows if x["next_hike"]}:
            if h <= r["d"] and h not in hikes_seen:
                hikes_seen.add(h)
                armed = True
        if last_alert and (r["d"].year * 12 + r["d"].month) - (last_alert.year * 12 + last_alert.month) >= HORIZON:
            armed = True
        if r["r12"] >= th and armed:
            alerts.append(r)
            last_alert, armed = r["d"], False
    out = []
    for a in alerts:
        nxt = a["next_hike"]
        true = bool(nxt and nxt <= add_months(a["d"], HORIZON))
        out.append(dict(true=true, lead_days=(nxt - a["d"]).days if true else None))
    return out


def timing(rows_by_series):
    errs, covered = [], []
    for rows in rows_by_series.values():
        for h in {r["next_hike"] for r in rows if r["next_hike"]}:
            target = add_months(h, -6)
            cand = [r for r in rows if r["pred"] is not None and abs((r["d"] - target).days) <= 20 and r["next_hike"] == h]
            if cand:
                r = min(cand, key=lambda x: abs((x["d"] - target).days))
                errs.append(abs((r["pred"] - h).days) / F.DAYS_PER_MONTH)
                covered.append(r["lo"] <= h <= r["hi"])
    return errs, covered


def summarise(rows_by_series, thresholds):
    """Pooled metrics for the model, baselines and episodes."""
    allrows = [(sid, r) for sid, rows in rows_by_series.items() for r in rows]
    pairs = [(int(r["r12"] >= thresholds[sid]), r["y"]) for sid, r in allrows]
    p, rc, f1 = prf(pairs)
    prevalence = {sid: (sum(x["y"] for s2, rows in rows_by_series.items() if s2 != sid for x in rows) /
                        max(1, sum(len(rows) for s2, rows in rows_by_series.items() if s2 != sid))) for sid in rows_by_series}
    bs = float(np.mean([(r["r12"] - r["y"]) ** 2 for _, r in allrows]))
    bs_ref = float(np.mean([(prevalence[sid] - r["y"]) ** 2 for sid, r in allrows]))
    ep_all = []
    obs_years = 0.0
    for sid, rows in rows_by_series.items():
        ep_all += episodes(rows, thresholds[sid])
        obs_years += len(rows) / 12
    false = [e for e in ep_all if not e["true"]]
    leads = [e["lead_days"] for e in ep_all if e["true"]]
    errs, covered = timing(rows_by_series)
    return dict(
        n_snapshots=len(allrows), base_rate=_r(np.mean([r["y"] for _, r in allrows])), precision=_r(p), recall=_r(rc), f1=_r(f1),
        pr_auc=_r(average_precision([r["r12"] for _, r in allrows], [r["y"] for _, r in allrows])),
        brier=_r(bs), brier_skill_score=_r(1 - bs / bs_ref) if bs_ref > 0 else None,
        alerts=dict(n=len(ep_all), false_share=_r(len(false) / len(ep_all)) if ep_all else None,
                    false_per_vendor_year=_r(len(false) / obs_years) if obs_years else None,
                    lead_median_days=int(np.median(leads)) if leads else None,
                    lead_share_60d=_r(sum(1 for x in leads if x >= 60) / len(leads)) if leads else None),
        timing=dict(n=len(errs), median_abs_error_months=_r(np.median(errs), 1) if errs else None,
                    interval_coverage=_r(np.mean(covered)) if covered else None),
        baselines=dict(
            B0_reactive=dict(note="alerts only after the new price is charged: lead time 0 by definition"),
            B1_category_rule=dict(zip(("precision", "recall", "f1"), map(_r, prf([(r["b1"], r["y"]) for _, r in allrows])))),
            B2_vendor_rule=dict(zip(("precision", "recall", "f1"), map(_r, prf([(r["b2"], r["y"]) for _, r in allrows])))),
            B3_base_rate=dict(brier=_r(bs_ref), note="constant probability = the other vendors' hike rate")))


def _r(x, nd=3):
    return None if x is None else round(float(x), nd)


def bootstrap_ci(rows_by_series, thresholds, n_boot=None, seed=7):
    n_boot = n_boot or N_BOOT
    rng = random.Random(seed)
    ids = list(rows_by_series)
    f1s, bss = [], []
    for _ in range(n_boot):
        pick = [rng.choice(ids) for _ in ids]
        sub = {f"{i}#{k}": rows_by_series[s] for k, (i, s) in enumerate(zip(range(len(pick)), pick))}
        th = {f"{i}#{k}": thresholds[s] for k, (i, s) in enumerate(zip(range(len(pick)), pick))}
        m = summarise(sub, th)
        f1s.append(m["f1"])
        if m["brier_skill_score"] is not None:
            bss.append(m["brier_skill_score"])
    ci = lambda v: [_r(np.percentile(v, 2.5)), _r(np.percentile(v, 97.5))] if v else None
    return dict(f1=ci(f1s), brier_skill_score=ci(bss))


# ----------------------------------------------------------------------------- one evaluation run
def evaluate(all_series, target_market, mode, end):
    targets = [s for s in all_series if s["market"] == target_market]
    rows_by_series = {}
    for s in targets:
        rows = snapshot_rows(s, all_series, mode, end)
        if rows:
            rows_by_series[s["id"]] = rows
    if len(rows_by_series) < 2 or not any(r["y"] for rows in rows_by_series.values() for r in rows):
        return None
    thresholds = {}
    for sid in rows_by_series:
        other = [r for s2, rows in rows_by_series.items() if s2 != sid for r in rows]
        thresholds[sid] = tune_threshold(other)
    out = summarise(rows_by_series, thresholds)
    out["bootstrap_95ci"] = bootstrap_ci(rows_by_series, thresholds)
    out["vendors"] = [dict(vendor=sid.split(":", 1)[1], threshold=thresholds[sid], snapshots=len(rows_by_series[sid]),
                           hikes_in_window=len({r["next_hike"] for r in rows_by_series[sid] if r["next_hike"]}))
                      for sid in rows_by_series]
    out["n_vendors"] = len(rows_by_series)
    return out


def criteria(default, base_p1):
    """The measurable success criteria of Section 13 that this script can check (forecast part)."""
    a = default["alerts"]
    best_b = max(default["baselines"]["B1_category_rule"]["f1"], default["baselines"]["B2_vendor_rule"]["f1"])
    t = default["timing"]
    rows = [
        ("SC1", "precision >= 0.40, recall >= 0.60, F1 >= 0.48 (H = 12 months)",
         f"P {default['precision']}, R {default['recall']}, F1 {default['f1']}",
         default["precision"] >= 0.40 and default["recall"] >= 0.60 and default["f1"] >= 0.48),
        ("SC2", "F1 at least 0.05 above the better of B1 and B2; Brier skill score >= 0.10",
         f"F1 {default['f1']} vs best baseline {best_b}; BSS {default['brier_skill_score']}",
         default["f1"] >= best_b + 0.05 and (default["brier_skill_score"] or -1) >= 0.10),
        ("SC3", "median absolute date error <= 12 months; 80% interval covers 65% to 90% of hikes",
         f"error {t['median_abs_error_months']} months, coverage {t['interval_coverage']} (n={t['n']})",
         t["median_abs_error_months"] is not None and t["median_abs_error_months"] <= 12 and t["interval_coverage"] is not None
         and 0.65 <= t["interval_coverage"] <= 0.90),
        ("SC4", "false-alert share <= 60% and <= 0.5 false alerts per vendor-year",
         f"share {a['false_share']}, per vendor-year {a['false_per_vendor_year']}",
         a["false_share"] is not None and a["false_share"] <= 0.60 and a["false_per_vendor_year"] <= 0.5),
        ("SC5", ">= 70% of true alerts come >= 60 days ahead; median lead time >= 120 days",
         f"share {a['lead_share_60d']}, median {a['lead_median_days']} days",
         a["lead_share_60d"] is not None and a["lead_share_60d"] >= 0.70 and a["lead_median_days"] >= 120),
    ]
    return [dict(id=i, target=t_, value=v, met=bool(m)) for i, t_, v, m in rows]


def run(end=None):
    end = end or (date.fromisoformat(config.TODAY_OVERRIDE) if config.TODAY_OVERRIDE else date.today())
    series, kaggle_loaded = load_series()
    result = dict(generated_on=date.today().isoformat(), horizon_months=HORIZON, evaluation_end=end.isoformat(),
                  kaggle_loaded=kaggle_loaded, prior_comparison={}, assumptions=[
                      "Evaluated on the Indian vendors, one series per vendor; each vendor is held out in turn.",
                      "Price-event data are assumed complete; a hike missing from the data counts as 'no hike'.",
                      "Alert thresholds are tuned on the other vendors' predictions (approximate nested tuning).",
                      "Very few events per vendor: all numbers have wide confidence intervals."])
    modes = {"P1_india_only": "india"}
    if kaggle_loaded:
        modes.update({"P2_india_plus_kaggle": "combined", "P3_kaggle_only": "kaggle"})
    for name, mode in modes.items():
        result["prior_comparison"][name] = evaluate(series, "IN", mode, end)
    p1 = result["prior_comparison"]["P1_india_only"]
    p2 = result["prior_comparison"].get("P2_india_plus_kaggle")
    default_name = "P1_india_only"
    if p2 and p1 and (p2["brier_skill_score"] or -9) - (p1["brier_skill_score"] or -9) >= 0.05:
        default_name = "P2_india_plus_kaggle"
    result["prior_decision"] = dict(rule="P2 becomes the default only if its Brier skill score beats P1's by at least 0.05",
                                    chosen=default_name if p2 else "P1_india_only (Kaggle file not loaded)")
    default = result["prior_comparison"][default_name]
    if default:
        result["success_criteria"] = criteria(default, p1)
    if kaggle_loaded:
        # The Kaggle file ends in January 2024: snapshots whose 12-month window reaches past the last row have no
        # known answer and must not count as "no hike".
        result["kaggle_data_end"] = datasets.kaggle_last_date(config.KAGGLE_CSV).isoformat()
        result["development_check_us"] = evaluate(series, "US", "kaggle", min(end, datasets.kaggle_last_date(config.KAGGLE_CSV)))
    return result


def to_markdown(r):
    lines = ["# PriceWatch: evaluation results", "", f"Generated {r['generated_on']} | horizon {r['horizon_months']} months | data up to {r['evaluation_end']}", ""]
    for a in r["assumptions"]:
        lines.append(f"- {a}")
    lines += ["", "## Prior comparison (held-out Indian vendors)", "", "| Prior | vendors | snapshots | base rate | precision | recall | F1 | PR-AUC | Brier skill |", "|---|---|---|---|---|---|---|---|---|"]
    for name, m in r["prior_comparison"].items():
        if m:
            lines.append(f"| {name} | {m['n_vendors']} | {m['n_snapshots']} | {m['base_rate']} | {m['precision']} | {m['recall']} | {m['f1']} | {m['pr_auc']} | {m['brier_skill_score']} |")
        else:
            lines.append(f"| {name} | not enough data | | | | | | | |")
    lines += ["", f"Prior decision: {r['prior_decision']['rule']}. Chosen: **{r['prior_decision']['chosen']}**.", ""]
    if r.get("success_criteria"):
        lines += ["## Success criteria (Section 13, forecast part)", "", "| ID | Target | Result | Met |", "|---|---|---|---|"]
        for c in r["success_criteria"]:
            lines.append(f"| {c['id']} | {c['target']} | {c['value']} | {'yes' if c['met'] else 'NO'} |")
    return "\n".join(lines) + "\n"


def main():
    r = run()
    config.RESULTS_DIR.mkdir(exist_ok=True)
    (config.RESULTS_DIR / "evaluation.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    (config.RESULTS_DIR / "evaluation.md").write_text(to_markdown(r), encoding="utf-8")
    print(to_markdown(r))
    print(f"Saved to {config.RESULTS_DIR / 'evaluation.json'} and evaluation.md")


if __name__ == "__main__":
    main()
