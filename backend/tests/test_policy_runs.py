"""Policy stability, compatibility and isolation of diagnosis from scoring."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app import worker
from test_runs import assert_failed, detail, post, submit


pytestmark = pytest.mark.postgres


@pytest.fixture
def run(teacher, packet_data):
    saved = post(teacher, "/api/works/W01/imports", {"request_id": "import", "packet": packet_data})
    return int(submit(teacher, saved.json()["snap_id"], "first")["run_id"])


def execute(db_engine, rid):
    with worker.worker_session(db_engine) as db:
        assert worker.claim(db) == rid
        worker.execute(db, rid)


def test_pending_v1_run_is_not_upgraded_and_can_still_be_replayed(teacher, db_engine, run):
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE analysis_run SET versions=(versions - 'diagnosis' - 'evidence')
                || jsonb_build_object('plan','full-v1'),
                plan=(plan - 'policy' - 'policy_digest' - 'manifest_digest')
                || jsonb_build_object('steps',jsonb_build_array('load','score','verify','persist'))
            WHERE run_id=:rid
        """), {"rid": run})
    execute(db_engine, run)
    old = detail(teacher, run)
    assert old["state"] == "succeeded"
    assert sum(m["outcome"] == "manual" for m in old["marks"]) == 2
    assert all(m["candidate"] is None for m in old["marks"])
    assert submit(teacher, old["snap_id"], "first")["run_id"] == str(run)
    new = int(submit(teacher, old["snap_id"], "second")["run_id"])
    execute(db_engine, new)
    current = detail(teacher, new)
    assert old["report"] == current["report"]
    assert any(m["outcome"] == "rule" for m in current["marks"])
    for before, after in zip(old["marks"], current["marks"], strict=True):
        for key in ("sub_id", "point_id", "score", "basis", "status", "max_score"):
            assert before[key] == after[key]
    assert detail(teacher, run) == old


def test_unavailable_policy_never_replaces_the_frozen_version(teacher, db_engine, run):
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE analysis_run SET plan=plan - 'policy' WHERE run_id=:rid
        """), {"rid": run})
    execute(db_engine, run)
    data = detail(teacher, run)
    assert data["state"] == "succeeded" and data["report"]["earned"] == "18"
    deferred = [m for m in data["marks"] if m["outcome"] == "manual"]
    assert len(deferred) == 2
    assert all(m["trace"]["stop"] == "policy_unavailable" and m["candidate"] is None for m in deferred)


def test_changed_prompt_after_submission_invalidates_entire_run(teacher, db_engine, run):
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE snapshot SET manifest=jsonb_set(manifest, '{questions,0,prompt}', to_jsonb('新题干'::text))
            WHERE snap_id=(SELECT snap_id FROM analysis_run WHERE run_id=:rid)
        """), {"rid": run})
    execute(db_engine, run)
    assert_failed(teacher, db_engine, run, "snapshot_invalid")


def test_rejected_candidate_keeps_every_initial_score(teacher, db_engine, run, monkeypatch):
    from app.agent import diagnosis

    real = diagnosis.diagnose_rule

    def wrong_advice(ctx):
        candidate = real(ctx)
        if candidate is not None:
            return candidate.model_copy(update={"advice": "private forbidden content"})
        return None

    monkeypatch.setattr(diagnosis, "diagnose_rule", wrong_advice)
    execute(db_engine, run)
    data = detail(teacher, run)
    assert data["state"] == "succeeded" and data["report"]["earned"] == "18"
    affected = next(m for m in data["marks"] if (m["sub_id"], m["point_id"]) == ("B02", "Q1"))
    assert affected["trace"]["stop"] == "candidate_rejected"
    assert affected["candidate"] is None and affected["score"] == "0" and affected["outcome"] == "manual"
    assert "private" not in str(data)


def test_numeric_gate_is_repeated_after_diagnosis(teacher, db_engine, run, monkeypatch):
    original = worker.diagnose

    def corrupt(job, batch, marks):
        result = original(job, batch, marks)
        marks[0] = replace(marks[0], basis="private tampered")
        return result

    monkeypatch.setattr(worker, "diagnose", corrupt)
    execute(db_engine, run)
    assert_failed(teacher, db_engine, run, "score_invalid")


def test_rule_denial_cannot_invent_a_candidate_check(teacher, db_engine, run, monkeypatch):
    from app.agent import diagnosis
    from app.agent.contracts import ToolDenied

    def denied(ctx):
        raise ToolDenied("quote_not_found")

    monkeypatch.setattr(diagnosis, "diagnose_rule", denied)
    execute(db_engine, run)
    data = detail(teacher, run)
    assert data["report"]["earned"] == "18"
    affected = [m for m in data["marks"] if m["outcome"] == "manual"]
    assert len(affected) == 2
    for m in affected:
        assert m["candidate"] is None and m["trace"]["stop"] == "rule_denied"
        assert [e["action"] for e in m["trace"]["events"]] == ["score", "diagnose_rule", "stop"]


def test_missing_evidence_source_is_not_inferred(teacher, db_engine, run):
    execute(db_engine, run)
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE mark SET candidate = candidate #- '{evidence,field}'
            WHERE run_id=:rid AND outcome='rule'
        """), {"rid": run})
    assert teacher.get(f"/api/runs/{run}").status_code == 409


def test_worker_uses_frozen_policy_even_after_process_restarts(teacher, db_engine, run, monkeypatch):
    from app.agent import diagnosis

    def forbidden():
        pytest.fail("不得重新加载本次运行之外的策略")

    monkeypatch.setattr(diagnosis, "load_policy", forbidden)
    execute(db_engine, run)
    result = detail(teacher, run)
    assert "policy" not in result["plan"]
    assert len([m for m in result["marks"] if m["outcome"] == "rule"]) == 1


def test_missing_server_policy_refuses_new_jobs_but_preserves_retries(teacher, db_engine, run, monkeypatch):
    from app.agent import diagnosis

    def unavailable():
        raise FileNotFoundError("private local path")

    monkeypatch.setattr(diagnosis, "load_policy", unavailable)
    snap_id = detail(teacher, run)["snap_id"]
    assert submit(teacher, snap_id, "first")["run_id"] == str(run)
    response = post(teacher, "/api/runs", dict(request_id="new", snap_id=snap_id, purpose="official",
                                               strategy="rule_only", mode="off"))
    assert response.status_code == 503 and "private" not in response.text
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 1
        assert db.scalar(text("SELECT count(*) FROM command_receipt WHERE request_id='new'")) == 0
