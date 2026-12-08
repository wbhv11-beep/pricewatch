import math
from datetime import date

from app import db, forecast as F


def test_risk_score_matches_report_worked_example():
    # Report Section 12.2.6: n=1 interval of 60 months, prior median 54 months, sigma_c 0.35, k=2
    mu, sigma = F.fit_parameters([60.0], (math.log(54), 0.35))
    assert abs(mu - 4.024) < 0.001 and sigma == 0.35
    R, Se, overdue = F.risk_scores(mu, sigma, 54)
    assert abs(R[12] - 0.41) < 0.01 and abs(R[6] - 0.22) < 0.01 and not overdue
    R48, Se48, _ = F.risk_scores(mu, sigma, 48)
    assert abs(R48[12] - 0.37) < 0.01
    assert abs(F.predicted_months(mu, sigma, Se48, 0.5) - 65.0) < 0.5


def test_overdue_flag():
    R, Se, overdue = F.risk_scores(math.log(10), 0.25, 60)
    assert overdue and R[12] == 0.90


def test_risk_increases_with_elapsed_time():
    mu, sigma = F.fit_parameters([50.0], F.DEFAULT_PRIOR)
    r = [F.risk_scores(mu, sigma, e)[0][12] for e in (20, 40, 60)]
    assert r[0] < r[1] < r[2]


def test_market_dataset_loaded():
    db.init_db()
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM market_events").fetchone()[0] >= 30
    assert conn.execute("SELECT event_date FROM market_events WHERE event_group='AP-2017'").fetchone()[0].isoformat() == "2017-07-01"
    conn.close()
