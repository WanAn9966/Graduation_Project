"""Two PostgreSQL sessions racing to publish or correct the same draft."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import event, text

from test_drafts import CREATE, draft, headers, run_id, snap
from test_publish import approve, publish

pytestmark = pytest.mark.postgres


def race(db_engine, user, path, bodies):
    request_headers = headers(user)
    barrier = Barrier(2, timeout=10)
    connections = set()

    def synchronize(conn):
        connections.add(conn.connection.dbapi_connection.info.backend_pid)
        barrier.wait()

    def attempt(body):
        return user.post(path, json=body, headers=request_headers)

    event.listen(db_engine, "begin", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(attempt, bodies))
    finally:
        event.remove(db_engine, "begin", synchronize)
    assert len(connections) == 2
    return responses


@pytest.mark.parametrize("requests", [("first", "first"), ("first", "second")])
def test_concurrent_publications_share_one_version_and_event(teacher, draft, db_engine, requests):
    rev = approve(teacher, draft)
    bodies = [dict(request_id=key, expected_rev=rev) for key in requests]
    first, second = race(db_engine, teacher, draft + "/publish", bodies)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert first.json()["release_no"] == 1
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM review_event WHERE action='publish'")) == 1
        assert db.scalar(text("SELECT count(*) FROM personal_report")) == 3
        receipts = db.execute(text("""
            SELECT request_id, result FROM command_receipt WHERE actor_id='T01' AND action='publish'
        """))
        assert dict(receipts.all()) == {key: first.json() for key in requests}


def test_concurrent_corrections_preserve_the_winning_draft(teacher, draft, db_engine):
    release = publish(teacher, draft, approve(teacher, draft))
    assert release.status_code == 201
    base = release.json()["draft_id"]
    bodies = [dict(request_id=key, base_draft_id=base) for key in ("left", "right")]
    responses = race(db_engine, teacher, CREATE, bodies)
    assert sorted(r.status_code for r in responses) == [201, 409]
    winner = next(r.json()["draft_id"] for r in responses if r.status_code == 201)
    with db_engine.connect() as db:
        assert db.execute(text("""
            SELECT a.current_release_id, a.active_draft_id, d.draft_id
            FROM assignment a JOIN draft d ON d.work_id=a.work_id
            WHERE a.work_id='W01' AND d.base_draft_id IS NOT NULL
        """)).one() == (int(base), int(winner), int(winner))
