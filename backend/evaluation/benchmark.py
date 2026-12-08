"""Performance benchmark: python -m evaluation.benchmark  (needs DATABASE_URL, writes results/benchmark.json)."""
import glob
import json
import statistics
import time

from fastapi.testclient import TestClient

from app import config, db, explain, forecast
from app.email_parser import parse_email
from app.main import app


def timeit(fn, n):
    xs = []
    for _ in range(n):
        t = time.perf_counter(); fn(); xs.append((time.perf_counter() - t) * 1000)
    xs.sort()
    return {"median_ms": round(statistics.median(xs), 2), "p95_ms": round(xs[max(0, int(len(xs) * .95) - 1)], 2), "runs": n}


def main():
    out = {}
    raws = [open(f, encoding="utf-8").read() for f in sorted(glob.glob(str(config.SAMPLE_EMAIL_DIR / "*.txt")))]
    t = time.perf_counter(); n = 0
    for _ in range(300):
        for r in raws:
            parse_email(r); n += 1
    out["parser_emails_per_second"] = round(n / (time.perf_counter() - t))
    with TestClient(app) as c:
        c.post("/api/demo/start")
        out["dashboard_7_subscriptions"] = timeit(lambda: c.get("/api/dashboard"), 30)
        d = c.get("/api/dashboard").json()
        pid = d["subscriptions"][0]["plan_id"]
        out["explain_one_subscription"] = timeit(lambda: c.get(f"/api/subscriptions/{pid}/explain"), 30)
        conn = db.connect()
        uid = conn.execute("SELECT id FROM users WHERE is_demo ORDER BY id DESC LIMIT 1").fetchone()["id"]
        out["forecast_all_subscriptions"] = timeit(lambda: forecast.run_all(conn, uid, db.today()), 10)
        out["subscriptions_in_demo"] = len(d["subscriptions"])
        conn.close()
    json.dump(out, open(config.RESULTS_DIR / "benchmark.json", "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
