"""Official offline replay across the HTTP, worker and PostgreSQL boundaries."""

import pytest
from sqlalchemy import text

from app import worker
from app.agent.gateway import ReplayGateway
from test_policy_runs import execute
from test_runs import assert_failed, detail, post, submit


pytestmark = pytest.mark.postgres


def enqueue(teacher, packet):
    saved = post(teacher, "/api/works/W01/imports", {"request_id": "input", "packet": packet})
    assert saved.status_code == 201, saved.text
    command = dict(snap_id=saved.json()["snap_id"], request_id="replay",
                   purpose="official", strategy="assisted", mode="replay")
    response = post(teacher, "/api/runs", command)
    assert response.status_code == 202, response.text
    return command, int(response.json()["run_id"])


def test_replay_preserves_all_marks_and_history_never_calls_gateway(
        teacher, packet_data, db_engine, monkeypatch):
    command, rid = enqueue(teacher, packet_data)
    snap = command["snap_id"]
    off = int(submit(teacher, snap, "off")["run_id"])
    assert rid != off
    execute(db_engine, rid)
    execute(db_engine, off)

    def forbidden(*args, **kwargs):
        pytest.fail("reading stored results must not request model decisions")

    monkeypatch.setattr(ReplayGateway, "plan", forbidden)
    monkeypatch.setattr(ReplayGateway, "review", forbidden)
    replay, baseline = detail(teacher, rid), detail(teacher, off)
    assert replay["state"] == baseline["state"] == "succeeded"
    assert (replay["strategy"], replay["mode"]) == ("assisted", "replay")
    assert replay["report"] == baseline["report"]
    assert replay["report"]["earned"] == "18"

    def numbers(run):
        return {(run["snap_id"], m["sub_id"], m["point_id"]): (m["score"], m["basis"])
                for m in run["marks"]}

    assert numbers(replay) == numbers(baseline)
    marks = {(m["sub_id"], m["point_id"]): m for m in replay["marks"]}
    assert len(marks) == 12 and marks["B02", "Q1"]["outcome"] == "rule"
    accepted = marks["B01", "Q2"]
    assert accepted["score"] == "0" and accepted["outcome"] == "model"
    assert accepted["candidate"]["category"] == "mean_for_median"
    assert accepted["candidate"]["evidence"]["scope"] == dict(
        work_id="W01", snap_id=snap, run_id=str(rid), sub_id="B01", point_id="Q2")
    for mark in marks.values():
        trace = mark["trace"]
        assert trace["mode"] == "replay" and trace["live_calls"] == 0
        assert (trace["model_calls"], trace["method_checks"]) == (
            (2, 1) if mark is accepted else (0, 0))
        assert trace["events"][-1]["status"] == trace["stop"]
        assert "把三个数" not in str(trace)
    assert "raw_response" not in str(replay)


def test_historical_eligibility_is_frozen_but_pending_jobs_recheck_permission(
        teacher, packet_data, db_engine, monkeypatch):
    from app.agent import controller

    command, rid = enqueue(teacher, packet_data)
    execute(db_engine, rid)
    before = detail(teacher, rid)
    new = post(teacher, "/api/runs", command | {"request_id": "second"}).json()
    monkeypatch.setattr(controller, "_restricted", lambda *_: True)
    assert detail(teacher, rid) == before
    pending = int(new["run_id"])
    execute(db_engine, pending)
    assert_failed(teacher, db_engine, pending, "snapshot_invalid")


