"""Tests of the model trained on the Kaggle dataset: features, labels, no look-ahead, exact explanation, saved-file round trip."""
import json
import math
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import ml_model as M
from app.main import app


def ev(d, new, old=None, kind="increase"):
    return dict(event_date=d, old_price=old, new_price=new, event_type=kind)


HISTORY = [ev(date(2015, 1, 1), 100, None, "launch"), ev(date(2017, 1, 1), 120, 100), ev(date(2019, 7, 1), 150, 120),
           ev(date(2021, 1, 1), 160, 150)]


def spec(names, **extra):
    n = len(names)
    base = dict(features=names, mean=[1.0] * n, scale=[2.0] * n, coef=[0.5, -0.25, 0.75, 0.1][:n], intercept=-1.2,
                lo=[0.0] * n, hi=[5.0] * n, threshold=0.3, trained_on="test", n_train=100, services=["a", "b"],
                feature_set="custom", data_end="2024-01-15")
    base.update(extra)
    return base


# ---------------------------------------------------------------- features
def test_features_use_only_the_past():
    d = date(2020, 1, 1)
    before = M.features(HISTORY, d)
    # a price increase that happens AFTER d, and a later one, must not change anything computed at d
    after = M.features(HISTORY + [ev(date(2020, 6, 1), 999, 160), ev(date(2022, 1, 1), 1999, 999)], d)
    assert before == after
    assert M.features(HISTORY, date(2014, 1, 1)) is None          # no price known yet


def test_feature_values_on_a_known_history():
    x = dict(zip(M.FEATURE_NAMES, M.features(HISTORY, date(2020, 1, 1))))
    assert x["n_increases"] == 2 and x["has_gap"] == 1.0
    assert abs(x["months_since_change"] - (date(2020, 1, 1) - date(2019, 7, 1)).days / M.DAYS_PER_MONTH) < 1e-9
    assert x["mean_gap_months"] == pytest.approx(((date(2017, 1, 1) - date(2015, 1, 1)).days + (date(2019, 7, 1) - date(2017, 1, 1)).days)
                                                 / 2 / M.DAYS_PER_MONTH)
    assert x["last_increase_pct"] == pytest.approx(150 / 120 - 1)
    assert x["overdue_ratio"] <= 3.0
    assert x["age_months"] == pytest.approx((date(2020, 1, 1) - date(2015, 1, 1)).days / M.DAYS_PER_MONTH)
    # a service with no increase yet: no measurable gap, so the gap-based features are 0
    y = dict(zip(M.FEATURE_NAMES, M.features(HISTORY[:1], date(2016, 1, 1))))
    assert y["has_gap"] == 0.0 and y["overdue_ratio"] == 0.0 and y["n_increases"] == 0.0


def test_training_rows_labels_and_censoring():
    end = date(2021, 12, 31)
    rows = M.training_rows(HISTORY, end)
    assert rows and rows[0][0] == date(2015, 7, 1)                   # first snapshot 6 months after the first price
    assert all(M.add_months(d, 12) <= end for d, _, _ in rows)       # no snapshot whose window passes the end of the data
    labels = {d: y for d, _, y in rows}
    assert labels[date(2016, 2, 1)] == 1                             # increase on 2017-01-01 is within 12 months
    assert labels[date(2015, 7, 1)] == 0
    assert labels[date(2018, 7, 1)] == 1                             # 2019-07-01 is within 12 months
    # the same series cut short loses its last snapshots instead of labelling them 'no increase'
    short = M.training_rows(HISTORY, date(2019, 1, 1))
    assert len(short) < len(rows) and max(d for d, _, _ in short) <= date(2018, 1, 1)


# ---------------------------------------------------------------- the model and its explanation
def test_explanation_is_exact_and_clipping_works():
    for names in (M.FEATURE_SETS["ratio"], M.FEATURE_SETS["scale_free"], ["months_since_change", "n_increases", "mean_gap_months"]):
        model = M.LogisticModel(spec(names))
        x = [2.0, 1.0, 1.0, 3.0, 1.0, 1.5, 0.2, 40.0]
        exp = model.explain(x)
        assert exp["logit"] == pytest.approx(exp["intercept"] + sum(c["logit_effect"] for c in exp["contributions"]), abs=1e-5)
        assert exp["risk"] == pytest.approx(1 / (1 + math.exp(-exp["logit"])))
        assert exp["risk"] == pytest.approx(model.predict(x))
        assert 0 < exp["typical_risk"] < 1
        # sorted by size of the push
        sizes = [abs(c["logit_effect"]) for c in exp["contributions"]]
        assert sizes == sorted(sizes, reverse=True)
    model = M.LogisticModel(spec(["overdue_ratio", "has_gap"]))
    inside = [0, 0, 0, 0, 1.0, 5.0, 0, 0]
    outside = [0, 0, 0, 0, 1.0, 500.0, 0, 0]                          # far beyond the training range (hi = 5)
    assert model.predict(inside) == model.predict(outside)
    flagged = model.explain(outside)["contributions"]
    assert any(c["clipped"] for c in flagged) and not any(c["clipped"] for c in model.explain(inside)["contributions"])


