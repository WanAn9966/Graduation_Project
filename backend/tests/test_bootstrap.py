import json
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.postgres


def test_empty_database_first_use(db_engine, monkeypatch, tmp_path):
    from app.bootstrap import provision
    from app.main import create_app

    accounts = tmp_path / "demo.credentials.json"
    origin = "http://127.0.0.1:8000"
    monkeypatch.setenv("ZHIXU_ORIGIN", origin)
    monkeypatch.setenv("ZHIXU_SESSION_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("ZHIXU_ACCOUNTS_FILE", str(accounts))
    monkeypatch.setenv("ZHIXU_DATABASE_URL", db_engine.url.render_as_string(hide_password=False))
    password = secrets.token_urlsafe(24)
    monkeypatch.setattr("app.bootstrap.getpass", lambda _prompt: password)

    provision(db_engine, accounts)
    stored = json.loads(accounts.read_text(encoding="utf-8"))
    assert set(stored) == {"T01", "T02", "U01", "U02", "U03"}
    assert password not in accounts.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        provision(db_engine, accounts)

    # Use the actual DB dependency in a separate connection, even for logout.
    with TestClient(create_app(), base_url=origin) as browser:
        r = browser.get("/api/session")
        assert r.status_code == 401 and "Secure" not in r.headers["set-cookie"]
        headers = {"Origin": origin, "X-CSRF-Token": r.json()["csrf_token"]}
        signed_in = browser.post("/api/session", headers=headers,
                                 json={"user_id":"T01", "password":password})
        assert signed_in.status_code == 200
        works = browser.get("/api/works")
        assert [w["work_id"] for w in works.json()] == ["W01"]
        assert works.headers["cache-control"] == "no-store"
        headers["X-CSRF-Token"] = signed_in.json()["csrf_token"]
        assert browser.delete("/api/session", headers=headers).status_code == 204
        assert browser.get("/api/works").status_code == 401
    with db_engine.begin() as db:
        assert db.scalar(text("SELECT session_version FROM member WHERE user_id='T01'")) == 2
        assert db.scalar(text("SELECT count(*) FROM snapshot")) == 0
        db.execute(text("DELETE FROM assignment WHERE work_id = 'W01'"))
        db.execute(text("DELETE FROM member WHERE user_id IN ('T01','T02','U01','U02','U03')"))
