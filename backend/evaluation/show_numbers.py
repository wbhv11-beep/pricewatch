"""show_numbers.py - prints the REAL counts behind the accuracy numbers, in plain tables (for the viva).

Run (in the backend folder):   python -m evaluation.show_numbers

It only READS. It does not change results/evaluation.json, the model or the database.
It uses the same functions as run_evaluation.py and the same evaluation date as the saved results,
so the totals match results/evaluation.md. The last line says whether they match.
"""
import json
from datetime import date

import numpy as np

from app import config, forecast as F
from evaluation import run_evaluation as E

MODES = {"P1_india_only": "india", "P2_india_plus_kaggle": "combined", "P3_kaggle_only": "kaggle"}


def load_saved():
    path = config.RESULTS_DIR / "evaluation.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def alert_rows(rows, th):
    """Same rule as run_evaluation.episodes, but keeps the alert row so the date can be shown."""
    out, last_alert, hikes_seen, armed = [], None, set(), True
    for r in rows:
        for h in {x["next_hike"] for x in rows if x["next_hike"]}:
            if h <= r["d"] and h not in hikes_seen:
                hikes_seen.add(h)
                armed = True
        if last_alert and (r["d"].year * 12 + r["d"].month) - (last_alert.year * 12 + last_alert.month) >= E.HORIZON:
            armed = True
        if r["r12"] >= th and armed:
            out.append(r)
            last_alert, armed = r["d"], False
    return out


def date_errors(rows):
    """Same rule as run_evaluation.timing, but keeps the details of every rise."""
    out = []
    for h in sorted({r["next_hike"] for r in rows if r["next_hike"]}):
        target = E.add_months(h, -6)
        cand = [r for r in rows if r["pred"] is not None and abs((r["d"] - target).days) <= 20 and r["next_hike"] == h]
        if cand:
            r = min(cand, key=lambda x: abs((x["d"] - target).days))
            out.append(dict(real=h, made_on=r["d"], pred=r["pred"], lo=r["lo"], hi=r["hi"],
                            err=abs((r["pred"] - h).days) / F.DAYS_PER_MONTH, inside=bool(r["lo"] <= h <= r["hi"])))
    return out


def line(char="-", n=96):
    print(char * n)