def test_saved_file_round_trip(tmp_path):
    s = spec(M.FEATURE_SETS["scale_free"])
    p = tmp_path / "m.json"
    p.write_text(json.dumps(s), encoding="utf-8")
    a, b = M.LogisticModel(s), M.load_model(p)
    for x in (M.features(HISTORY, date(2020, 1, 1)), M.features(HISTORY, date(2016, 5, 1))):
        assert a.predict(x) == pytest.approx(b.predict(x))
    out = M.risk_for_events(HISTORY, date(2020, 1, 1), p)
    assert out["trained_on"] == "test" and out["n_train"] == 100 and out["n_services"] == 2
    assert M.risk_for_events(HISTORY, date(2020, 1, 1), tmp_path / "missing.json") is None
    assert M.risk_for_events(HISTORY, date(2010, 1, 1), p) is None     # no price known yet


def test_deployed_model_file_is_valid():
    path = M.MODEL_PATH
    if not path.exists():
        pytest.skip("models/kaggle_logreg.json has not been created yet (python -m evaluation.run_ml_evaluation --train-only)")
    s = json.loads(path.read_text(encoding="utf-8"))
    assert set(s["features"]) <= set(M.FEATURE_NAMES)
    assert len(s["coef"]) == len(s["mean"]) == len(s["scale"]) == len(s["lo"]) == len(s["hi"]) == len(s["features"])
    assert all(v > 0 for v in s["scale"]) and 0 < s["threshold"] < 1
    assert "Kaggle" in s["trained_on"] and s["n_train"] > 100


# ---------------------------------------------------------------- training script
def test_fit_logistic_matches_scikit_learn():
    pytest.importorskip("sklearn")
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from evaluation import run_ml_evaluation as R
    rng = np.random.default_rng(0)
    X = rng.uniform(0, 5, size=(200, len(M.FEATURE_NAMES)))
    y = (X[:, 5] + rng.normal(0, 1, 200) > 3).astype(int)
    saved = R.fit_logistic(X, y, 0.1, "scale_free")
    model = M.LogisticModel(dict(saved))
    idx = [M.FEATURE_NAMES.index(n) for n in saved["features"]]
    sc = StandardScaler().fit(X[:, idx])
    ref = LogisticRegression(C=0.1, max_iter=2000).fit(sc.transform(X[:, idx]), y)
    expected = ref.predict_proba(sc.transform(X[:, idx]))[:, 1]
    got = np.array([model.predict(list(r)) for r in X])
    assert np.allclose(got, expected, atol=1e-6)                       # inference without scikit-learn = scikit-learn