@pytest.mark.parametrize("invalid", [[], None, [{"expected": "private"}], [{}, {}, {}]])
def test_tampered_private_replay_material_does_not_stop_the_queue(teacher, packet_data, db_engine, invalid):
    from app.agent.diagnosis import _digest
    from psycopg.types.json import Jsonb

    command, rid = enqueue(teacher, packet_data)
    second = int(submit(teacher, command["snap_id"], "next")["run_id"])
    with db_engine.begin() as db:
        plan = db.scalar(text("SELECT plan FROM analysis_run WHERE run_id=:rid"), {"rid": rid})
        scripts = plan["replay"]["scripts"]
        if invalid == []:
            plan["replay"]["scripts"] = []
        else:
            scripts[next(iter(scripts))] = invalid
        plan["replay_digest"] = _digest(plan["replay"])
        db.execute(text("UPDATE analysis_run SET plan=:plan WHERE run_id=:rid"),
                   dict(plan=Jsonb(plan), rid=rid))
    with worker.worker_session(db_engine) as db:
        for job in (rid, second):
            assert worker.claim(db) == job
            worker.execute(db, job)
    assert_failed(teacher, db_engine, rid, "snapshot_invalid")
    assert detail(teacher, second)["state"] == "succeeded"


@pytest.mark.parametrize("process,stop,calls,checks", [
    ("我没有用“把三个数相加再除以 3”，最后猜了 5。", "model_withdrew", 2, 1),
    ("我想了很久才填了 5。", "replay_unavailable", 0, 0),
], ids=["withdraw", "no-script"])
def test_unaccepted_process_is_not_exposed(
        teacher, packet_data, db_engine, process, stop, calls, checks):
    packet_data["submissions"][0]["answers"][1]["process"] = process
    _, rid = enqueue(teacher, packet_data)
    execute(db_engine, rid)
    result = detail(teacher, rid)
    assert result["report"]["earned"] == "18"
    mark = next(m for m in result["marks"] if (m["sub_id"], m["point_id"]) == ("B01", "Q2"))
    assert mark["score"] == "0" and mark["outcome"] == "manual" and mark["candidate"] is None
    trace = mark["trace"]
    assert (trace["stop"], trace["model_calls"], trace["method_checks"]) == (stop, calls, checks)
    assert trace["live_calls"] == 0
    assert process not in str(result) and "把三个数" not in str(result)


def test_review_timeout_leaves_a_complete_batch_for_the_teacher(
        teacher, packet_data, db_engine, monkeypatch):
    _, rid = enqueue(teacher, packet_data)
    review = ReplayGateway.review

    def timeout(gateway, view, *, timeout):
        review(gateway, view, timeout=timeout)
        raise TimeoutError("private gateway error")

    monkeypatch.setattr(ReplayGateway, "review", timeout)
    execute(db_engine, rid)
    result = detail(teacher, rid)
    assert result["state"] == "succeeded" and len(result["marks"]) == 12
    assert result["report"]["earned"] == "18" and "private" not in str(result)
    mark, = [m for m in result["marks"] if m["outcome"] == "manual"]
    assert (mark["sub_id"], mark["point_id"], mark["score"], mark["candidate"]) == ("B01", "Q2", "0", None)
    trace = mark["trace"]
    assert (trace["stop"], trace["model_calls"], trace["method_checks"], trace["live_calls"]) == (
        "timeout", 2, 1, 0)


def test_replay_follows_content_not_submission_or_point_ids(server, teacher, packet_data, db_engine):
    manifest = server.state.imports["W01"].manifest
    manifest.submitted[0].sub_id = packet_data["submissions"][0]["sub_id"] = "new-sub"
    manifest.points[1].point_id = "new-point"
    for submission in packet_data["submissions"]:
        submission["answers"][1]["point_id"] = "new-point"
    _, rid = enqueue(teacher, packet_data)
    execute(db_engine, rid)
    result = detail(teacher, rid)
    models = [(m["sub_id"], m["point_id"]) for m in result["marks"] if m["outcome"] == "model"]
    assert models == [("new-sub", "new-point")]


def test_replay_receipt_rechecks_access(import_ready, packet_data, db, t02, s01):
    teacher = import_ready
    command, rid = enqueue(teacher, packet_data)
    retry = post(teacher, "/api/runs", command)
    assert retry.status_code == 202 and retry.json()["run_id"] == str(rid)
    for actor, status in [(t02, 404), (s01, 403)]:
        assert post(actor, "/api/runs", command).status_code == status
        assert actor.get(f"/api/runs/{rid}").status_code == status
    assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 1


