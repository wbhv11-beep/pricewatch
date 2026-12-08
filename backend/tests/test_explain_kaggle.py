import csv
import json

from fastapi.testclient import TestClient

from app import config, datasets, db
from app.main import app


def _demo(c):
    c.post("/api/demo/start")
    return c.get("/api/dashboard").json()


def test_explanation_adds_up_for_every_subscription():
    with TestClient(app) as c:
        subs = _demo(c)["subscriptions"]
        for s in subs:
            r = c.get(f"/api/subscriptions/{s['plan_id']}/explain")
            assert r.status_code == 200, s["vendor"]
            x = r.json()
            steps = x["decomposition"]["steps"]
            total = sum(st["value"] for st in steps)
            assert abs(total - x["decomposition"]["total"]) < 2e-3, (s["vendor"], total, x["decomposition"])  # start + effects = risk
            assert abs(x["decomposition"]["total"] - s["r12"]) < 2e-3
            assert x["narrative"] and x["series"] and x["risk_curve"]
            assert 0 <= x["forecast"]["r12"] <= 1
            json.dumps(x)  # fully JSON-serialisable


def test_amazon_trend_and_insights():
    with TestClient(app) as c:
        subs = _demo(c)["subscriptions"]
        pid = next(s["plan_id"] for s in subs if s["vendor"] == "Amazon Prime")
        x = c.get(f"/api/subscriptions/{pid}/explain").json()
        prices = [p["price"] for p in x["series"]]
        assert prices[:3] == [499, 999, 1499]                      # 2016 launch, 2017 hike, 2021 hike
        ins = x["insights"]
        assert ins["n_hikes"] == 2 and round(ins["total_change_pct"], 2) == 2.00   # 499 -> 1499 = +200%
        assert len(x["gaps"]) == 2 and x["gaps"][1]["months"] > 50
        assert x["us_comparison"] is None                          # no Kaggle file in the tests


def test_explain_requires_login_and_own_plan():
    with TestClient(app) as c:
        assert c.get("/api/subscriptions/1/explain").status_code == 401
        _demo(c)
        assert c.get("/api/subscriptions/999999/explain").status_code == 404


def test_walk_away_price_creates_recommendation():
    with TestClient(app) as c:
        subs = _demo(c)["subscriptions"]
        pid = next(s["plan_id"] for s in subs if s["vendor"] == "DemoFlix (fictional)")
        assert c.put(f"/api/subscriptions/{pid}/walk-away", json={"price": 220}).status_code == 200
        alerts = c.get("/api/dashboard").json()["alerts"]
        rec = [a for a in alerts if a["alert_type"] == "recommendation"]
        assert rec and "Rs 249" in rec[0]["message"] and "Rs 220" in rec[0]["message"]   # announced price 249 > limit 220
        assert c.put(f"/api/subscriptions/{pid}/walk-away", json={"price": 500}).status_code == 200
        assert not [a for a in c.get("/api/dashboard").json()["alerts"] if a["alert_type"] == "recommendation"]
        assert c.put(f"/api/subscriptions/{pid}/walk-away", json={"price": -5}).status_code == 400


def _write_fake_kaggle(path, header=("service", "date", "price")):
    """SYNTHETIC stand-in with the same layout as the Kaggle file (service, date, price). Values are invented."""
    rows = [("Netflix", "2011-01-01", 7.99), ("Netflix", "2014-05-01", 8.99), ("Netflix", "2015-10-01", 9.99),
            ("Netflix", "2017-10-01", 10.99), ("Netflix", "2019-01-01", 12.99), ("Netflix", "2019-02-01", 12.99),
            ("Hulu", "2011-01-01", 7.99), ("Hulu", "2016-03-01", 8.99), ("Hulu", "2018-05-01", 5.99),
            ("Amazon Prime Video", "2012-01-01", 7.99), ("Amazon Prime Video", "2018-01-01", 8.99),
            ("Disney+", "2019-11-01", 6.99), ("Disney+", "2021-03-01", 7.99), ("Disney+", "2022-12-01", 10.99)]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def test_kaggle_reader_turns_prices_into_events(tmp_path):
    p = tmp_path / "k.csv"
    _write_fake_kaggle(p)
    ev = datasets.read_kaggle_csv(p)
    netflix = [e for e in ev if e["vendor"] == "Netflix (U.S.)"]
    assert [e["event_type"] for e in netflix] == ["launch", "increase", "increase", "increase", "increase"]   # unchanged row ignored
    assert [e["event_type"] for e in ev if e["vendor"] == "Hulu (U.S.)"] == ["launch", "increase", "cut"]
    assert all(e["market"] == "US" and e["currency"] == "USD" for e in ev)
    assert {e["vendor"] for e in ev} == {"Netflix (U.S.)", "Hulu (U.S.)", "Amazon Prime Video (U.S.)", "Disney+ (U.S.)"}


def test_kaggle_reader_flexible_columns_and_dates(tmp_path):
    p = tmp_path / "k2.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        f.write("Streaming Service,Month,Price (USD)\nNetflix,Jan 2011,$7.99\nNetflix,May 2014,\"$8.99\"\nbad row,notadate,x\n")
    ev = datasets.read_kaggle_csv(p)
    assert len(ev) == 2 and ev[1]["old_price"] == 7.99 and ev[1]["new_price"] == 8.99
    assert ev[0]["date_precision"] == "month"


def test_kaggle_reader_clear_error_for_wrong_layout(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    try:
        datasets.read_kaggle_csv(p)
        assert False, "should have raised"
    except datasets.DatasetError as e:
        assert "service" in str(e) and "Columns found" in str(e)


def test_kaggle_file_is_loaded_and_used_by_the_model(tmp_path, monkeypatch):
    p = tmp_path / "kaggle.csv"
    _write_fake_kaggle(p)
    monkeypatch.setattr(config, "KAGGLE_CSV", p)
    with TestClient(app) as c:
        conn = db.connect()
        summary = datasets.sync_datasets(conn)
        assert summary["kaggle"]["loaded"]        # (the app already loaded it at start-up, so this run changes nothing)
        assert conn.execute("SELECT COUNT(*) FROM market_events WHERE source='kaggle'").fetchone()[0] >= 10
        assert summary["india_csv"]["unchanged"]
        subs = _demo(c)["subscriptions"]
        pid = next(s["plan_id"] for s in subs if s["vendor"] == "Amazon Prime")
        x = c.get(f"/api/subscriptions/{pid}/explain").json()
        assert x["us_comparison"]["service"] == "Amazon Prime Video (U.S.)"        # comparison chart data from Kaggle
        assert "U.S." in x["model"]["prior"] or x["model"]["prior"].startswith("default")
        info = c.get("/api/datasets").json()["datasets"]
        assert info["kaggle"]["loaded"] and info["kaggle"]["currency"] == "USD"
        # removing the file removes its events again
        monkeypatch.setattr(config, "KAGGLE_CSV", tmp_path / "missing.csv")
        datasets.sync_datasets(conn)
        assert conn.execute("SELECT COUNT(*) FROM market_events WHERE source='kaggle'").fetchone()[0] == 0
        conn.close()
