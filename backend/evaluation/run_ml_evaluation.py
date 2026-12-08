"""run_ml_evaluation.py - train the machine-learning model ON THE KAGGLE DATASET and test it.   Run:
        python -m evaluation.run_ml_evaluation            (trains, tests, saves models/kaggle_logreg.json and results/ml_evaluation.*)
        python -m evaluation.run_ml_evaluation --train-only   (only train and save the model; takes a few seconds)

Two tests, both leave-out, both using only information that existed at the time of each prediction:

  A. Within Kaggle (leave-one-SERVICE-out): train on 9 U.S. services, predict the 10th. Repeated for every service.
  B. Kaggle -> India (the transfer test): train on the Kaggle services only, then predict the 7 Indian vendors, which the
     model has never seen. When an Indian vendor has a U.S. twin of the same company (Netflix India / Netflix U.S.), the twin
     is left out of that vendor's training set.

Models compared: logistic regression with three feature sets (full, scale-free, ratio) and a small gradient-boosting model.
The model that is saved for the app is the logistic regression whose feature set has the lowest leave-one-service-out
log-loss ON KAGGLE (a rule fixed before looking at India). Nothing is tuned on the Indian vendors: the regularisation
strength C and the alert threshold come from an inner leave-one-service-out loop on the training services only. Snapshots
whose 12-month window reaches past the last row of the Kaggle file are not used (the file says nothing about those months).
"""
import json
import sys
from datetime import date

import numpy as np

from app import config, datasets, ml_model as M
from evaluation import run_evaluation as E

C_GRID = [0.0003, 0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0]
CAL_BINS = [0.0, 0.1, 0.2, 0.3, 0.5, 1.0001]
KINDS = ["logistic_full", "logistic_scale_free", "logistic_ratio", "gradient_boosting"]
KIND_LABEL = {"logistic_full": "Logistic regression, all 8 features", "logistic_scale_free": "Logistic regression, 4 scale-free features",
              "logistic_ratio": "Logistic regression, 2 ratio features", "gradient_boosting": "Gradient boosting, all 8 features (comparison)",
              "survival_model": "Survival model (current default)"}


# ----------------------------------------------------------------------------- model fitting
def _need_sklearn():
    try:
        import sklearn  # noqa: F401
    except ImportError:
        sys.exit("scikit-learn is needed for training. In the backend folder run:  pip install scikit-learn")