@pytest.mark.parametrize("loss", ["unlock", "revoke"])
def test_loss_after_first_reply_stops_before_review_and_writes_no_marks(
        teacher, packet_data, db_engine, monkeypatch, loss):
    command, rid = enqueue(teacher, packet_data)
    plan = ReplayGateway.plan

    def interrupt(gateway, view, *, timeout):
        assert not owner.in_transaction()
        reply = plan(gateway, view, timeout=timeout)
        if loss == "unlock":
            with owner.begin():
                owner.execute(text("SELECT pg_advisory_unlock_all()"))
        else:
            with db_engine.begin() as other:
                other.execute(text("UPDATE assignment SET teacher_id='T02' WHERE work_id='W01'"))
        return reply

    def forbidden(*args, **kwargs):
        pytest.fail("review was requested after the worker lost ownership or access")

    monkeypatch.setattr(ReplayGateway, "plan", interrupt)
    monkeypatch.setattr(ReplayGateway, "review", forbidden)
    with worker.worker_session(db_engine) as owner:
        assert worker.claim(owner) == rid
        if loss == "unlock":
            with pytest.raises(worker.WorkerLost):
                worker.execute(owner, rid)
            assert detail(teacher, rid)["state"] == "running"
            with worker.worker_session(db_engine):
                assert_failed(teacher, db_engine, rid, "worker_lost")
        else:
            worker.execute(owner, rid)
            assert teacher.get(f"/api/runs/{rid}").status_code == 404
            assert post(teacher, "/api/runs", command).status_code == 404
            with db_engine.begin() as other:
                other.execute(text("UPDATE assignment SET teacher_id='T01' WHERE work_id='W01'"))
            assert_failed(teacher, db_engine, rid, "access_revoked")


@pytest.mark.parametrize("change", [
    """candidate = jsonb_set(candidate, '{advice}', '"private"')""",
    "trace = jsonb_set(trace, '{live_calls}', '1')",
], ids=["candidate", "trace"])
def test_history_rejects_tampered_replay(teacher, packet_data, db_engine, change):
    _, rid = enqueue(teacher, packet_data)
    execute(db_engine, rid)
    with db_engine.begin() as db:
        assert db.execute(text(f"UPDATE mark SET {change} WHERE run_id=:rid AND outcome='model'"),
                          {"rid": rid}).rowcount == 1
    response = teacher.get(f"/api/runs/{rid}")
    assert response.status_code == 409 and "private" not in response.text


@pytest.mark.parametrize("field", ["total", "scoring", "report"])
def test_replay_history_checks_pinned_plan_and_versions(teacher, packet_data, db_engine, field):
    _, rid = enqueue(teacher, packet_data)
    execute(db_engine, rid)
    column = "plan" if field == "total" else "versions"
    with db_engine.begin() as db:
        db.execute(text(f"""
            UPDATE analysis_run SET {column}=jsonb_set({column}, '{{{field}}}', '"private"')
            WHERE run_id=:rid
        """), {"rid": rid})
    r = teacher.get(f"/api/runs/{rid}")
    assert r.status_code == 409 and "private" not in r.text


@pytest.mark.parametrize("field", ["method_limit", "eligible_points"])
def test_replay_rejects_boolean_counts_before_scoring(teacher, packet_data, db_engine, field):
    _, rid = enqueue(teacher, packet_data)
    with db_engine.begin() as db:
        db.execute(text(f"""
            UPDATE analysis_run SET plan=jsonb_set(plan, '{{{field}}}', 'true')
            WHERE run_id=:rid
        """), {"rid": rid})
    execute(db_engine, rid)
    assert_failed(teacher, db_engine, rid, "snapshot_invalid")
