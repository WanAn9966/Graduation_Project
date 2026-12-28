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
from ..agent.replay import freeze_replay, replay_plan, teacher_replay
from ..agent.contracts import ToolDenied
from ..api.session import Actor
from ..domain.imports import Id, ImportFault
from ..domain.report import ScoreFault, summarize, verify_scores
from ..domain.scoring import InitialMark, score_point
from .access import require_work
from .receipts import Command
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
    work_id = db.scalar(text("SELECT work_id FROM snapshot WHERE snap_id=:snap"), {"snap": snap_id})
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
    total = db.scalar(text("SELECT count(*) FROM answer WHERE snap_id=:snap"), {"snap": command.snap_id})
    if not total or not snap.packet_digest or snap.rule_version != "numeric-v1":
        raise ImportFault("快照缺少完整的作答、来源或评分规则")
    plan = dict(scope="all", total=total, model_calls=0, steps=_STEPS,
                packet_digest=snap.packet_digest, manifest_digest=snap.manifest_digest)
    versions = dict(plan="full-v2", rule=snap.rule_version, scoring="numeric-v1", report="coverage-v1")
    batch = load_snapshot(db, snap.work_id, command.snap_id) if replay else None
    try:
        policy = freeze_policy(plan, versions)
        if replay:
            freeze_replay(batch, policy, plan, versions)
    except (OSError, UnicodeError, ImportFault, ToolDenied):
        raise HTTPException(503, "无法加载诊断规则，任务未入队。请检查服务端规则包。") from None
    run_id = db.scalar(text("""
        INSERT INTO analysis_run (work_id, snap_id, actor_id, request_id, params, purpose,
                                  strategy, mode, state, step, done, total, progress_log, plan, versions)
        VALUES (:work, :snap_id, :actor, :request, :params, :purpose, :strategy, :mode, 'queued',
                'queued', 0, :total, jsonb_build_array(jsonb_build_object(
                    'step','queued','at',clock_timestamp(),'done',0)), :plan, :versions)
        RETURNING run_id
    """), dict(**params, work=snap.work_id, actor=actor.user_id, request=command.request_id,
               params=Jsonb(params), total=total, plan=Jsonb(plan), versions=Jsonb(versions)))
    receipt = RunReceipt(run_id=str(run_id), snap_id=str(command.snap_id), state="queued")
    cmd.record(db, 202, receipt.model_dump())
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
    if (run.strategy, run.mode) == ("assisted", "replay"):
        if snap.dataset != "demo" or version != "full-v3":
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


def read_run(actor: Actor, run_id: int, *, db: Connection) -> dict:
    row = db.execute(text("""
        SELECT run_id, work_id, snap_id, state, step, done, total, error, created_at, started_at,
               ended_at, purpose, strategy, mode, plan, versions, progress_log
        FROM analysis_run WHERE run_id=:run AND purpose='official'
    """), {"run": run_id}).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到分析运行")
    snap = _authorized_snapshot(db, actor, row.snap_id)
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

    batch = load_snapshot(db, row.work_id, row.snap_id)
    records = db.execute(text("""
        SELECT sub_id, point_id, score, basis, outcome, candidate, trace
        FROM mark WHERE run_id=:run AND snap_id=:snap
    """), dict(run=run_id, snap=row.snap_id))
    stored = {(m.sub_id, m.point_id): m for m in records}
    if stored.keys() != batch.answers.keys() or len(stored) != row.total:
        raise HTTPException(409, "初判明细与快照不一致")
    marks = [InitialMark(*key, stored[key].score, stored[key].basis) for key in batch.answers]
    policy = frozen_policy(row)
    try:
        reports = summarize(batch, marks)
        verify_scores(batch, marks, reports)
        if replay:
            replay_plan(row, batch, policy, historical=True)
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
