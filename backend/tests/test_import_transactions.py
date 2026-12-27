"""Real HTTP transactions on the disposable PostgreSQL server, no DB overrides."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from time import monotonic

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from app.api.session import Actor
from app.domain.report import summarize, verify_scores
from app.domain.scoring import score
from app.main import build_app
from app.services.imports import import_batch, read_profiles
from app.services.snapshots import load_snapshot
from conftest import BACKEND, logged_in


pytestmark = pytest.mark.postgres
IMPORT = "/api/works/W01/imports"
WORKSPACE = "/api/works/W01/workspace"


def headers(user):
    return {"Origin": "https://testserver",
            "X-CSRF-Token": user.get("/api/session").json()["csrf_token"]}


@pytest.fixture
def server(db_engine, auth_settings):
    with db_engine.begin() as db:
        db.execute(text("""
            INSERT INTO member (user_id,class_id,role,student_code) VALUES
            ('T01','C01','teacher',NULL), ('T02','C01','teacher',NULL),
            ('U01','C01','student','S01'), ('U02','C01','student','S02'),
            ('U03','C01','student','S03')
        """))
        db.execute(text("""
            INSERT INTO assignment (work_id,class_id,course_code,title,teacher_id)
            VALUES ('W01','C01','STAT','描述统计','T01')
        """))
    try:
        yield build_app(db_engine, auth_settings, imports=read_profiles(BACKEND / "demo-imports.json"))
    finally:
        with db_engine.begin() as db:
            for table in ("answer", "submission", "point"):
                db.execute(text(f"DELETE FROM {table} WHERE snap_id IN "
                                "(SELECT snap_id FROM snapshot WHERE work_id='W01')"))
            db.execute(text("DELETE FROM snapshot WHERE work_id='W01'"))
            db.execute(text("DELETE FROM command_receipt WHERE actor_id IN ('T01','T02')"))
            db.execute(text("DELETE FROM assignment WHERE work_id='W01'"))
            db.execute(text("DELETE FROM member WHERE class_id='C01'"))


@pytest.fixture
def teacher(server, accounts):
    yield from logged_in(server, accounts, "T01")


def sizes(engine):
    with engine.connect() as conn:
        return tuple(conn.scalar(text(f"SELECT count(*) FROM {table}"))
                     for table in ("snapshot", "point", "submission", "answer", "command_receipt"))


@pytest.mark.parametrize("after", ["point", "answer", "command_receipt"])
def test_rollback_and_retry_after_storage_failure(teacher, db_engine, packet_data, after):
    def interrupt(_conn, _cursor, statement, *_):
        if statement.split()[:3] == ["INSERT", "INTO", after]:
            raise RuntimeError("test-interruption")

    body = {"request_id": "retry", "packet": packet_data}
    event.listen(db_engine, "after_cursor_execute", interrupt)
    try:
        with pytest.raises(RuntimeError, match="test-interruption"):
            teacher.post(IMPORT, headers=headers(teacher), json=body)
    finally:
        event.remove(db_engine, "after_cursor_execute", interrupt)
    assert sizes(db_engine) == (0, 0, 0, 0, 0)
    assert teacher.get(WORKSPACE).json()["snapshot"] is None
    assert teacher.post(IMPORT, headers=headers(teacher), json=body).status_code == 201
    assert sizes(db_engine) == (1, 4, 3, 12, 1)


@pytest.mark.parametrize("changed", [False, True])
def test_parallel_requests_commit_once(server, accounts, db_engine, packet_data, changed):
    twin = deepcopy(packet_data)
    twin["submissions"].reverse()
    if changed:
        twin["submissions"][-1]["answers"][0]["raw_value"] = "5.0"
    barrier = Barrier(2, timeout=10)

    def send(data):
        with TestClient(server, base_url="https://testserver") as user:
            res = user.post("/api/session", headers=headers(user),
                            json={"user_id": "T01", "password": accounts["T01"]})
            assert res.status_code == 200
            csrf = headers(user)
            barrier.wait()
            return user.post(IMPORT, headers=csrf, json={"request_id": "same", "packet": data})

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(send, (packet_data, twin))
    assert sorted((a.status_code, b.status_code)) == ([201, 409] if changed else [201, 201])
    if not changed:
        assert a.json() == b.json()
    assert sizes(db_engine) == (1, 4, 3, 12, 1)


def test_waiting_retry_takes_over_after_rollback(server, teacher, db_engine, packet, packet_data):
    actor = Actor("T01", "C01", "teacher", None, False, 1)
    body = {"request_id": "takeover", "packet": packet_data}
    csrf = headers(teacher)
    with ThreadPoolExecutor(max_workers=1) as pool:
        # Closing the first connection rolls back both its snapshot and its receipt.
        with db_engine.connect() as first:
            discarded = import_batch(actor, "W01", "takeover", packet, db=first,
                                     profiles=server.state.imports)
            retry = pool.submit(teacher.post, IMPORT, headers=csrf, json=body)
            blocked = text("""
                SELECT EXISTS (
                    SELECT FROM pg_locks
                    WHERE locktype = 'advisory' AND NOT granted
                      AND pg_backend_pid() = ANY(pg_blocking_pids(pid))
                )
            """)
            deadline = monotonic() + 10
            while not first.scalar(blocked):
                assert not retry.done() and monotonic() < deadline, "重试没有等待首笔事务"
        response = retry.result(timeout=10)
    assert response.status_code == 201
    assert response.json()["snap_id"] != discarded.snap_id
    assert teacher.get(WORKSPACE).json()["snapshot"] == response.json()
    assert teacher.post(IMPORT, headers=csrf, json=body).json() == response.json()
    assert sizes(db_engine) == (1, 4, 3, 12, 1)


def test_restart_reads_frozen_summary_and_recomputes_without_profile(
        teacher, auth_settings, accounts, db_engine, packet_data):
    body = {"request_id": "stored", "packet": packet_data}
    secret = "把三个数相加再除以 3"
    saved = teacher.post(IMPORT, headers=headers(teacher), json=body).json()
    # New app, new login, no server manifest: no re-import, old data still readable.
    other = build_app(db_engine, auth_settings)
    with TestClient(other, base_url="https://testserver") as user:
        user.post("/api/session", headers=headers(user),
                  json={"user_id": "T01", "password": accounts["T01"]}).raise_for_status()
        workspace = user.get(WORKSPACE).json()
        assert workspace["snapshot"] == saved
        assert workspace["capabilities"]["can_import"] is False
        assert user.post(IMPORT, headers=headers(user), json=body).json() == saved
        assert user.post(IMPORT, headers=headers(user), json=body | {"request_id":"new"}).status_code == 409
        assert set(workspace) == {"work", "snapshot", "capabilities"}
    with db_engine.connect() as db:
        receipt = db.execute(text("SELECT result FROM command_receipt")).scalar_one()
        assert receipt == saved
        assert all(k not in json.dumps(workspace, ensure_ascii=False)
                   for k in (secret, "raw_value", "process", "student_user_id", "standard"))
        batch = load_snapshot(db, "W01", int(saved["snap_id"]))
        assert batch.answers["B01", "Q2"].process == secret
        marks = score(batch)
        r = summarize(batch, marks)
        verify_scores(batch, marks, r)
        assert (r.earned, r.max_score, r.answered_max) == (18, 30, 22)
    assert sizes(db_engine) == (1, 4, 3, 12, 1)


def test_cross_command_reuse_does_not_replay_or_create(teacher, db_engine, packet_data):
    with db_engine.begin() as db:
        db.execute(text("""
            INSERT INTO command_receipt
                (actor_id, request_id, action, target, params_digest, http_status, result)
            VALUES ('T01', 'used', 'start', 'W01', 'other', 202, '{"private": true}')
        """))
    r = teacher.post(IMPORT, headers=headers(teacher), json={"request_id":"used","packet":packet_data})
    assert r.status_code == 409 and "private" not in r.text
    assert sizes(db_engine) == (0, 0, 0, 0, 1)