def main():
    saved = load_saved()
    end = date.fromisoformat(saved["evaluation_end"]) if saved.get("evaluation_end") else (
        date.fromisoformat(config.TODAY_OVERRIDE) if config.TODAY_OVERRIDE else date.today())
    series, kaggle_loaded = E.load_series()
    name = (saved.get("prior_decision") or {}).get("chosen", "P1_india_only").split(" ")[0]
    note = ""
    if MODES.get(name, "india") != "india" and not kaggle_loaded:
        name, note = "P1_india_only", "  (Kaggle file not found here, so the India-only prior is shown)"
    mode = MODES.get(name, "india")

    targets = [s for s in series if s["market"] == "IN"]
    rows_by = {s["id"]: E.snapshot_rows(s, series, mode, end) for s in targets}
    rows_by = {k: v for k, v in rows_by.items() if v}
    th = {sid: E.tune_threshold([r for s2, rows in rows_by.items() if s2 != sid for r in rows]) for sid in rows_by}

    print()
    line("=")
    print("PriceWatch - the numbers behind the accuracy test (Indian vendors)")
    line("=")
    print(f"Data: Indian price events, {len(rows_by)} vendors. Prior used: {name}{note}")
    print(f"Test: each vendor held out in turn; evaluation date {end}; horizon {E.HORIZON} months")

    # ---- table 1: per vendor, per prediction
    print("\n1) PREDICTIONS (one per vendor per month; 'risk >= threshold' = flagged)")
    line()
    print(f"{'Vendor':<18}{'Threshold':>10}{'Predictions':>13}{'Rise followed':>15}{'Flagged':>9}{'Correct':>9}{'False':>7}{'Missed':>8}")
    line()
    T = dict(n=0, y=0, fl=0, tp=0, fp=0, fn=0)
    for sid, rows in rows_by.items():
        t = th[sid]
        n, y = len(rows), sum(r["y"] for r in rows)
        fl = sum(1 for r in rows if r["r12"] >= t)
        tp = sum(1 for r in rows if r["r12"] >= t and r["y"])
        fp, fn = fl - tp, y - tp
        print(f"{sid.split(':', 1)[1]:<18}{t:>10.2f}{n:>13}{y:>15}{fl:>9}{tp:>9}{fp:>7}{fn:>8}")
        for k, v in zip(T, (n, y, fl, tp, fp, fn)):
            T[k] += v
    line()
    print(f"{'ALL VENDORS':<18}{'':>10}{T['n']:>13}{T['y']:>15}{T['fl']:>9}{T['tp']:>9}{T['fp']:>7}{T['fn']:>8}")
    prec = T["tp"] / T["fl"] if T["fl"] else 0.0
    rec = T["tp"] / T["y"] if T["y"] else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    print(f"\n   Base rate = rise followed / predictions = {T['y']} / {T['n']} = {T['y'] / T['n']:.3f}")
    print(f"   Precision = correct / flagged        = {T['tp']} / {T['fl']} = {prec:.3f}")
    print(f"   Recall    = correct / rise followed  = {T['tp']} / {T['y']} = {rec:.3f}")
    print(f"   F1        = 2 x P x R / (P + R)      = {f1:.3f}")

    # ---- Brier
    allrows = [(sid, r) for sid, rows in rows_by.items() for r in rows]
    bs = float(np.mean([(r["r12"] - r["y"]) ** 2 for _, r in allrows]))
    prevalence = {sid: (sum(x["y"] for s2, rows in rows_by.items() if s2 != sid for x in rows) /
                        max(1, sum(len(rows) for s2, rows in rows_by.items() if s2 != sid))) for sid in rows_by}
    bs_ref = float(np.mean([(prevalence[sid] - r["y"]) ** 2 for sid, r in allrows]))
    print(f"\n   Brier (average of (risk - outcome)^2)            = {bs:.3f}")
    print(f"   Brier of always guessing the other vendors' rate = {bs_ref:.3f}")
    print(f"   Brier skill score = 1 - {bs:.3f} / {bs_ref:.3f}           = {1 - bs / bs_ref:.3f}   (below 0 = worse than that guess)")

    # ---- table 2: alerts
    print("\n2) ALERTS (one alert when a vendor's risk first reaches its threshold; quiet until the next rise or 12 months)")
    line()
    print(f"{'Vendor':<18}{'Alert date':<13}{'Risk':>7}  {'Real next rise':<16}{'Result':<28}{'Lead time'}")
    line()
    n_alerts = n_false = 0
    leads, obs_years = [], 0.0
    for sid, rows in rows_by.items():
        obs_years += len(rows) / 12
        found = alert_rows(rows, th[sid])
        assert [(bool(a["next_hike"] and a["next_hike"] <= E.add_months(a["d"], E.HORIZON))) for a in found] == \
               [e["true"] for e in E.episodes(rows, th[sid])], "alert rule differs from run_evaluation.py"
        for a in found:
            nxt = a["next_hike"]
            ok = bool(nxt and nxt <= E.add_months(a["d"], E.HORIZON))
            n_alerts += 1
            n_false += (not ok)
            lead = (nxt - a["d"]).days if ok else None
            if ok:
                leads.append(lead)
            print(f"{sid.split(':', 1)[1]:<18}{str(a['d']):<13}{a['r12']:>6.0%}  {str(nxt or '-'):<16}"
                  f"{'rise came within 12 months' if ok else 'FALSE: no rise in 12 months':<28}{str(lead) + ' days' if ok else '-'}")
    line()
    if n_alerts:
        print(f"   Alerts: {n_alerts}   false: {n_false} ({n_false / n_alerts:.0%})   "
              f"false per vendor-year = {n_false} / {obs_years:.1f} = {n_false / obs_years:.3f}")
        if leads:
            print(f"   Lead time of the correct alerts: median {int(np.median(leads))} days; "
                  f"{sum(1 for x in leads if x >= 60)} of {len(leads)} came 60 days or more ahead")

    # ---- table 3: date error
    print("\n3) DATE ERROR (the prediction made about 6 months before each rise, compared with the real date)")
    line()
    print(f"{'Vendor':<18}{'Real rise':<13}{'Predicted':<13}{'80% window':<26}{'Error':>10}  Inside window?")
    line()
    errs, ins = [], []
    for sid, rows in rows_by.items():
        for d in date_errors(rows):
            errs.append(d["err"])
            ins.append(d["inside"])
            print(f"{sid.split(':', 1)[1]:<18}{str(d['real']):<13}{str(d['pred']):<13}{str(d['lo']) + ' to ' + str(d['hi']):<26}"
                  f"{d['err']:>7.1f} mo  {'yes' if d['inside'] else 'no'}")
    line()
    if errs:
        print(f"   {len(errs)} rises: median error {np.median(errs):.1f} months; real date inside the 80% window "
              f"for {sum(ins)} of {len(ins)} = {np.mean(ins):.2f}")

    # ---- table 4: our model against the simple rules (exact counts, same predictions as table 1)
    print("\n4) RECALL: OUR MODEL AGAINST SIMPLE RULES (Indian vendors, the same predictions as table 1)")
    line()
    print("   Rule B1: warn when the wait since the last rise reaches the category's typical gap minus 12 months.")
    print("   Rule B2: the same, but with the vendor's own typical gap.   Always warn: warn in every month.")
    line()
    print(f"{'Who warns':<31}{'Flagged':>8}{'Caught':>8}{'False':>7}{'Missed':>8}{'Precision':>11}{'Recall':>8}{'F1':>7}")
    line()
    ys = [r["y"] for _, r in allrows]
    who = [("Our survival model", [int(r["r12"] >= th[sid]) for sid, r in allrows]),
           ("Simple rule B1 (category)", [r["b1"] for _, r in allrows]),
           ("Simple rule B2 (vendor's own)", [r["b2"] for _, r in allrows]),
           ("Always warn (every month)", [1] * len(allrows))]
    rule_pr = {}
    for label, flags in who:
        fl = sum(flags)
        tp = sum(1 for f, y in zip(flags, ys) if f and y)
        p, rc, f = E.prf(list(zip(flags, ys)))
        rule_pr[label] = (p, rc)
        print(f"{label:<31}{fl:>8}{tp:>8}{fl - tp:>7}{sum(ys) - tp:>8}{p:>11.3f}{rc:>8.3f}{f:>7.3f}")
    line()
    print("   More warnings = higher recall but lower precision. Warning every month gives recall 1.0 and precision = base rate.")

    # ---- table 5: every model on one screen, from the saved result files
    print("\n5) ALL MODELS ON ONE SCREEN (precision and recall are saved by the code; the 'about' counts are worked out from them)")
    line()
    pc = saved.get("prior_comparison") or {}
    chosen = (saved.get("prior_decision") or {}).get("chosen", "P1_india_only").split(" ")[0]
    main_row = pc.get(chosen)
    ml_path = config.RESULTS_DIR / "ml_evaluation.json"
    ml = json.loads(ml_path.read_text(encoding="utf-8")) if ml_path.exists() else {}
    fs = "logistic_" + (ml.get("model") or {}).get("feature_set", "ratio")
    table5 = []
    if main_row:
        base = {k: main_row[k] for k in ("base_rate", "n_snapshots")}
        b = main_row.get("baselines") or {}
        table5.append(("Survival, Indian vendors (main result)", main_row))
        table5.append(("Survival, India-only prior", pc.get("P1_india_only")))
        table5.append(("Simple rule B1, Indian vendors", {**b["B1_category_rule"], **base} if "B1_category_rule" in b else None))
        table5.append(("Simple rule B2, Indian vendors", {**b["B2_vendor_rule"], **base} if "B2_vendor_rule" in b else None))
    table5.append(("Kaggle model, tested on India", (ml.get("transfer_to_india") or {}).get(fs)))
    table5.append(("Kaggle model, inside Kaggle", (ml.get("within_kaggle") or {}).get(fs)))
    table5.append(("Survival, inside Kaggle", (ml.get("within_kaggle") or {}).get("survival_model")))
    print(f"{'Model and test':<40}{'Recall':>8}{'Caught out of':>20}{'Precision':>11}{'Flagged':>12}")
    line()
    for label, m in table5:
        if not m:
            print(f"{label:<40}  (not in the saved result files)")
            continue
        pos = round(m["base_rate"] * m["n_snapshots"])
        caught = round(m["recall"] * pos)
        flagged = round(caught / m["precision"]) if m["precision"] else 0
        print(f"{label:<40}{m['recall']:>8.3f}{'about ' + str(caught) + ' of ' + str(pos):>20}{m['precision']:>11.3f}{'about ' + str(flagged):>12}")
    line()

    # ---- check against the saved results
    saved_m = (saved.get("prior_comparison") or {}).get(name)
    if saved_m:
        sb = saved_m.get("baselines") or {}
        rules_same = all(abs(sb[k]["precision"] - rule_pr[lab][0]) < 0.0006 and abs(sb[k]["recall"] - rule_pr[lab][1]) < 0.0006
                         for k, lab in (("B1_category_rule", "Simple rule B1 (category)"), ("B2_vendor_rule", "Simple rule B2 (vendor's own)"))
                         if k in sb)
        same = (saved_m["n_snapshots"] == T["n"] and abs(saved_m["precision"] - prec) < 0.0006
                and abs(saved_m["recall"] - rec) < 0.0006 and abs(saved_m["f1"] - f1) < 0.0006
                and saved_m["alerts"]["n"] == n_alerts and rules_same)
        print("\nCheck against results/evaluation.json: " + ("MATCHES the saved results." if same else
              "DIFFERENT from the saved results - do not present these live; use the saved file."))
    print()


if __name__ == "__main__":
    main()
