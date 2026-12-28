"""Deployment readiness and first-use setup against disposable PostgreSQL."""

import json
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import build_app

pytestmark = pytest.mark.postgres


def test_health_checks_migrated_database_without_a_session(server):
    with TestClient(server) as user:
        response = user.get("/api/health")
        assert response.status_code == 200 and response.json() == {"status": "ready"}
        assert response.headers["cache-control"] == "no-store"
        assert "set-cookie" not in response.headers


def test_health_returns_generic_503_before_schema_exists(auth_settings):
    db = create_engine("sqlite://")
    with TestClient(build_app(db, auth_settings)) as user:
        response = user.get("/api/health")
        assert response.status_code == 503 and response.json() == {"status": "unavailable"}


def test_bootstrap_refuses_existing_accounts_before_reinitializing(db_engine, tmp_path):
    from ops.bootstrap import initialize

    accounts = tmp_path / "accounts.json"
    password_file = tmp_path / "demo-password"
    password = secrets.token_urlsafe(24)
    password_file.write_text(password + "\n", encoding="utf-8")
    initialize(db_engine, accounts, password_file=password_file)
    try:
        hashes = json.loads(accounts.read_text(encoding="utf-8"))
        assert set(hashes) == {"T01", "T02", "U01", "U02", "U03"}
        assert all(value.startswith("$argon2id$") for value in hashes.values())
        assert password not in accounts.read_text(encoding="utf-8")
        with pytest.raises(FileExistsError):
            initialize(db_engine, accounts, password_file=password_file)
        with db_engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM snapshot")) == 0
            assert db.scalar(text("SELECT count(*) FROM mark")) == 0
            assert db.scalar(text("SELECT count(*) FROM personal_report")) == 0
    finally:
        with db_engine.begin() as db:
            db.execute(text("DELETE FROM assignment WHERE work_id='W01'"))
            db.execute(text("DELETE FROM member WHERE user_id IN ('T01','T02','U01','U02','U03')"))
