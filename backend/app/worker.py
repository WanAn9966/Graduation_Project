"""Single-process analysis queue. Never continue work on a new session."""

import argparse
import time
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from .agent.diagnosis import diagnose
from .agent.replay import run_replay
from .api.session import _member
from .db.base import configured_engine
from .domain.imports import ImportFault
from .domain.report import ScoreFault, summarize, verify_scores
from .domain.scoring import score
from .services.references import eval_scope, require_frozen
from .services.runs import experiment_inputs, valid_frozen_inputs
from .services.snapshots import load_snapshot


class WorkerBusy(RuntimeError):
    """Another process owns this database's analysis queue."""


class WorkerLost(RuntimeError):
    """This worker must exit without writing on behalf of a different session."""


class AccessRevoked(Exception):
    """The submitting teacher can no longer analyze the snapshot."""


# Two positive int keys use a different PostgreSQL namespace from command receipts.
_LOCK = {"app": 24501, "queue": 1}
_FAILURES = {
    "worker_lost": "工作进程中断，未保存初判。请用新请求号重跑。",
    "access_revoked": "任课关系或作业归属已变化，请核对授权。",
    "snapshot_invalid": "冻结输入不完整或版本不一致，请核对快照。",
    "score_invalid": "初判、评分依据或汇总未通过核验，请核对评分规则。",
    "storage_error": "初判写入中断，整批已回滚。请用新请求号重跑。",
}


def _fail(db: Connection, code: str, run_id: int | None = None) -> None:
    # Only startup recovery may fail all orphaned jobs. Never persist exception text.
    db.execute(text("""
        UPDATE analysis_run SET state='failed', ended_at=clock_timestamp(),
            error=jsonb_build_object('code', CAST(:code AS text), 'step', step,
                                     'message', CAST(:message AS text)),
            progress_log=progress_log || jsonb_build_object(
                'step',step, 'at',clock_timestamp(), 'done',done, 'error',CAST(:code AS text))
        WHERE state='running' AND purpose IN ('official','experiment')
          AND (strategy, mode) IN (('rule_only','off'), ('assisted','replay'))
          AND (CAST(:rid AS bigint) IS NULL OR run_id=:rid)
    """), dict(rid=run_id, code=code, message=_FAILURES[code]))


