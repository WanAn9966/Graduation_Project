"""Exercise frozen R/G experiment runs on the real PostgreSQL worker."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app import worker
from app.api.session import Actor
from app.domain.imports import ImportFault
from app.services import runs
from app.services.snapshots import load_snapshot, save_snapshot
from test_runs import post


pytestmark = pytest.mark.postgres
OPERATOR = Actor("T01", "C01", "teacher", None, False, 1)


@pytest.fixture
def evaluation(server, db_engine, m01, packet, batch):
    with db_engine.begin() as db:
        snap = save_snapshot(db, actor_id="T01", manifest=m01, packet=packet, batch=batch,
                             dataset="eval")
        db.execute(text("""
            UPDATE snapshot SET source=source || '{"evaluation_kind":"synthetic-v1",
                                                   "evaluation_reviewer":"T02"}'::jsonb
            WHERE snap_id=:snap
        """), {"snap": snap})
    try:
        yield snap
    finally:
        with db_engine.begin() as db:
            db.execute(text("DELETE FROM teacher_ref WHERE snap_id=:snap"), {"snap": snap})


def freeze_reference(db, snap):
    db.execute(text("""
        INSERT INTO teacher_ref (snap_id, sub_id, point_id, reviewer_id, reference_score, evidence)
        SELECT snap_id, sub_id, point_id, 'T02', 0, '{"status":"undetermined"}'::jsonb
        FROM answer WHERE snap_id=:snap AND status='answered'
    """), {"snap": snap})


def start(db, snap, request_id="request", pair_id="pair"):
    command = runs.ExperimentPair(request_id=request_id, pair_id=pair_id)
    return runs.start_experiment_pair(OPERATOR, snap, command, db=db)


def test_snapshot_loader_requires_explicit_evaluation(evaluation, db_engine):
    with db_engine.connect() as db:
        with pytest.raises(ImportFault):
            load_snapshot(db, "W01", evaluation)
        assert len(load_snapshot(db, "W01", evaluation, evaluation=True).answers) == 12


def test_ordinary_snapshot_lookup_hides_evaluation_from_student_with_visible_work(
        evaluation, db_engine, m01, packet, batch):
    student = Actor("U01", "C01", "student", "S01", False, 1)
    with db_engine.begin() as db:
        demo = save_snapshot(db, actor_id="T01", manifest=m01, packet=packet, batch=batch,
                             dataset="demo")
        for snapshot, status in [(demo, 403), (evaluation, 404)]:
            with pytest.raises(HTTPException) as failure:
                runs.review_inputs(student, snapshot, db=db)
            assert failure.value.status_code == status


def test_pair_requires_frozen_reference_and_replays_only_an_identical_command(evaluation, db_engine):
    snap = evaluation
    with db_engine.begin() as db:
        with pytest.raises(HTTPException) as unfrozen:
            start(db, snap)
        assert unfrozen.value.status_code == 409
        assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 0
        freeze_reference(db, snap)
        receipt = start(db, snap)
        assert receipt == start(db, snap)
        assert receipt["snap_id"] == str(snap) and receipt["pair_id"] == "pair"
        assert [(r["strategy"], r["mode"]) for r in receipt["runs"]] == [
            ("rule_only", "off"), ("assisted", "replay")]
        assert all(r["run_id"].isdigit() for r in receipt["runs"])
        for args in [("request", "changed"), ("other-request", "pair")]:
            with pytest.raises(HTTPException) as conflict:
                start(db, snap, *args)
            assert conflict.value.status_code == 409
        assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 2


def test_pair_request_with_preserved_runs_and_missing_receipt_conflicts(evaluation, db_engine):
    with db_engine.begin() as db:
        freeze_reference(db, evaluation)
        start(db, evaluation)
        db.execute(text("DELETE FROM command_receipt WHERE action='eval-pair'"))
        with pytest.raises(HTTPException) as conflict:
            start(db, evaluation, pair_id="changed")
        assert conflict.value.status_code == 409
        assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 2


def test_concurrent_requests_cannot_replace_the_same_pair(evaluation, db_engine):
    with db_engine.begin() as db:
        freeze_reference(db, evaluation)
    barrier = Barrier(2, timeout=5)

    def reply(request_id):
        barrier.wait()
        try:
            with db_engine.begin() as db:
                start(db, evaluation, request_id)
        except HTTPException as exc:
            return exc.status_code
        return 202

    with ThreadPoolExecutor(max_workers=2) as threads:
        assert sorted(threads.map(reply, ("first", "second"))) == [202, 409]
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 2
        assert db.scalar(text("SELECT count(*) FROM command_receipt WHERE action='eval-pair'")) == 1


def test_experiment_worker_preserves_scores_while_public_reads_remain_isolated(
        evaluation, db_engine, teacher):
    with db_engine.begin() as db:
        freeze_reference(db, evaluation)
        pair = start(db, evaluation)
    ids = [int(r["run_id"]) for r in pair["runs"]]
    with worker.worker_session(db_engine) as db:
        for rid in ids:
            assert worker.claim(db) == rid
            worker.execute(db, rid)
        assert worker.claim(db) is None
    with db_engine.connect() as db:
        r, g = [runs.read_verified_experiment(db, rid, evaluation) for rid in ids]
        assert r["state"] == g["state"] == "succeeded"
        assert r["report"] == g["report"]
        assert r["report"]["earned"] == "18"
        assert [(m["score"], m["basis"]) for m in r["marks"]] == [
            (m["score"], m["basis"]) for m in g["marks"]]
        baseline = next(m for m in r["marks"] if (m["sub_id"], m["point_id"]) == ("B01", "Q2"))
        replayed = next(m for m in g["marks"] if (m["sub_id"], m["point_id"]) == ("B01", "Q2"))
        assert baseline["outcome"] == "manual"
        assert replayed["outcome"] == "model" and replayed["trace"]["model_calls"] == 2
        assert replayed["trace"]["live_calls"] == 0
    for rid in ids:
        assert teacher.get(f"/api/runs/{rid}").status_code == 404
    assert teacher.get(f"/api/snapshots/{evaluation}/review-inputs").status_code == 404
    assert post(teacher, "/api/runs", dict(snap_id=str(evaluation), request_id="ordinary",
                                           purpose="official", strategy="rule_only",
                                           mode="off")).status_code == 404


@pytest.mark.parametrize("change", ["scope", "references"])
def test_worker_discards_experiment_when_its_scope_or_freeze_changes(evaluation, db_engine, change):
    with db_engine.begin() as db:
        freeze_reference(db, evaluation)
        pair = start(db, evaluation)
    rid = int(pair["runs"][0]["run_id"])
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        with db_engine.begin() as other:
            if change == "scope":
                other.execute(text("UPDATE snapshot SET source=source - 'evaluation_kind' WHERE snap_id=:snap"),
                              {"snap": evaluation})
            else:
                other.execute(text("DELETE FROM teacher_ref WHERE snap_id=:snap AND sub_id='B01'"),
                              {"snap": evaluation})
        worker.execute(db, rid)
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT state FROM analysis_run WHERE run_id=:run"), {"run": rid}) == "failed"
        assert db.scalar(text("SELECT count(*) FROM mark WHERE run_id=:run"), {"run": rid}) == 0
