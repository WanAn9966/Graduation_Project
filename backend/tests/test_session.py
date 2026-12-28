"""Session expiry, configuration and the service-only authority to adjust marks."""

import secrets
import time

import pytest
from fastapi import HTTPException
from itsdangerous import TimestampSigner
from sqlalchemy import text


@pytest.mark.postgres
def test_adjust_requires_assigned_teacher_and_grant(db):
    from app.api.session import Actor
    from app.api.works import require_work

    def actor(user):
        row = db.execute(text("""
            SELECT user_id,class_id,role,student_code,can_adjust,session_version
            FROM member WHERE user_id=:user AND enabled
        """), {"user": user}).mappings().one()
        return Actor(**row)

    assert require_work(actor("T01"), "W01", "adjust", db=db).work_id == "W01"
    assert require_work(actor("T02"), "W02", "review", db=db).work_id == "W02"
    for user, work, action, code in [
        ("T02", "W02", "adjust", 403), ("T03", "W01", "review", 404),
        ("U01", "W01", "review", 403), ("U01", "W01", "adjust", 403),
        ("T01", "W02", "adjust", 404), ("T01", "W01", "unknown", 403),
    ]:
        with pytest.raises(HTTPException) as exc:
            require_work(actor(user), work, action, db=db)
        assert exc.value.status_code == code


@pytest.mark.postgres
def test_session_expiry(t01, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: now + 3601)
    assert t01.get("/api/works").status_code == 401


@pytest.mark.postgres
def test_untrusted_cookie_and_cross_session_token(t01, s01):
    url = "/api/session"
    headers = {"Origin": "https://testserver", "X-CSRF-Token": s01.get(url).json()["csrf_token"]}
    assert t01.delete(url, headers=headers).status_code == 403
    assert t01.get("/api/works").status_code == 200
    saved = t01.cookies["zhixu_session"]
    t01.cookies.clear()
    t01.cookies.set("zhixu_session", "x" + saved)
    assert t01.get("/api/works").status_code == 401


@pytest.mark.postgres
def test_grant_change_invalidates_even_without_intermediate_request(db, t01):
    db.execute(text("UPDATE member SET can_adjust = false WHERE user_id='T01'"))
    db.execute(text("UPDATE member SET can_adjust = true WHERE user_id='T01'"))
    assert t01.get("/api/works").status_code == 401


def test_fail_closed_on_invalid_runtime_settings(monkeypatch, account_hashes):
    from app.api.session import Auth
    from app.db.base import configured_engine

    monkeypatch.setenv("ZHIXU_DATABASE_URL", "sqlite://")
    with pytest.raises(ValueError):
        configured_engine()
    for changes in ({"secret": ""}, {"accounts": {}}, {"accounts": {"T01": "not-a-hash"}},
                    {"origin": "http://school.example"}, {"max_age": 0}):
        params = dict(origin="https://testserver", secret=secrets.token_urlsafe(32), accounts=account_hashes)
        with pytest.raises(ValueError):
            Auth(**(params | changes))


@pytest.mark.postgres
def test_mounted_api_does_not_echo_invalid_credentials(app):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    site = FastAPI()
    site.mount("/school", app)
    with TestClient(site, base_url="https://testserver") as browser:
        token = browser.get("/school/api/session").json()["csrf_token"]
        secret = secrets.token_urlsafe(32)
        r = browser.post("/school/api/session",
                         headers={"Origin": "https://testserver", "X-CSRF-Token": token},
                         json={"user_id": "T01", "password": [secret]})
        assert r.status_code == 422
        assert secret not in r.text


@pytest.mark.postgres
def test_active_session_requires_logout_before_another_login(t01, accounts):
    token = t01.get("/api/session").json()["csrf_token"]
    r = t01.post("/api/session",
                 headers={"Origin": "https://testserver", "X-CSRF-Token": token},
                 json={"user_id": "U01", "password": accounts["U01"]})
    assert r.status_code == 409
    assert t01.get("/api/session").json()["user_id"] == "T01"


@pytest.mark.postgres
def test_revoked_member_between_authentication_and_work_query(db_engine):
    from app.api.session import Actor
    from app.api.works import require_work

    with db_engine.begin() as writer:
        writer.execute(text("""
            INSERT INTO member (user_id, class_id, role) VALUES ('T-race','C-race','teacher')
        """))
        writer.execute(text("""
            INSERT INTO assignment (work_id, class_id, teacher_id, course_code, title)
            VALUES ('W-race','C-race','T-race','STAT','校验')
        """))
    try:
        with db_engine.connect() as reader:
            actor = Actor(**reader.execute(text("""
                SELECT user_id, class_id, role, student_code, can_adjust, session_version
                FROM member WHERE user_id='T-race'
            """)).mappings().one())
            assert require_work(actor, "W-race", "read", db=reader).work_id == "W-race"
            with db_engine.begin() as writer:
                writer.execute(text("UPDATE member SET enabled=false WHERE user_id='T-race'"))
            with pytest.raises(HTTPException) as exc:
                require_work(actor, "W-race", "read", db=reader)
            assert exc.value.status_code == 404
    finally:
        with db_engine.begin() as writer:
            writer.execute(text("DELETE FROM assignment WHERE work_id='W-race'"))
            writer.execute(text("DELETE FROM member WHERE user_id='T-race'"))


@pytest.mark.postgres
def test_expired_session_logout_requires_login(t01, monkeypatch):
    url = "/api/session"
    token = t01.get(url).json()["csrf_token"]
    now = int(time.time())
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: now + 3601)
    result = t01.delete(url, headers={"Origin": "https://testserver", "X-CSRF-Token": token})
    assert result.status_code == 401


def test_account_settings_reject_an_id_the_login_form_cannot_use(account_hashes):
    from app.api.session import Auth

    with pytest.raises(ValueError):
        Auth("https://testserver", secrets.token_urlsafe(32), {"Test Teacher": account_hashes["T01"]})