@contextmanager
def worker_session(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as db:
        # Physically close this connection on exit. Session locks must not return to the pool.
        db.detach()
        raw = db.connection.dbapi_connection
        with db.begin():
            if not db.scalar(text("SELECT pg_try_advisory_lock(:app, :queue)"), _LOCK):
                raise WorkerBusy("已有分析进程运行")
            _fail(db, "worker_lost")
        db.info["owner"] = raw
        try:
            yield db
        finally:
            if db.invalidated and not raw.closed:
                raw.close()


@contextmanager
def _transaction(db: Connection) -> Iterator[None]:
    # Accessing .connection *after* invalidation would silently check out a replacement.
    if db.closed or db.invalidated:
        raise WorkerLost("分析连接已断开")
    raw = db.connection.dbapi_connection
    if raw is not db.info.get("owner") or raw.closed:
        raise WorkerLost("分析连接已更换")
    with db.begin():
        if not db.scalar(text("""
            SELECT EXISTS (
                SELECT FROM pg_locks WHERE locktype='advisory' AND pid=pg_backend_pid()
                  AND classid=:app AND objid=:queue AND objsubid=2
                  AND mode='ExclusiveLock' AND granted
            )
        """), _LOCK):
            raise WorkerLost("分析进程不再持有队列锁")
        yield


def claim(db: Connection) -> int | None:
    with _transaction(db):
        if "job" in db.info:
            raise RuntimeError("当前任务尚未结束")
        job = db.execute(text("""
            UPDATE analysis_run SET state='running', step='load', started_at=clock_timestamp(),
                progress_log=progress_log || jsonb_build_object('step','load','at',clock_timestamp(),'done',0)
            WHERE state='queued' AND run_id=(
                SELECT run_id FROM analysis_run
                WHERE state='queued' AND purpose IN ('official','experiment')
                  AND (strategy, mode) IN (('rule_only','off'), ('assisted','replay'))
                ORDER BY created_at, run_id LIMIT 1 FOR UPDATE
            )
            RETURNING run_id, work_id, snap_id, actor_id, total, plan, versions, strategy, mode, params,
                      purpose, pair_id, reviewer_id
        """)).one_or_none()
    if job is None:
        return None
    db.info["job"] = job
    return job.run_id


def _check_job(db: Connection, run_id: int):
    job = db.info.get("job")
    if job is None or job.run_id != run_id:
        raise WorkerLost("当前连接未领取该任务")
    row = db.execute(text("""
        SELECT run_id, work_id, snap_id, actor_id, total, plan, versions, strategy, mode, params,
               purpose, pair_id, reviewer_id
        FROM analysis_run WHERE run_id=:rid AND state='running'
          AND purpose IN ('official','experiment')
          AND (strategy, mode) IN (('rule_only','off'), ('assisted','replay'))
        FOR UPDATE
    """), {"rid": run_id}).one_or_none()
    if row != job:
        raise WorkerLost("任务已结束或领取信息已变化")
    params = dict(snap_id=job.snap_id, purpose=job.purpose, strategy=job.strategy, mode=job.mode)
    if job.purpose == "experiment":
        params.update(pair_id=job.pair_id, reviewer_id=job.reviewer_id)
        source = _experiment_source(db, job)
    else:
        source = _official_source(db, job)
    if source is None:
        raise AccessRevoked()
    if not valid_frozen_inputs(job, source) or job.params != params:
        raise ImportFault("冻结输入版本不一致")
    return job


def _experiment_source(db: Connection, job):
    actor = _member(db, job.actor_id)
    if actor is None:
        raise AccessRevoked()
    try:
        scope = eval_scope(actor, job.snap_id, db=db, role="operator")
    except HTTPException:
        raise AccessRevoked() from None
    if (scope.work_id != job.work_id or scope.operator_id != job.actor_id
            or scope.reviewer_id != job.reviewer_id):
        raise AccessRevoked()
    try:
        require_frozen(db, scope)
    except HTTPException:
        raise ImportFault("评测基准缺失或不完整") from None
    return experiment_inputs(db, job.work_id, job.snap_id)


def _official_source(db: Connection, job):
    return db.execute(text("""
        SELECT s.dataset, s.rule_version, s.source->>'packet_digest' AS packet_digest,
               encode(sha256(convert_to(s.manifest::text, 'UTF8')), 'hex') AS manifest_digest
        FROM assignment a JOIN member m ON m.user_id=a.teacher_id AND m.class_id=a.class_id
        JOIN snapshot s ON s.work_id=a.work_id AND s.manifest->>'class_id'=a.class_id
        WHERE a.work_id=:work AND s.snap_id=:snap AND m.user_id=:actor
          AND m.enabled AND m.role='teacher' AND s.dataset IN ('demo','dev')
        FOR SHARE OF a, m, s
    """), dict(work=job.work_id, snap=job.snap_id, actor=job.actor_id)).one_or_none()


def _advance(db: Connection, run_id: int, step: str, done: int = 0) -> None:
    db.execute(text("""
        UPDATE analysis_run SET step=:step, done=:done,
            progress_log=progress_log || jsonb_build_object(
                'step', CAST(:step AS text), 'at',clock_timestamp(), 'done', CAST(:done AS integer))
        WHERE run_id=:rid AND state='running'
    """), dict(rid=run_id, step=step, done=done))


def _persist(db, job, marks, diagnoses):
    rows = []
    for mark in marks:
        decision = diagnoses[mark.key]
        candidate = decision.candidate
        rows.append(dict(rid=job.run_id, snap=job.snap_id, sub=mark.sub_id, point=mark.point_id,
                         score=mark.score, basis=mark.basis, outcome=decision.outcome,
                         candidate=Jsonb(candidate.model_dump()) if candidate is not None else None,
                         trace=Jsonb(decision.trace)))
    db.execute(text("""
        INSERT INTO mark (run_id, snap_id, sub_id, point_id, score, basis, outcome, candidate, trace)
        VALUES (:rid, :snap, :sub, :point, :score, :basis, :outcome, :candidate, :trace)
    """), rows)
    result = db.execute(text("""
        UPDATE analysis_run SET state='succeeded', step='complete', done=total,
            ended_at=clock_timestamp(), progress_log=progress_log || jsonb_build_object(
                'step','complete','at',clock_timestamp(),'done',total)
        WHERE run_id=:rid AND state='running' AND snap_id=:snap
          AND total=(SELECT count(*) FROM mark WHERE run_id=:rid)
    """), dict(rid=job.run_id, snap=job.snap_id))
    if result.rowcount != 1:
        raise ScoreFault("保存的初判条数与计划不一致")


def _analyze(db: Connection, run_id: int) -> None:
    with _transaction(db):
        job = _check_job(db, run_id)
        evaluation = job.purpose == "experiment"
        batch = load_snapshot(db, job.work_id, job.snap_id, evaluation=evaluation)
        if len(batch.answers) != job.total:
            raise ImportFault("快照条数与计划不一致")
        _advance(db, run_id, "score")
    marks = score(batch)
    with _transaction(db):
        _check_job(db, run_id)
        _advance(db, run_id, "verify")
    reports = summarize(batch, marks)
    verify_scores(batch, marks, reports)
    if job.versions["plan"] != "full-v1":
        with _transaction(db):
            _check_job(db, run_id)
            _advance(db, run_id, "diagnose")
    if job.mode == "replay":
        def authorized():
            # No request or evidence operation is executed inside the guard transaction.
            with _transaction(db):
                _check_job(db, run_id)
            return True

        diagnoses = run_replay(job, batch, marks, authorized, evaluation=evaluation)
    else:
        diagnoses = diagnose(job, batch, marks)
    verify_scores(batch, marks, reports)
    with _transaction(db):
        _check_job(db, run_id)
        _advance(db, run_id, "persist", len(marks))
    with _transaction(db):
        _check_job(db, run_id)
        if batch != load_snapshot(db, job.work_id, job.snap_id, evaluation=evaluation):
            raise ImportFault("评分期间输入已变化")
        _persist(db, job, marks, diagnoses)


def execute(db: Connection, run_id: int) -> None:
    """Isolate a failed job. Connection loss belongs to the next worker's recovery."""
    try:
        _analyze(db, run_id)
    except AccessRevoked:
        code = "access_revoked"
    except ImportFault:
        code = "snapshot_invalid"
    except ScoreFault:
        code = "score_invalid"
    except DBAPIError as exc:
        if exc.connection_invalidated:
            raise WorkerLost("分析连接已断开") from exc
        code = "storage_error"
    else:
        del db.info["job"]
        return
    with _transaction(db):
        _fail(db, code, run_id)
    del db.info["job"]


def main() -> None:
    parser = argparse.ArgumentParser(description="按入队顺序处理知序分析任务")
    parser.add_argument("--once", action="store_true", help="恢复中断任务，最多处理一条排队任务后退出")
    args = parser.parse_args()
    engine = configured_engine()
    try:
        with worker_session(engine) as db:
            while True:
                rid = claim(db)
                if rid is not None:
                    execute(db, rid)
                if args.once:
                    break
                if rid is None:
                    time.sleep(1)
    except (WorkerBusy, WorkerLost) as exc:
        raise SystemExit(str(exc)) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