def test_training_pipeline_on_synthetic_kaggle_file(tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    from evaluation import run_ml_evaluation as R
    from evaluation import run_evaluation as E
    from app import config, datasets
    from test_explain_kaggle import _write_fake_kaggle
    p = tmp_path / "k.csv"
    _write_fake_kaggle(p)
    monkeypatch.setattr(config, "KAGGLE_CSV", p)
    monkeypatch.setattr(M, "MODEL_PATH", tmp_path / "model.json")
    series, loaded = E.load_series()
    assert loaded
    end = datasets.kaggle_last_date(p)
    services = R.kaggle_services(series, end)
    assert len(services) >= 3 and all(sv["X"] and len(sv["X"]) == len(sv["y"]) for sv in services.values())
    spec_ = R.train_final(services, end)
    assert (tmp_path / "model.json").exists()
    assert spec_["feature_set"] in M.FEATURE_SETS and spec_["n_train"] == sum(len(sv["y"]) for sv in services.values())
    saved = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    assert saved["data_end"] == end.isoformat() and sorted(saved["services"]) == sorted(i.split(":", 1)[1] for i in services)
    # no snapshot may look past the end of the Kaggle file
    for sv in services.values():
        assert all(M.add_months(d, 12) <= end for d in sv["dates"])


# ---------------------------------------------------------------- in the app
def test_explain_endpoint_has_second_opinion_that_adds_up(tmp_path, monkeypatch):
    p = tmp_path / "model.json"
    p.write_text(json.dumps(spec(M.FEATURE_SETS["scale_free"], threshold=0.25)), encoding="utf-8")
    monkeypatch.setattr(M, "MODEL_PATH", p)
    with TestClient(app) as c:
        c.post("/api/demo/start")
        subs = c.get("/api/dashboard").json()["subscriptions"]
        assert subs
        for s in subs:
            x = c.get(f"/api/subscriptions/{s['plan_id']}/explain").json()
            ml = x["ml"]
            assert ml is not None, s["vendor"]
            steps = ml["steps"]
            assert steps[0]["kind"] == "start" and abs(sum(st["value"] for st in steps) - ml["total"]) < 2e-3
            assert abs(ml["total"] - ml["risk"]) < 1e-9 and 0 <= ml["risk"] <= 1
            assert ml["alert"] == (ml["risk"] >= 0.25)
            assert ml["versus_survival"] in ("similar", "higher", "lower")
            assert x["forecast"]["r12"] == s["r12"] or abs(x["forecast"]["r12"] - s["r12"]) < 2e-3   # headline risk is still the survival model
            json.dumps(x)
    # without a model file the drawer simply has no second opinion
    monkeypatch.setattr(M, "MODEL_PATH", tmp_path / "gone.json")
    with TestClient(app) as c:
        c.post("/api/demo/start")
        pid = c.get("/api/dashboard").json()["subscriptions"][0]["plan_id"]
        assert c.get(f"/api/subscriptions/{pid}/explain").json()["ml"] is None


def test_full_ml_evaluation_runs_end_to_end(tmp_path, monkeypatch):
    """Smoke test of the whole script on the synthetic stand-in file: both tests, all models, the JSON and the report text."""
    pytest.importorskip("sklearn")
    from evaluation import run_ml_evaluation as R
    from evaluation import run_evaluation as E
    from app import config
    from test_explain_kaggle import _write_fake_kaggle
    p = tmp_path / "k.csv"
    _write_fake_kaggle(p)
    monkeypatch.setattr(config, "KAGGLE_CSV", p)
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(M, "MODEL_PATH", tmp_path / "models" / "m.json")
    monkeypatch.setattr(E, "N_BOOT", 5)
    monkeypatch.setattr("sys.argv", ["run_ml_evaluation"])
    R.main()
    out = json.loads((tmp_path / "results" / "ml_evaluation.json").read_text(encoding="utf-8"))
    assert set(R.KINDS) <= set(out["within_kaggle"]) and set(R.KINDS) <= set(out["transfer_to_india"])
    assert "survival_model" in out["within_kaggle"] and "survival_model_P2" in out["transfer_to_india"]
    for kind in R.KINDS:
        m = out["transfer_to_india"][kind]
        assert m["n_vendors"] >= 2 and 0 <= m["precision"] <= 1 and 0 <= m["recall"] <= 1
        assert m["timing"]["n"] == 0                                   # a classifier gives no date, so no timing numbers
    assert (tmp_path / "models" / "m.json").exists()
    assert "Choosing the deployed feature set" in (tmp_path / "results" / "ml_evaluation.md").read_text(encoding="utf-8")


def test_reliability_looks_up_the_matching_calibration_bin(tmp_path):
    bins = [dict(bin="10% to 20%", lo=0.1, hi=0.2, n=300, mean_predicted=0.17, observed_rate=0.12),
            dict(bin="50% to 100%", lo=0.5, hi=1.0, n=79, mean_predicted=0.75, observed_rate=0.15),
            dict(bin="20% to 30%", lo=0.2, hi=0.3, n=4, mean_predicted=0.25, observed_rate=0.0)]
    p = tmp_path / "ml_evaluation.json"
    p.write_text(json.dumps(dict(model=dict(feature_set="ratio"), transfer_to_india=dict(logistic_ratio=dict(calibration=bins)))), encoding="utf-8")
    assert M.reliability(0.83, "ratio", p)["observed_rate"] == 0.15
    assert M.reliability(0.15, "ratio", p)["n"] == 300
    assert M.reliability(0.25, "ratio", p) is None                      # fewer than 10 cases: not reported
    assert M.reliability(0.83, "full", p) is None                       # test was run for a different model than the one deployed
    assert M.reliability(0.83, "ratio", tmp_path / "none.json") is None
