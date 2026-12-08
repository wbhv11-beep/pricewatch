"""ml_model.py - the machine-learning model that is TRAINED ON THE KAGGLE DATASET.

Question it answers (same as the survival model): "will this service raise its price within the next 12 months?"

How it is built
  * Training data  = monthly snapshots of every service in the Kaggle "Streaming Service Price History" file.
                     A snapshot at month d uses only price changes up to d; its label is 1 if a price increase happened in
                     the following 12 months. Snapshots whose 12 months reach past the last row of the file are dropped,
                     because the file says nothing about those months.
  * Model          = logistic regression on a few easy-to-read features (see FEATURES). Its output is a probability.
  * Explanation    = the logit is a plain sum, so each feature's push up or down is exact (no approximation needed).
  * Deployment     = the trained numbers are saved in models/kaggle_logreg.json. This file only needs numpy, so the web
                     app does not need scikit-learn (scikit-learn is used only for training, in evaluation/run_ml_evaluation.py).
"""
import json
import math
from datetime import date
from pathlib import Path

from . import config, history

HORIZON = 12
DAYS_PER_MONTH = 30.4375
MODEL_PATH = Path(config.BASE_DIR) / "models" / "kaggle_logreg.json"

# name -> (label shown to people, what it means)
FEATURES = {
    "months_since_change": ("Months since the last price change", "Time since the last increase (or since the first known price)."),
    "log_months_since_change": ("Log of months since the last change", "Lets the effect of waiting bend instead of being a straight line."),
    "n_increases": ("Price increases so far", "How many increases are already in the history."),
    "mean_gap_months": ("Average gap between increases", "Typical wait between this service's past increases (0 if it has had none)."),
    "has_gap": ("Has a measured gap", "1 if the service has at least two price points, so a gap could be measured."),
    "overdue_ratio": ("Waiting time / average gap", "How far the current wait is into the usual gap (capped at 3; 0 if unknown)."),
    "last_increase_pct": ("Size of the last increase", "Percentage of the last increase (0 if none)."),
    "age_months": ("Months of history", "Time since the first price in the history."),
}
FEATURE_NAMES = list(FEATURES)
# Three feature sets are compared. "scale_free" and "ratio" use only quantities that do not depend on how long a
# market's typical gap is or how big its price steps are, so they should travel better from the U.S. to India.
FEATURE_SETS = {
    "full": FEATURE_NAMES,
    "scale_free": ["overdue_ratio", "n_increases", "has_gap", "last_increase_pct"],
    "ratio": ["overdue_ratio", "has_gap"],
}


# ---------------------------------------------------------------- features
def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, min(d.day, 28))


def features(events, d):
    """Feature vector (list of floats, order = FEATURE_NAMES) from the history up to date d, or None if no price is known."""
    past = [e for e in events if e["event_date"] <= d]
    if not past:
        return None
    xs, last_time, hikes = history.intervals_from_events(events, d)
    e = max((d - last_time).days / DAYS_PER_MONTH, 0.0)
    mean_gap = sum(xs) / len(xs) if xs else 0.0
    last = hikes[-1] if hikes else None
    pct = (last["new_price"] / last["old_price"] - 1.0) if last and last.get("old_price") else 0.0
    return [e, math.log1p(e), float(len(hikes)), mean_gap, 1.0 if xs else 0.0,
            min(e / mean_gap, 3.0) if xs and mean_gap > 0 else 0.0, pct, (d - past[0]["event_date"]).days / DAYS_PER_MONTH]


def training_rows(events, end, horizon=HORIZON, first_offset=6):
    """[(date, feature vector, label)] - one row per month, as in the accuracy test. `end` = last date the data cover."""
    if not events:
        return []
    rows = []
    d = add_months(events[0]["event_date"], first_offset)
    hikes = [e["event_date"] for e in events if e["event_type"] in history.HIKES]
    while add_months(d, horizon) <= end:
        x = features(events, d)
        if x is not None:
            horizon_end = add_months(d, horizon)
            rows.append((d, x, int(any(d < h <= horizon_end for h in hikes))))
        d = add_months(d, 1)
    return rows


