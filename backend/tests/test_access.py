import json
from http.cookies import SimpleCookie

import pytest
from sqlalchemy import text


pytestmark = pytest.mark.postgres

SESSION = "/api/session"
COOKIE = "zhixu_session"
ORIGIN = "https://testserver"


def _headers(client):
    token = client.get(SESSION).json()["csrf_token"]
    return {"Origin": ORIGIN, "X-CSRF-Token": token}


def _login(client, accounts, user_id):
    body = {"user_id": user_id, "password": accounts[user_id]}
    response = client.post(SESSION, headers=_headers(client), json=body)
    assert response.status_code == 200
    return response.json()


def test_anonymous_cookie_does_not_grant_access(anon):
    response = anon.get(SESSION)
    assert response.status_code == 401
    assert response.json()["csrf_token"] and anon.cookies[COOKIE]
    assert anon.get("/api/works").status_code == 401
    assert anon.get("/api/works/W01").status_code == 401


def test_login_rotates_cookie_and_token_and_returns_only_actor(client, accounts):
    headers = _headers(client)
    previous = client.cookies[COOKIE]
    body = {"user_id": "U01", "password": accounts["U01"]}
    response = client.post(SESSION, headers=headers, json=body)
    assert response.status_code == 200
    cookie = SimpleCookie(response.headers["set-cookie"])[COOKIE]
    assert cookie.value != previous
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"].lower() == "lax"
    token = response.json()["csrf_token"]
    assert token and token != headers["X-CSRF-Token"]
    assert response.json() == client.get(SESSION).json() == {
        "user_id": "U01", "class_id": "C01", "role": "student",
        "student_code": "S01", "can_adjust": False, "csrf_token": token,
    }
    assert client.delete(SESSION, headers=headers).status_code == 403


def test_login_failures_are_indistinguishable(client, accounts):
    errors = []
    for user_id, password in [
        ("T01", accounts["U01"]), ("D01", accounts["D01"]), ("S01", accounts["U01"]),
    ]:
        body = {"user_id": user_id, "password": password}
        response = client.post(SESSION, headers=_headers(client), json=body)
        assert response.status_code == 401
        assert password not in response.text
        errors.append(response.json())
        assert client.get(SESSION).status_code == 401
    assert errors[0] == errors[1] == errors[2]


def test_invalid_login_does_not_echo_password_or_accept_role(client, accounts):
    password = accounts["U01"]
    for fields in [{"password": [password]}, {"password": password, "role": "teacher"}]:
        body = {"user_id": "U01", **fields}
        response = client.post(SESSION, headers=_headers(client), json=body)
        assert response.status_code == 422
        assert password not in response.text
        assert client.get(SESSION).status_code == 401


def test_login_rejects_plain_text_without_echoing_password(client, accounts):
    headers = {**_headers(client), "Content-Type": "text/plain"}
    body = json.dumps({"user_id": "U01", "password": accounts["U01"]})
    response = client.post(SESSION, headers=headers, content=body)
    assert response.status_code == 422
    assert accounts["U01"] not in response.text
    assert client.get(SESSION).status_code == 401


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_write_requires_exact_origin_and_session_token(client, accounts, method):
    body = {"user_id": "T01", "password": accounts["T01"]}
    if method == "DELETE":
        _login(client, accounts, "T01")
        body = None
    headers = _headers(client)
    for invalid in [
        {"Origin": ORIGIN},
        {"X-CSRF-Token": headers["X-CSRF-Token"]},
        {**headers, "Origin": "https://testserver.example"},
        {**headers, "X-CSRF-Token": "invalid"},
    ]:
        assert client.request(method, SESSION, headers=invalid, json=body).status_code == 403
    assert client.get(SESSION).status_code == (200 if method == "DELETE" else 401)


def test_logout_revokes_replay_and_other_sessions_of_only_this_account(t01, s01, client, accounts):
    _login(client, accounts, "T01")
    saved = t01.cookies[COOKIE]
    assert t01.delete(SESSION, headers=_headers(t01)).status_code == 204
    assert COOKIE not in t01.cookies
    t01.cookies.set(COOKIE, saved)
    assert t01.get("/api/works").status_code == 401
    assert client.get(SESSION).status_code == 401
    assert s01.get(SESSION).status_code == 200


def test_reenabling_account_does_not_restore_old_session(db, t01, client, accounts):
    saved = t01.cookies[COOKIE]
    db.execute(text("UPDATE member SET enabled = false WHERE user_id = 'T01'"))
    assert t01.get("/api/works/W01").status_code == 401
    db.execute(text("UPDATE member SET enabled = true WHERE user_id = 'T01'"))
    client.cookies.set(COOKIE, saved)
    assert client.get("/api/works").status_code == 401
    assert _login(t01, accounts, "T01")["can_adjust"] is True


def test_work_scope_and_public_fields(t01, t02, s01, client, accounts):
    assert _login(client, accounts, "U02")["student_code"] == "S01"
    for actor, visible, class_id, hidden in [
        (t01, "W01", "C01", "W02"), (t02, "W02", "C02", "W01"),
        (s01, "W01", "C01", "W02"), (client, "W02", "C02", "W01"),
    ]:
        response = actor.get("/api/works")
        assert response.status_code == 200
        work, = response.json()
        assert set(work) == {"work_id", "title", "course_code", "class_id"}
        assert (work["work_id"], work["class_id"]) == (visible, class_id)
        assert actor.get(f"/api/works/{visible}").json() == work
        assert actor.get(f"/api/works/{hidden}").status_code == 404


def test_teacher_access_follows_assignment_not_class(db, t01, client, accounts):
    _login(client, accounts, "T03")
    assert client.get("/api/works").json() == []
    assert client.get("/api/works/W01").status_code == 404
    db.execute(text("UPDATE assignment SET teacher_id = 'T03' WHERE work_id = 'W01'"))
    assert t01.get("/api/works").json() == []
    assert t01.get("/api/works/W01").status_code == 404
    assert client.get("/api/works/W01").status_code == 200


def test_non_submitter_cannot_supply_another_identity(client, accounts):
    _login(client, accounts, "U03")
    params = {"user_id": "U01", "student_code": "S01", "role": "teacher", "can_adjust": "true"}
    assert client.get(SESSION, params=params).json()["user_id"] == "U03"
    assert client.get("/api/works", params=params).json() == []
    assert client.get("/api/works/W01", params=params, headers={"X-User-Id": "T01"}).status_code == 404


def test_reassigned_code_does_not_transfer_submissions(db, s01, client, accounts):
    db.execute(text("UPDATE member SET student_code = 'S04' WHERE user_id = 'U01'"))
    db.execute(text("UPDATE member SET student_code = 'S01' WHERE user_id = 'U03'"))
    assert s01.get(SESSION).status_code == 401
    for actor, user_id in [(s01, "U01"), (client, "U03")]:
        _login(actor, accounts, user_id)
        assert actor.get("/api/works").json() == []
        assert actor.get("/api/works/W01").status_code == 404


def test_evaluation_only_work_hidden_from_submitter(db, s01):
    db.execute(text("UPDATE snapshot SET dataset = 'eval' WHERE work_id = 'W01'"))
    assert s01.get("/api/works").json() == []
    assert s01.get("/api/works/W01").status_code == 404
