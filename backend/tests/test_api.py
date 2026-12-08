from fastapi.testclient import TestClient

from app.main import app


def test_full_demo_flow():
    with TestClient(app) as c:
        h = c.get("/api/health").json()
        assert h["status"] == "ok" and h["database"] == "ok"
        assert c.get("/api/me").json()["logged_in"] is False
        assert c.get("/api/dashboard").status_code == 401

        r = c.post("/api/demo/start")
        assert r.status_code == 200
        stats = r.json()["stats"]
        assert stats["listed"] == 12 and stats["duplicates"] == 1
        assert stats["bodies_fetched"] == 10          # 2 emails skipped at the header check, bodies never read

        d = c.get("/api/dashboard").json()
        assert d["privacy"]["audit_passed"] is True and d["privacy"]["email_text_stored"] is False
        vendors = {s["vendor"] for s in d["subscriptions"]}
        assert {"Amazon Prime", "YouTube Premium", "Spotify", "JioHotstar", "Apple Music", "DemoFlix (fictional)"} <= vendors
        assert any(a["alert_type"] == "confirmed" and "DemoFlix" in a["message"] for a in d["alerts"])
        for s in d["subscriptions"]:
            if s["has_forecast"]:
                assert 0 <= s["r3"] <= s["r6"] <= s["r12"] <= 1

        assert len(c.get("/api/market").json()) >= 30

        assert c.post("/api/disconnect").json() == {"deleted": True}
        assert c.get("/api/me").json()["logged_in"] is False


def test_google_login_without_credentials_gives_clear_message():
    with TestClient(app) as c:
        r = c.get("/api/auth/login", follow_redirects=False)
        assert r.status_code == 503 and "not configured" in r.json()["detail"]


def test_forecast_really_uses_the_public_dataset():
    """Regression test: the history of a subscription must include the public dataset, not only the user's emails."""
    from app import db, history
    with TestClient(app) as c:
        c.post("/api/demo/start")
        conn = db.connect()
        pid = conn.execute("SELECT p.id FROM plans p JOIN vendors v ON v.id=p.vendor_id WHERE v.name='Amazon Prime'").fetchone()["id"]
        events, note = history.resolve_history(conn, pid)
        assert sum(1 for e in events if e["source"] == "market") >= 3, note
        assert "public dataset" in note
        row = conn.execute("SELECT n_intervals FROM forecasts WHERE plan_id=%s", (pid,)).fetchone()
        assert row["n_intervals"] >= 2           # launch -> 2017 hike -> 2021 hike
        conn.close()


def test_dashboard_summary_and_sparklines_and_auto_demo_flag():
    with TestClient(app) as c:
        assert "auto_demo" in c.get("/api/me").json()
        c.post("/api/demo/start")
        d = c.get("/api/dashboard").json()
        assert d["summary"]["monthly_spend"] > 0
        assert sum(d["summary"]["by_band"].values()) == len(d["subscriptions"])
        assert all("spark" in s and "monthly_equivalent" in s for s in d["subscriptions"])
        assert any(len(s["spark"]) >= 2 for s in d["subscriptions"])


def test_sync_errors_are_explained_in_plain_language():
    from app.main import explain_sync_error
    assert "Enable" in explain_sync_error(Exception("Gmail API has not been used in project 123 before or it is disabled"))
    assert "Connect Gmail again" in explain_sync_error(Exception("invalid_grant: Token has been expired or revoked"))
    assert "permission" in explain_sync_error(Exception("<HttpError 403 insufficientPermissions>"))
    assert "Gmail permission" in explain_sync_error(Exception("invalid_scope: Bad Request"))
    assert "failed" in explain_sync_error(ValueError("boom"))
