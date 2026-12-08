from evaluation import run_evaluation as ev
from app import config

from test_explain_kaggle import _write_fake_kaggle


def _check(m):
    assert m["n_vendors"] >= 2 and m["n_snapshots"] > 50
    for k in ("precision", "recall", "f1", "pr_auc", "base_rate"):
        assert 0.0 <= m[k] <= 1.0
    assert m["brier"] >= 0.0
    assert m["bootstrap_95ci"]["f1"][0] <= m["bootstrap_95ci"]["f1"][1]


def test_evaluation_on_indian_data(monkeypatch, tmp_path):
    monkeypatch.setattr(ev, "N_BOOT", 20)
    monkeypatch.setattr(config, "KAGGLE_CSV", tmp_path / "none.csv")
    r = ev.run()
    assert r["kaggle_loaded"] is False
    p1 = r["prior_comparison"]["P1_india_only"]
    _check(p1)
    assert {c["id"] for c in r["success_criteria"]} == {"SC1", "SC2", "SC3", "SC4", "SC5"}
    assert "B1_category_rule" in p1["baselines"] and "B2_vendor_rule" in p1["baselines"]
    assert "Prior comparison" in ev.to_markdown(r)


def test_evaluation_with_kaggle_file_compares_three_priors(monkeypatch, tmp_path):
    p = tmp_path / "k.csv"
    _write_fake_kaggle(p)     # synthetic stand-in, same layout as the real Kaggle file
    monkeypatch.setattr(ev, "N_BOOT", 20)
    monkeypatch.setattr(config, "KAGGLE_CSV", p)
    r = ev.run()
    assert r["kaggle_loaded"] is True
    assert set(r["prior_comparison"]) == {"P1_india_only", "P2_india_plus_kaggle", "P3_kaggle_only"}
    assert r["prior_decision"]["chosen"] in r["prior_comparison"]
    assert r["development_check_us"] is None or r["development_check_us"]["n_vendors"] >= 2