def fit_logistic(X, y, C, set_name):
    """Returns the saved-model dictionary (standardisation + coefficients) for one feature set."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    names = M.FEATURE_SETS[set_name]
    idx = [M.FEATURE_NAMES.index(n) for n in names]
    Xs = np.array(X)[:, idx]
    sc = StandardScaler().fit(Xs)
    lr = LogisticRegression(C=C, max_iter=2000).fit(sc.transform(Xs), y)
    return dict(features=names, feature_set=set_name, mean=[float(v) for v in sc.mean_],
                scale=[float(v) if v > 0 else 1.0 for v in sc.scale_], coef=[float(v) for v in lr.coef_[0]],
                intercept=float(lr.intercept_[0]), C=C, lo=[float(v) for v in Xs.min(axis=0)], hi=[float(v) for v in Xs.max(axis=0)])


def fit_boosting(X, y):
    from sklearn.ensemble import GradientBoostingClassifier
    return GradientBoostingClassifier(n_estimators=100, max_depth=2, learning_rate=0.05, subsample=0.8, random_state=0).fit(X, y)


class LogitPredictor:
    def __init__(self, X, y, C, set_name):
        self.model = M.LogisticModel(fit_logistic(X, y, C, set_name))

    def __call__(self, X):
        return [self.model.predict(x) for x in X]


class BoostPredictor:
    def __init__(self, X, y):
        self.m = fit_boosting(X, y)

    def __call__(self, X):
        return list(self.m.predict_proba(np.array(X))[:, 1])


def stack(services):
    X = [x for s in services.values() for x in s["X"]]
    y = [v for s in services.values() for v in s["y"]]
    return np.array(X), np.array(y)


def logloss(probs, ys):
    p = np.clip(np.array(probs), 1e-6, 1 - 1e-6)
    y = np.array(ys)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def inner_loso(services, make):
    """Out-of-sample predictions for every training service, each predicted by a model trained on the others."""
    probs, ys = [], []
    for name in services:
        rest = {k: v for k, v in services.items() if k != name}
        X, y = stack(rest)
        pred = make(X, y)
        probs += pred(services[name]["X"])
        ys += list(services[name]["y"])
    return probs, ys


def constant_logloss(services):
    """Log-loss of always predicting the base rate of the other services (what a model must beat)."""
    probs, ys = [], []
    for name, sv in services.items():
        rate = float(np.mean([v for k, s in services.items() if k != name for v in s["y"]]))
        probs += [rate] * len(sv["y"])
        ys += list(sv["y"])
    return logloss(probs, ys)


def best_threshold(probs, ys):
    best, best_f1 = 0.40, -1.0
    if not any(ys):
        return best
    for th in E.GRID:
        f1 = E.prf([(int(p >= th), y) for p, y in zip(probs, ys)])[2]
        if f1 > best_f1 + 1e-12:
            best, best_f1 = th, f1
    return best


def tune_logistic(services, set_name):
    """Choose C by inner leave-one-service-out log-loss, and the alert threshold by inner F1. Training services only."""
    scores = {}
    for C in C_GRID:
        probs, ys = inner_loso(services, lambda X, y, C=C: LogitPredictor(X, y, C, set_name))
        scores[C] = (logloss(probs, ys), probs, ys)
    C = min(C_GRID, key=lambda c: scores[c][0])
    return C, best_threshold(scores[C][1], scores[C][2]), scores[C][0], {str(c): round(v[0], 4) for c, v in scores.items()}


def tune_boosting(services):
    probs, ys = inner_loso(services, lambda X, y: BoostPredictor(X, y))
    return best_threshold(probs, ys)


def make_predictor(kind, train):
    """Tune on the training services only, fit on all of them. Returns (predict function, alert threshold, C or None)."""
    X, y = stack(train)
    if kind == "gradient_boosting":
        return BoostPredictor(X, y), tune_boosting(train), None
    set_name = kind[len("logistic_"):]
    C, th, _, _ = tune_logistic(train, set_name)
    return LogitPredictor(X, y, C, set_name), th, C


# ----------------------------------------------------------------------------- scoring rows with a model
def with_probabilities(rows, events, predict):
    """Copy the accuracy-test rows and replace the survival-model risk by the ML probability.
    No predicted date is available from a classifier, so the timing columns stay empty."""
    xs = [M.features(events, r["d"]) for r in rows]
    probs = predict(xs)
    return [dict(r, r12=float(p), pred=None, lo=None, hi=None) for r, p in zip(rows, probs)]


def calibration(rows_by_series):
    allrows = [r for rows in rows_by_series.values() for r in rows]
    out = []
    for lo, hi in zip(CAL_BINS, CAL_BINS[1:]):
        sel = [r for r in allrows if lo <= r["r12"] < hi]
        out.append(dict(bin=f"{lo:.0%} to {min(hi, 1):.0%}", lo=lo, hi=min(hi, 1.0), n=len(sel),
                        mean_predicted=E._r(np.mean([r["r12"] for r in sel])) if sel else None,
                        observed_rate=E._r(np.mean([r["y"] for r in sel])) if sel else None))
    return out


def score(rows_by_series, thresholds):
    out = E.summarise(rows_by_series, thresholds)
    out["bootstrap_95ci"] = E.bootstrap_ci(rows_by_series, thresholds)
    out["calibration"] = calibration(rows_by_series)
    out["n_vendors"] = len(rows_by_series)
    out["thresholds"] = {k.split(":", 1)[1]: v for k, v in thresholds.items()}
    return out


# ----------------------------------------------------------------------------- the two tests
def kaggle_services(series, us_end):
    out = {}
    for s in series:
        if s["market"] != "US":
            continue
        rows = M.training_rows(s["events"], us_end)
        if rows:
            out[s["id"]] = dict(X=[r[1] for r in rows], y=[r[2] for r in rows], series=s, dates=[r[0] for r in rows])
    return out


def test_within_kaggle(series, services, us_end):
    rows_surv = {sid: E.snapshot_rows(sv["series"], series, "kaggle", us_end) for sid, sv in services.items()}
    result = {}
    for kind in KINDS:
        rows_ml, thresholds = {}, {}
        for sid, sv in services.items():
            train = {k: v for k, v in services.items() if k != sid}
            predict, th, _ = make_predictor(kind, train)
            rows_ml[sid] = with_probabilities(rows_surv[sid], sv["series"]["events"], predict)
            thresholds[sid] = th
        result[kind] = score(rows_ml, thresholds)
    result["survival_model"] = E.evaluate(series, "US", "kaggle", us_end)
    return result


def test_transfer_to_india(series, services, end):
    targets = [s for s in series if s["market"] == "IN"]
    rows_surv = {s["id"]: E.snapshot_rows(s, series, "combined", end) for s in targets}
    rows_surv = {k: v for k, v in rows_surv.items() if v}
    result = {}
    for kind in KINDS:
        rows_ml, thresholds, used = {}, {}, {}
        for s in targets:
            if s["id"] not in rows_surv:
                continue
            train = {k: v for k, v in services.items() if v["series"]["family"] != s["family"]}   # no twin of the same company
            predict, th, C = make_predictor(kind, train)
            rows_ml[s["id"]] = with_probabilities(rows_surv[s["id"]], s["events"], predict)
            thresholds[s["id"]] = th
            used[s["id"].split(":", 1)[1]] = dict(C=C, trained_on_services=len(train))
        result[kind] = score(rows_ml, thresholds)
        result[kind]["fit_per_vendor"] = used
    result["survival_model_P2"] = E.evaluate(series, "IN", "combined", end)
    return result


# ----------------------------------------------------------------------------- the deployed model
def select_feature_set(services):
    """The feature set with the lowest leave-one-service-out log-loss on Kaggle (fixed rule, India not involved)."""
    table = {}
    for name in M.FEATURE_SETS:
        C, th, loss, by_c = tune_logistic(services, name)
        table[name] = dict(C=C, threshold=th, loso_logloss=round(loss, 4), logloss_by_C=by_c)
    best = min(table, key=lambda n: table[n]["loso_logloss"])
    return best, table


def train_final(services, us_end):
    best, table = select_feature_set(services)
    X, y = stack(services)
    spec = fit_logistic(X, y, table[best]["C"], best)
    spec.update(threshold=table[best]["threshold"], trained_on="Kaggle: Streaming Service Price History (U.S.), 10 services",
                n_train=int(len(y)), n_positive=int(y.sum()), base_rate=round(float(np.mean(y)), 3),
                services=sorted(s.split(":", 1)[1] for s in services), data_end=us_end.isoformat(),
                horizon_months=M.HORIZON, selection=table, constant_loso_logloss=round(constant_logloss(services), 4),
                generated_on=date.today().isoformat())
    M.MODEL_PATH.parent.mkdir(exist_ok=True)
    M.MODEL_PATH.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return spec


# ----------------------------------------------------------------------------- report
def row_line(name, m):
    ci = m["bootstrap_95ci"]
    a = m["alerts"]
    return (f"| {name} | {m['precision']} | {m['recall']} | {m['f1']} ({ci['f1'][0]} to {ci['f1'][1]}) | "
            f"{m['pr_auc']} | {m['brier_skill_score']} ({ci['brier_skill_score'][0]} to {ci['brier_skill_score'][1]}) | "
            f"{a['n']} | {a['false_share']} |")


def to_markdown(r):
    head = "| Model | precision | recall | F1 (95% interval) | PR-AUC | Brier skill (95% interval) | alerts | false share |\n|---|---|---|---|---|---|---|---|"
    m = r["model"]
    lines = ["# PriceWatch: machine-learning model trained on the Kaggle dataset", "",
             f"Generated {r['generated_on']} | horizon {r['horizon_months']} months | Kaggle data end {r['kaggle_data_end']}", ""]
    lines += [f"- {a}" for a in r["notes"]]
    lines += ["", "## Choosing the deployed feature set (Kaggle only)", "",
              f"Leave-one-service-out log-loss on Kaggle (lower is better). Always guessing the base rate: {m['constant_loso_logloss']}.", "",
              "| Feature set | features | best C | LOSO log-loss |", "|---|---|---|---|"]
    for name, t in m["selection"].items():
        lines.append(f"| {name} | {len(M.FEATURE_SETS[name])} | {t['C']} | {t['loso_logloss']} |")
    lines += ["", f"Deployed: **{m['feature_set']}** (C = {m['C']}, alert threshold {m['threshold']}); {m['n_train']} training snapshots, "
              f"{m['n_positive']} followed by an increase (base rate {m['base_rate']}).", "",
              "| Feature | standardised coefficient |", "|---|---|"]
    for n, c in sorted(zip(m["features"], m["coef"]), key=lambda t: -abs(t[1])):
        lines.append(f"| {M.FEATURES[n][0]} | {c:+.3f} |")
    lines += ["", f"Intercept {m['intercept']:+.3f} (typical snapshot: {1 / (1 + np.exp(-m['intercept'])):.1%}).", ""]
    for key, title, surv in (("within_kaggle", "A. Within Kaggle: leave one service out", "survival_model"),
                             ("transfer_to_india", "B. Kaggle to India: trained on Kaggle only, tested on the 7 Indian vendors", "survival_model_P2")):
        t = r[key]
        first = t["logistic_full"]
        lines += [f"## {title}", "", f"{first['n_snapshots']} snapshots, base rate {first['base_rate']}.", "", head]
        lines += [row_line(KIND_LABEL[k], t[k]) for k in KINDS]
        lines += [row_line(KIND_LABEL["survival_model"], t[surv]), ""]
        b = t[surv]["baselines"]
        lines += [f"Simple rules on the same snapshots: B1 F1 {b['B1_category_rule']['f1']}, B2 F1 {b['B2_vendor_rule']['f1']}; "
                  f"always guessing the base rate gives Brier {b['B3_base_rate']['brier']}.", "",
                  f"Calibration of the deployed type ({m['feature_set']}): are the percentages honest?", "",
                  "| predicted | snapshots | mean predicted | really followed by a hike |", "|---|---|---|---|"]
        lines += [f"| {c['bin']} | {c['n']} | {c['mean_predicted']} | {c['observed_rate']} |" for c in t["logistic_" + m["feature_set"]]["calibration"]]
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    _need_sklearn()
    series, kaggle_loaded = E.load_series()
    if not kaggle_loaded:
        sys.exit("The Kaggle file is not loaded: save it as backend/data/kaggle_streaming_prices.csv first.")
    us_end = datasets.kaggle_last_date(config.KAGGLE_CSV)
    end = date.fromisoformat(config.TODAY_OVERRIDE) if config.TODAY_OVERRIDE else date.today()
    services = kaggle_services(series, us_end)
    spec = train_final(services, us_end)
    print(f"Trained on {spec['n_train']} Kaggle snapshots from {len(services)} services; feature set '{spec['feature_set']}' -> {M.MODEL_PATH}")
    if "--train-only" in sys.argv:
        return
    result = dict(generated_on=date.today().isoformat(), horizon_months=M.HORIZON, kaggle_data_end=us_end.isoformat(),
                  model=spec, notes=[
                      "Training uses only the Kaggle file. Test A leaves one U.S. service out; test B predicts the Indian vendors, which the model never saw.",
                      "C and the alert threshold are chosen by an inner leave-one-service-out loop on the training services only.",
                      "The deployed feature set is the one with the lowest leave-one-service-out log-loss on Kaggle; its test-A scores are therefore slightly optimistic. Test B does not take part in the choice.",
                      "Inputs outside the range seen in training are clipped to that range, so the model never extrapolates.",
                      "A U.S. service of the same company as an Indian vendor is left out of that vendor's training set.",
                      "Snapshots whose 12-month window reaches past the end of the Kaggle file are not used.",
                      "A classifier gives no predicted date, so date error and interval coverage are not reported for it.",
                      "Very few price increases: all numbers have wide confidence intervals."])
    result["within_kaggle"] = test_within_kaggle(series, services, us_end)
    result["transfer_to_india"] = test_transfer_to_india(series, services, end)
    config.RESULTS_DIR.mkdir(exist_ok=True)
    (config.RESULTS_DIR / "ml_evaluation.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    (config.RESULTS_DIR / "ml_evaluation.md").write_text(to_markdown(result), encoding="utf-8")
    print(to_markdown(result))
    print(f"Saved to {config.RESULTS_DIR / 'ml_evaluation.json'} and ml_evaluation.md")


if __name__ == "__main__":
    main()
