"""Teacher commands and read models for snapshot-bound analysis."""

import json
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator
from sqlalchemy import Connection, text

from ..agent.diagnosis import freeze_policy, frozen_policy, teacher_diagnosis
from ..agent.replay import SYNTHETIC_REPLAY, freeze_replay, replay_plan, teacher_replay
from ..agent.contracts import ToolDenied
from ..api.session import Actor
from ..domain.imports import Id, ImportFault
from ..domain.report import ScoreFault, summarize, verify_scores
from ..domain.scoring import InitialMark, score_point
from .access import require_work
from .receipts import Command
from .references import eval_scope, require_frozen
from .snapshots import load_snapshot

_STEPS = ["load", "score", "verify", "diagnose", "persist"]


class StartRun(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    request_id: Annotated[Id, StringConstraints(max_length=128)]
    snap_id: int = Field(gt=0, le=2**63 - 1)
    purpose: Literal["official", "experiment"]
    strategy: Literal["rule_only", "assisted"]
    mode: Literal["off", "replay", "live"]

    @field_validator("snap_id", mode="before", json_schema_input_type=(
        Annotated[int, Field(gt=0, le=2**63 - 1)] |
        Annotated[str, StringConstraints(pattern=r"^[0-9]{1,19}$")]
    ))
    @classmethod
    def parse_id(cls, value):
        if isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdecimal():
            return int(value)
        return value


class ExperimentPair(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    request_id: Annotated[Id, StringConstraints(max_length=128)]
    pair_id: Annotated[Id, StringConstraints(max_length=128)]


class PreviewItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    sub_id: Id
    point_id: Id


class Preview(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    items: list[PreviewItem] = Field(min_length=1)


class RunReceipt(BaseModel):
    run_id: str
    snap_id: str
    state: Literal["queued"]


class RunSummary(BaseModel):
    run_id: str
    snap_id: str
    state: str
    step: str
    done: int
    total: int
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    error: dict | None


def _authorized_snapshot(db: Connection, actor: Actor, snap_id: int):
    work_id = db.scalar(text("""
        SELECT work_id FROM snapshot WHERE snap_id=:snap AND dataset IN ('demo','dev')
    """), {"snap": snap_id})
    if work_id is None:
        raise HTTPException(404, "未找到作业快照")
    work = require_work(actor, work_id, "review", db=db, lock="read")
    snap = db.execute(text("""
        SELECT work_id, manifest_id, rule_version, dataset, check_level,
               manifest->'concepts' AS concepts,
               source->>'packet_digest' AS packet_digest,
               encode(sha256(convert_to(manifest::text, 'UTF8')), 'hex') AS manifest_digest
        FROM snapshot
        WHERE snap_id=:snap AND work_id=:work AND dataset IN ('demo','dev')
          AND manifest->>'class_id'=:class_id
    """), dict(snap=snap_id, work=work_id, class_id=work.class_id)).one_or_none()
    if snap is None:
        raise HTTPException(404, "未找到作业快照")
    return snap


def experiment_inputs(db: Connection, work_id: str, snap_id: int):
    """Read the plan inputs of an eval snapshot after its scope has been checked."""
    return db.execute(text("""
        SELECT s.work_id, manifest_id, rule_version, dataset, check_level,
               source->>'packet_digest' AS packet_digest,
               source->>'evaluation_kind' AS evaluation_kind,
               encode(sha256(convert_to(manifest::text, 'UTF8')), 'hex') AS manifest_digest
        FROM snapshot s JOIN assignment w USING (work_id)
        WHERE s.snap_id=:snap AND s.work_id=:work AND s.dataset='eval'
          AND s.manifest->>'class_id'=w.class_id
    """), dict(snap=snap_id, work=work_id)).one_or_none()


def review_inputs(actor: Actor, snap_id: int, *, db: Connection) -> dict:
    snap = _authorized_snapshot(db, actor, snap_id)
    batch = load_snapshot(db, snap.work_id, snap_id)
    return dict(
        work_id=batch.work_id, snap_id=str(snap_id),
        concepts={p.concept_id: snap.concepts[p.concept_id] for p in batch.points.values()},
        points=[dict(point_id=pid, question_id=p.question_id, concept_id=p.concept_id,
                     prompt=p.prompt, standard=p.standard_raw, max_score=p.max_score_raw)
                for pid, p in batch.points.items()],
        submissions=[dict(sub_id=sub, student_code=code) for sub, code in batch.students.items()],
        answers=[dict(sub_id=sub, point_id=pid, status=a.status, raw_value=a.raw_value, process=a.process)
                 for (sub, pid), a in batch.answers.items()],
    )


def preview(actor: Actor, snap_id: int, selection: Preview, *, db: Connection) -> dict:
    snap = _authorized_snapshot(db, actor, snap_id)
    batch = load_snapshot(db, snap.work_id, snap_id)
    keys = [(i.sub_id, i.point_id) for i in selection.items]
    if len(set(keys)) != len(keys) or not set(keys) <= batch.answers.keys():
        raise ImportFault("试批项重复或不属于该快照")
    items = []
    for key in keys:
        sub, pid = key
        answer, point = batch.answers[key], batch.points[pid]
        mark = score_point(batch, key)
        items.append(dict(sub_id=sub, point_id=pid, student_code=batch.students[sub],
                          question_id=point.question_id, concept_id=point.concept_id,
                          status=answer.status, raw_value=answer.raw_value, process=answer.process,
                          prompt=point.prompt, standard=point.standard_raw, max_score=point.max_score_raw,
                          score=format(mark.score, "f"), basis=mark.basis))
    return dict(snap_id=str(snap_id), rule_version=batch.rule_version, items=items)


def start_run(actor: Actor, command: StartRun, *, db: Connection) -> RunReceipt:
    params = command.model_dump(exclude={"request_id"})
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"))
    cmd = Command(actor.user_id, command.request_id, "start", str(command.snap_id),
                  "run-v1:" + sha256(canonical.encode()).hexdigest())
    cmd.lock(db)
    snap = _authorized_snapshot(db, actor, command.snap_id)
    previous = cmd.previous(db)
    if previous is not None:
        return RunReceipt.model_validate(previous)
    replay = (command.strategy, command.mode) == ("assisted", "replay")
    if (command.purpose != "official" or (replay and snap.dataset != "demo")
            or (not replay and (command.strategy, command.mode) != ("rule_only", "off"))):
        raise HTTPException(422, "仅支持规则评分或模拟样本的离线回放。")
    batch = load_snapshot(db, snap.work_id, command.snap_id) if replay else None
    plan, versions, policy = _freeze_inputs(db, snap, command.snap_id)
    if replay:
        _freeze_replay(batch, policy, plan, versions)
    run_id = _enqueue(db, snap.work_id, actor.user_id, command.request_id, params, plan, versions)
    receipt = RunReceipt(run_id=str(run_id), snap_id=str(command.snap_id), state="queued")
    cmd.record(db, 202, receipt.model_dump())
    return receipt


def _freeze_inputs(db, snap, snap_id):
    total = db.scalar(text("SELECT count(*) FROM answer WHERE snap_id=:snap"), {"snap": snap_id})
    if not total or not snap.packet_digest or snap.rule_version != "numeric-v1":
        raise ImportFault("快照缺少完整的作答、来源或评分规则")
    plan = dict(scope="all", total=total, model_calls=0, steps=_STEPS,
                packet_digest=snap.packet_digest, manifest_digest=snap.manifest_digest)
    versions = dict(plan="full-v2", rule=snap.rule_version, scoring="numeric-v1", report="coverage-v1")
    try:
        policy = freeze_policy(plan, versions)
    except (OSError, UnicodeError, ImportFault, ToolDenied):
        raise HTTPException(503, "无法加载诊断规则，任务未入队。请检查服务端规则包。") from None
    return plan, versions, policy


def _freeze_replay(batch, policy, plan, versions, *, evaluation_kind=None):
    try:
        freeze_replay(batch, policy, plan, versions, evaluation_kind=evaluation_kind)
    except (OSError, UnicodeError, ImportFault, ToolDenied):
        raise HTTPException(503, "无法加载诊断规则，任务未入队。请检查服务端规则包。") from None


def _enqueue(db, work_id, actor_id, request_id, params, plan, versions):
    return db.scalar(text("""
        INSERT INTO analysis_run (work_id, snap_id, actor_id, request_id, params, purpose,
                                  strategy, mode, pair_id, reviewer_id,
                                  state, step, done, total, progress_log, plan, versions)
        VALUES (:work, :snap_id, :actor, :request, :params, :purpose, :strategy, :mode,
                :pair_id, :reviewer_id, 'queued',
                'queued', 0, :total, jsonb_build_array(jsonb_build_object(
                    'step','queued','at',clock_timestamp(),'done',0)), :plan, :versions)
        RETURNING run_id
    """), dict(pair_id=None, reviewer_id=None) | params | dict(
        work=work_id, actor=actor_id, request=request_id, params=Jsonb(params),
        total=plan["total"], plan=Jsonb(plan), versions=Jsonb(versions)))


def start_experiment_pair(actor: Actor, snap_id: int, request: ExperimentPair, *,
                          db: Connection) -> dict:
    digest = sha256(request.pair_id.encode("utf-8")).hexdigest()
    cmd = Command(actor.user_id, request.request_id, "eval-pair", str(snap_id), "eval-pair-v1:" + digest)
    cmd.lock(db)
    scope = eval_scope(actor, snap_id, db=db, role="operator", write=True)
    require_frozen(db, scope)
    previous = cmd.previous(db)
    if previous is not None:
        return previous
    # Whitespace reserves a namespace outside all user-supplied request IDs.
    rule_request = f"eval-pair rule_only {request.request_id}"
    assisted_request = f"eval-pair assisted {request.request_id}"
    if db.scalar(text("""
        SELECT 1 FROM analysis_run
        WHERE (snap_id=:snap AND pair_id=:pair)
           OR (actor_id=:actor AND request_id IN (:rule, :assisted))
        LIMIT 1
    """), dict(snap=snap_id, pair=request.pair_id, actor=actor.user_id,
               rule=rule_request, assisted=assisted_request)):
        raise HTTPException(409, "该实验配对号或请求号已使用")
    snap = experiment_inputs(db, scope.work_id, snap_id)
    if snap is None or snap.evaluation_kind != SYNTHETIC_REPLAY:
        raise HTTPException(409, "实验回放需要服务端合成评测快照")
    batch = load_snapshot(db, scope.work_id, snap_id, evaluation=True)
    plan, versions, policy = _freeze_inputs(db, snap, snap_id)
    assisted_plan, assisted_versions = plan.copy(), versions.copy()
    _freeze_replay(batch, policy, assisted_plan, assisted_versions, evaluation_kind=snap.evaluation_kind)
    receipt = dict(snap_id=str(snap_id), pair_id=request.pair_id, runs=[])
    arms = (("rule_only", "off", rule_request, plan, versions),
            ("assisted", "replay", assisted_request, assisted_plan, assisted_versions))
    for strategy, mode, internal_id, pinned_plan, pinned_versions in arms:
        params = dict(snap_id=snap_id, purpose="experiment", strategy=strategy, mode=mode,
                      pair_id=request.pair_id, reviewer_id=scope.reviewer_id)
        run_id = _enqueue(db, scope.work_id, scope.operator_id, internal_id, params,
                          pinned_plan, pinned_versions)
        receipt["runs"].append(dict(run_id=str(run_id), strategy=strategy, mode=mode))
    cmd.record(db, 202, receipt)
    return receipt


def _summary(row) -> RunSummary:
    return RunSummary(run_id=str(row.run_id), snap_id=str(row.snap_id), state=row.state,
                      step=row.step, done=row.done, total=row.total, error=row.error,
                      created_at=row.created_at, started_at=row.started_at, ended_at=row.ended_at)


def latest_run(db: Connection, work_id: str, snap_id: int) -> RunSummary | None:
    """Called after workspace has authorized and scoped this snapshot."""
    row = db.execute(text("""
        SELECT run_id, snap_id, state, step, done, total, error, created_at, started_at, ended_at
        FROM analysis_run WHERE work_id=:work AND snap_id=:snap AND purpose='official'
        ORDER BY created_at DESC, run_id DESC LIMIT 1
    """), dict(work=work_id, snap=snap_id)).one_or_none()
    return _summary(row) if row is not None else None


def valid_frozen_inputs(run, snap, *, failed: bool = False) -> bool:
    plan, versions = run.plan, run.versions
    if not isinstance(plan, dict) or not isinstance(versions, dict):
        return False
    version = versions.get("plan")
    evaluation = run.purpose == "experiment"
    if evaluation:
        if (snap.dataset != "eval" or snap.evaluation_kind != SYNTHETIC_REPLAY
                or version not in ("full-v2", "full-v3") or frozen_policy(run) is None):
            return False
    elif snap.dataset not in ("demo", "dev"):
        return False
    if (run.strategy, run.mode) == ("assisted", "replay"):
        if (not evaluation and snap.dataset != "demo") or version != "full-v3":
            return False
    elif (run.strategy, run.mode) == ("rule_only", "off") and version in ("full-v1", "full-v2"):
        for field in ("model_calls", "method_limit"):
            if version == "full-v1" and field == "method_limit" and field not in plan:
                continue
            if type(plan.get(field)) is not int or plan[field] != 0:
                return False
    else:
        return False
    steps = ["load", "score", "verify", "persist"] if version == "full-v1" else _STEPS
    if (plan.get("scope") != "all" or plan.get("steps") != steps
            or type(plan.get("total")) is not int or plan["total"] != run.total
            or versions.get("report") != "coverage-v1"
            or versions.get("scoring") != "numeric-v1" or not versions.get("rule")
            or not plan.get("packet_digest") or (version != "full-v1" and not plan.get("manifest_digest"))):
        return False
    # A changed snapshot may be the cause of failure. Keep its failure summary readable.
    return failed or (versions["rule"] == snap.rule_version and plan["packet_digest"] == snap.packet_digest
                      and (version == "full-v1" or plan["manifest_digest"] == snap.manifest_digest))


def _run_row(db: Connection, run_id: int, purpose: str):
    return db.execute(text("""
        SELECT run_id, work_id, snap_id, state, step, done, total, error, created_at, started_at,
               ended_at, purpose, strategy, mode, pair_id, plan, versions, progress_log
        FROM analysis_run WHERE run_id=:run AND purpose=:purpose
    """), dict(run=run_id, purpose=purpose)).one_or_none()


def read_run(actor: Actor, run_id: int, *, db: Connection) -> dict:
    row = _run_row(db, run_id, "official")
    if row is None:
        raise HTTPException(404, "未找到分析运行")
    snap = _authorized_snapshot(db, actor, row.snap_id)
    return _verified_run(db, row, snap)


def read_verified_experiment(db: Connection, run_id: int, snap_id: int) -> dict:
    """Internal projection for a caller that has already authorized the evaluation scope."""
    row = _run_row(db, run_id, "experiment")
    if row is None or row.snap_id != snap_id:
        raise HTTPException(404, "未找到实验运行")
    snap = experiment_inputs(db, row.work_id, snap_id)
    if snap is None:
        raise HTTPException(404, "未找到实验快照")
    try:
        return _verified_run(db, row, snap, evaluation=True) | {"pair_id": row.pair_id}
    except ImportFault:
        raise HTTPException(409, "实验输入与快照不一致") from None


def _verified_run(db: Connection, row, snap, *, evaluation: bool = False) -> dict:
    replay = (row.strategy, row.mode) == ("assisted", "replay")
    if not valid_frozen_inputs(row, snap, failed=row.state == "failed"):
        raise HTTPException(409, "运行计划或输入版本与快照不一致")
    public_plan = {k: v for k, v in row.plan.items() if k in (
        "scope", "total", "model_calls", "method_limit", "steps", "packet_digest",
        "manifest_digest", "policy_digest",
        "request_limit", "point_limit", "request_seconds", "point_seconds", "run_seconds",
        "eligible_points", "replay_digest",
    )}
    result = dict(**_summary(row).model_dump(), work_id=row.work_id, manifest_id=snap.manifest_id,
                  dataset=snap.dataset, check_level=snap.check_level, purpose=row.purpose,
                  strategy=row.strategy, mode=row.mode, plan=public_plan, versions=row.versions,
                  progress_log=row.progress_log, marks=[], report=None)
    if row.state != "succeeded":
        return result

    batch = load_snapshot(db, row.work_id, row.snap_id, evaluation=evaluation)
    records = db.execute(text("""
        SELECT sub_id, point_id, score, basis, outcome, candidate, trace
        FROM mark WHERE run_id=:run AND snap_id=:snap
    """), dict(run=row.run_id, snap=row.snap_id))
    stored = {(m.sub_id, m.point_id): m for m in records}
    if stored.keys() != batch.answers.keys() or len(stored) != row.total:
        raise HTTPException(409, "初判明细与快照不一致")
    marks = [InitialMark(*key, stored[key].score, stored[key].basis) for key in batch.answers]
    policy = frozen_policy(row)
    try:
        reports = summarize(batch, marks)
        verify_scores(batch, marks, reports)
        if replay:
            replay_plan(row, batch, policy, historical=True, evaluation=evaluation)
        project = teacher_replay if replay else teacher_diagnosis
        decisions = {m.key: project(row, batch, m, stored[m.key], policy) for m in marks}
    except (ScoreFault, ImportFault, ToolDenied, ValidationError):
        raise HTTPException(409, "初判结果与快照不一致") from None
    for key, answer in batch.answers.items():
        m = stored[key]
        point = batch.points[m.point_id]
        result["marks"].append(dict(sub_id=m.sub_id, point_id=m.point_id,
                                    question_id=point.question_id,
                                    student_code=batch.students[m.sub_id], concept_id=point.concept_id,
                                    status=answer.status, max_score=point.max_score_raw,
                                    score=format(m.score, "f"), basis=m.basis,
                                    **decisions[key]))
    # Submission and concept ids are user data, including legitimate "_sa" prefixes.
    result["report"] = jsonable_encoder(asdict(reports), sqlalchemy_safe=False,
                                        custom_encoder={Decimal: lambda d: format(d, "f")})
    return result
