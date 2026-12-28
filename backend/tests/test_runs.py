"""End-to-end runs with committed HTTP transactions and independent worker sessions."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from threading import Barrier

import pytest
from sqlalchemy import event, text

from app import worker
from app.api.session import Actor
from app.services.runs import StartRun, start_run

pytestmark = pytest.mark.postgres
WORKSPACE = "/api/works/W01/workspace"


def post(user, path, body):
    token = user.get("/api/session").json()["csrf_token"]
    return user.post(path, json=body, headers={"Origin": "https://testserver", "X-CSRF-Token": token})


def submit(user, snap, request_id):
    body = dict(snap_id=snap, request_id=request_id, purpose="official", strategy="rule_only", mode="off")
    response = post(user, "/api/runs", body)
    assert response.status_code == 202, response.text
    return response.json()


@pytest.fixture
def snap(teacher, packet_data):
    result = post(teacher, "/api/works/W01/imports", {"request_id": "input", "packet": packet_data})
    assert result.status_code == 201
    return result.json()["snap_id"]


def detail(user, run_id):
    response = user.get(f"/api/runs/{run_id}")
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("damage", [
    "plan=plan - 'packet_digest'",
    "versions=versions - 'rule'",
    "versions=versions - 'scoring'",
    "plan='[]'::jsonb",
    "versions='[]'::jsonb",
    "versions=versions - 'report'",
    "plan=jsonb_set(plan,'{total}','9')",
    "plan=jsonb_set(plan,'{total}','12.0')",
    "plan=jsonb_set(plan,'{scope}','\"subset\"')",
    "plan=jsonb_set(plan,'{steps}','[]')",
    "plan=jsonb_set(plan,'{model_calls}','1')",
    "plan=jsonb_set(plan,'{model_calls}','false')",
    "plan=jsonb_set(plan,'{method_limit}','1')",
    "plan=jsonb_set(plan,'{method_limit}','false')",
    "plan=plan - 'method_limit'",
])
def test_invalid_frozen_inputs_do_not_block_next_run(teacher, snap, db_engine, damage):
    first = int(submit(teacher, snap, "broken")["run_id"])
    second = int(submit(teacher, snap, "next")["run_id"])
    with db_engine.begin() as db:
        db.execute(text(f"UPDATE analysis_run SET {damage} WHERE run_id=:rid"), {"rid": first})
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == first
        worker.execute(db, first)
        assert worker.claim(db) == second
        worker.execute(db, second)
    with db_engine.connect() as db:
        state, error = db.execute(text(
            "SELECT state, error FROM analysis_run WHERE run_id=:rid"
        ), {"rid": first}).one()
        assert state == "failed" and error["code"] == "snapshot_invalid"
        assert db.scalar(text("SELECT count(*) FROM mark WHERE run_id=:rid"), {"rid": first}) == 0
    assert teacher.get(f"/api/runs/{first}").status_code == 409
    assert detail(teacher, second)["state"] == "succeeded"


def test_queue_uses_insertion_time_across_transactions(teacher, snap, db_engine):
    with db_engine.begin() as db:
        db.execute(text("SELECT now()"))  # This transaction starts first but enqueues last.
        first = submit(teacher, snap, "first")
        actor = Actor("T01", "C01", "teacher", None, False, 1)
        command = StartRun(snap_id=snap, request_id="last", purpose="official",
                           strategy="rule_only", mode="off")
        last = start_run(actor, command, db=db)
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == int(first["run_id"])
        worker.execute(db, int(first["run_id"]))
        assert worker.claim(db) == int(last.run_id)
    assert teacher.get(WORKSPACE).json()["latest_run"]["run_id"] == last.run_id


def test_workspace_uses_run_id_only_to_break_creation_time_ties(teacher, snap, db_engine):
    first = submit(teacher, snap, "one")["run_id"]
    second = submit(teacher, snap, "two")["run_id"]
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE analysis_run SET created_at = (SELECT created_at FROM analysis_run WHERE run_id=:first)
            WHERE run_id=:second
        """), {"first": int(first), "second": int(second)})
    assert teacher.get(WORKSPACE).json()["latest_run"]["run_id"] == second
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE analysis_run SET created_at = created_at - interval '1 second' WHERE run_id = :rid
        """), {"rid": int(second)})
    assert teacher.get(WORKSPACE).json()["latest_run"]["run_id"] == first
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == int(second)


def test_queue_replay_projection_and_frozen_results(teacher, snap, db_engine):
    first = submit(teacher, snap, "one")
    rid = int(first["run_id"])
    second = submit(teacher, snap, "two")
    assert first != second
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        assert not db.in_transaction()
        assert detail(teacher, rid)["state"] == "running"
        with pytest.raises(worker.WorkerBusy), worker.worker_session(db_engine):
            pytest.fail("a second worker acquired the lock")
        assert detail(teacher, rid)["state"] == "running"
        worker.execute(db, rid)
        assert worker.claim(db) == int(second["run_id"])
        worker.execute(db, int(second["run_id"]))
        assert worker.claim(db) is None
    result = detail(teacher, rid)
    assert result["state"] == "succeeded" and result["done"] == result["total"] == 12
    assert result["snap_id"] == snap and result["versions"]["rule"] == "numeric-v1"
    assert result["plan"]["model_calls"] == 0
    assert result["started_at"] and result["ended_at"] and not result["error"]
    assert [e["step"] for e in result["progress_log"]] == [
        "queued", "load", "score", "verify", "diagnose", "persist", "complete"]
    assert result["report"]["earned"] == "18"
    assert result["report"]["by_student"]["B02"]["earned"] == "5"
    assert result["report"]["by_concept"]["K2"]["rate"] == "83.3"
    marks = {(m["sub_id"], m["point_id"]): m for m in result["marks"]}
    assert len(marks) == 12
    assert sum(m["outcome"] == "manual" for m in marks.values()) == 1
    assert marks["B02", "Q1"]["outcome"] == "rule"
    assert marks["B01", "Q2"]["outcome"] == "manual"
    assert marks["B03", "Q1"]["outcome"] == "skip"
    assert marks["B02", "Q3a"]["question_id"] == marks["B02", "Q3b"]["question_id"] == "Q3"
    assert all(m["trace"]["stop"] and m["basis"] for m in marks.values())
    assert "把三个数" not in str(result)
    assert submit(teacher, snap, "one") == first
    replay = detail(teacher, second["run_id"])
    assert replay["report"] == result["report"]
    for current, previous in zip(replay["marks"], result["marks"], strict=True):
        # Evidence is scoped to its own run and measured timings can differ.
        assert current["trace"]["stop"] == previous["trace"]["stop"]
        assert {k: v for k, v in current.items() if k not in ("trace", "candidate")} == {
            k: v for k, v in previous.items() if k not in ("trace", "candidate")
        }
    latest = teacher.get(WORKSPACE).json()["latest_run"]
    assert latest["run_id"] == second["run_id"] and latest["state"] == "succeeded"
    assert "marks" not in latest and "report" not in latest


@pytest.mark.parametrize("raw,earned,points", [("5.0", "18", "2"), ("0", "16", "0")])
def test_numeric_original_does_not_turn_zero_into_blank(teacher, packet_data, db_engine, raw, earned, points):
    packet_data["submissions"][0]["answers"][0]["raw_value"] = raw
    data = post(teacher, "/api/works/W01/imports", {"request_id": "input", "packet": packet_data})
    rid = int(submit(teacher, data.json()["snap_id"], "numeric")["run_id"])
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        worker.execute(db, rid)
    result = detail(teacher, rid)
    assert result["report"]["earned"] == earned
    assert result["report"]["point_coverage"] == [9, 12]
    assert result["marks"][0]["score"] == points
    assert result["marks"][0]["outcome"] == ("manual" if raw == "0" else "skip")


def test_report_preserves_identifiers_prefixed_like_sqlalchemy(server, teacher, packet_data, db_engine):
    manifest = server.state.imports["W01"].manifest
    packet_data["submissions"][0]["sub_id"] = manifest.submitted[0].sub_id = "_sarah"
    manifest.concepts["_sample"] = manifest.concepts.pop("K1")
    for point in manifest.points:
        if point.concept_id == "K1":
            point.concept_id = "_sample"
        if point.methods:
            for method in point.methods:
                if method.concept_id == "K1":
                    method.concept_id = "_sample"
    saved = post(teacher, "/api/works/W01/imports", {"request_id": "input", "packet": packet_data})
    rid = int(submit(teacher, saved.json()["snap_id"], "exact")["run_id"])
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        worker.execute(db, rid)
    report = detail(teacher, rid)["report"]
    assert report["by_student"]["_sarah"]["earned"] == "8"
    assert report["by_concept"]["_sample"]["earned"] == "8"


def test_damaged_marks_are_not_presented_as_verified_results(teacher, snap, db_engine):
    rid = int(submit(teacher, snap, "check")["run_id"])
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        worker.execute(db, rid)
    with db_engine.begin() as db:
        db.execute(text("UPDATE mark SET basis='private' WHERE run_id=:rid"), {"rid": rid})
    response = teacher.get(f"/api/runs/{rid}")
    assert response.status_code == 409 and "private" not in response.text


def assert_failed(teacher, engine, rid, code):
    data = detail(teacher, rid)
    assert data["state"] == "failed" and data["ended_at"]
    assert data["error"]["code"] == code
    assert data["error"]["step"] == data["step"]
    assert data["progress_log"] and data["marks"] == [] and data["report"] is None
    assert "private" not in str(data)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mark WHERE run_id=:rid"), {"rid": rid}) == 0


@pytest.mark.parametrize("fault", ["missing", "max", "blank", "total", "write"])
def test_invalid_results_leave_no_marks(teacher, snap, db_engine, monkeypatch, fault):
    rid = int(submit(teacher, snap, "bad")["run_id"])
    score, summarize = worker.score, worker.summarize

    def bad_score(batch):
        rows = score(batch)
        if fault == "missing":
            return rows[1:]
        if fault == "max":
            rows[0] = replace(rows[0], score=Decimal(3))
        if fault == "blank":
            rows[-2] = replace(rows[-2], score=Decimal(1))
        return rows

    def bad_total(batch, rows):
        return replace(summarize(batch, rows), earned=Decimal(19))

    def interrupt(conn, _cursor, sql, *_):
        if sql.split()[:3] == ["INSERT", "INTO", "mark"]:
            conn.execute(text("SELECT 1/0"))

    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        monkeypatch.setattr(worker, "score", bad_score)
        if fault == "total":
            monkeypatch.setattr(worker, "summarize", bad_total)
        if fault == "write":
            event.listen(db, "after_cursor_execute", interrupt)
        worker.execute(db, rid)
        if fault == "write":
            event.remove(db, "after_cursor_execute", interrupt)
            other = int(submit(teacher, snap, "retry")["run_id"])
            assert worker.claim(db) == other
            worker.execute(db, other)
            assert detail(teacher, other)["state"] == "succeeded"
    assert_failed(teacher, db_engine, rid, "storage_error" if fault == "write" else "score_invalid")
    if fault == "max":
        response = post(teacher, "/api/works/W01/drafts", {"run_id": str(rid), "request_id": "invalid-mark"})
        assert response.status_code == 409
        with db_engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM draft WHERE run_id=:rid"), {"rid": rid}) == 0


@pytest.mark.parametrize("loss", ["terminate", "invalidate", "unlock"])
def test_lost_session_cannot_publish_late_scores(teacher, snap, db_engine, monkeypatch, loss):
    rid = int(submit(teacher, snap, "lost")["run_id"])
    queued = int(submit(teacher, snap, "next")["run_id"])
    score = worker.score
    with worker.worker_session(db_engine) as original:
        assert worker.claim(original) == rid
        raw = original.connection.dbapi_connection
        pid = raw.info.backend_pid

        def late(batch):
            assert not original.in_transaction()
            if loss == "terminate":
                with db_engine.connect() as other:
                    assert other.scalar(text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": pid})
            elif loss == "invalidate":
                original.invalidate()
            else:
                with original.begin():
                    original.execute(text("SELECT pg_advisory_unlock_all()"))
            if loss == "terminate":
                with worker.worker_session(db_engine):
                    assert_failed(teacher, db_engine, rid, "worker_lost")
            return score(batch)

        monkeypatch.setattr(worker, "score", late)
        with pytest.raises(worker.WorkerLost):
            worker.execute(original, rid)
        if loss == "invalidate":
            assert original.invalidated
        if loss != "terminate":
            assert detail(teacher, rid)["state"] == "running"
            with db_engine.connect() as other:
                assert other.scalar(text("SELECT count(*) FROM mark")) == 0
    assert raw.closed
    with worker.worker_session(db_engine) as replacement:
        assert_failed(teacher, db_engine, rid, "worker_lost")
        assert worker.claim(replacement) == queued
        monkeypatch.setattr(worker, "score", score)
        worker.execute(replacement, queued)
    assert detail(teacher, queued)["state"] == "succeeded"


def test_permission_revoked_during_calculation(teacher, snap, db_engine, monkeypatch):
    rid = int(submit(teacher, snap, "revoke")["run_id"])
    score = worker.score

    def revoke(batch):
        with db_engine.begin() as other:
            other.execute(text("UPDATE assignment SET teacher_id='T02' WHERE work_id='W01'"))
        return score(batch)

    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        monkeypatch.setattr(worker, "score", revoke)
        worker.execute(db, rid)
    assert teacher.get(f"/api/runs/{rid}").status_code == 404
    with db_engine.begin() as db:
        db.execute(text("UPDATE assignment SET teacher_id='T01' WHERE work_id='W01'"))
    assert_failed(teacher, db_engine, rid, "access_revoked")


def test_concurrent_start_and_receipt_rollback(teacher, snap, db_engine):
    def interrupt(_conn, _cursor, sql, *_):
        if sql.split()[:3] == ["INSERT", "INTO", "command_receipt"]:
            raise RuntimeError("after receipt")

    event.listen(db_engine, "after_cursor_execute", interrupt)
    try:
        with pytest.raises(RuntimeError, match="after receipt"):
            submit(teacher, snap, "race")
    finally:
        event.remove(db_engine, "after_cursor_execute", interrupt)
    assert teacher.get(WORKSPACE).json()["latest_run"] is None
    barrier = Barrier(2, timeout=10)

    def attempt(_):
        barrier.wait()
        return submit(teacher, snap, "race")

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(attempt, range(2))
    assert a == b
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 1
        assert db.scalar(text("SELECT count(*) FROM command_receipt WHERE request_id='race'")) == 1