# ---------------------------------------------------------------- the trained model (inference only)
def _sigmoid(z):
    return 1.0 / (1.0 + math.exp(-max(min(z, 35.0), -35.0)))


class LogisticModel:
    """Standardise each feature, then logit = intercept + sum(coef * z). Built from the saved JSON file."""

    def __init__(self, spec):
        self.spec = spec
        self.names = spec["features"]
        self.idx = [FEATURE_NAMES.index(n) for n in self.names]          # the model may use only some of the features
        self.mean, self.scale = spec["mean"], spec["scale"]
        self.coef, self.intercept = spec["coef"], spec["intercept"]
        self.threshold = spec.get("threshold", 0.40)
        # Range of every feature in the training data: inputs outside it are clipped to it, so the model never
        # extrapolates (e.g. a +100% price jump, when the Kaggle services never raised a price by more than 40%).
        self.lo, self.hi = spec.get("lo"), spec.get("hi")

    def select(self, x):
        return [x[i] for i in self.idx]

    def used(self, x):
        v = self.select(x)
        if self.lo is None:
            return v
        return [min(max(a, lo), hi) for a, lo, hi in zip(v, self.lo, self.hi)]

    def parts(self, x):
        """Each feature's contribution to the logit (exact)."""
        return [c * (v - m) / s for c, v, m, s in zip(self.coef, self.used(x), self.mean, self.scale)]

    def logit(self, x):
        return self.intercept + sum(self.parts(x))

    def predict(self, x):
        return _sigmoid(self.logit(x))

    def explain(self, x):
        """Probability, the typical-snapshot starting point, and the contribution of every feature (largest first)."""
        parts = self.parts(x)
        total = self.intercept + sum(parts)
        used = self.used(x)
        rows = [dict(feature=n, label=FEATURES[n][0], meaning=FEATURES[n][1], value=round(v, 3), logit_effect=round(p, 6),
                     clipped=abs(u - v) > 1e-9, used_value=round(u, 3))
                for n, v, u, p in zip(self.names, self.select(x), used, parts)]
        rows.sort(key=lambda r: -abs(r["logit_effect"]))
        return dict(risk=_sigmoid(total), typical_risk=_sigmoid(self.intercept), logit=total, intercept=self.intercept,
                    contributions=rows, threshold=self.threshold)


_cache = {}


def load_model(path=None):
    """The deployed model, or None if models/kaggle_logreg.json does not exist yet."""
    path = Path(path or MODEL_PATH)
    key = (str(path), path.stat().st_mtime if path.exists() else None)
    if key not in _cache:
        _cache.clear()
        _cache[key] = LogisticModel(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None
    return _cache[key]


def risk_for_events(events, today, path=None):
    """Explanation dictionary for one subscription's history, or None when there is no model or no price yet."""
    model = load_model(path)
    x = features(events, today) if model else None
    if model is None or x is None:
        return None
    out = model.explain(x)
    spec = model.spec
    out["trained_on"] = spec.get("trained_on", "Kaggle: Streaming Service Price History")
    out["n_train"] = spec.get("n_train")
    out["n_services"] = len(spec.get("services", []))
    out["feature_set"] = spec.get("feature_set", "full")
    out["data_end"] = spec.get("data_end")
    return out


def reliability(risk, feature_set, results_path=None):
    """How often did a prediction of this size come true in the offline Kaggle-to-India test?
    Returns {bin, n, observed_rate, mean_predicted} or None when the test has not been run or the bin is too small."""
    path = Path(results_path or config.RESULTS_DIR / "ml_evaluation.json")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["model"]["feature_set"] != feature_set:          # the test was run for a different model than the one deployed
            return None
        for b in data["transfer_to_india"]["logistic_" + feature_set]["calibration"]:
            if b.get("lo") is not None and b["lo"] <= risk < b["hi"] + 1e-9 and b["n"] >= 10:
                return dict(bin=b["bin"], n=b["n"], observed_rate=b["observed_rate"], mean_predicted=b["mean_predicted"])
    except (KeyError, ValueError, TypeError):
        return None
    return None
