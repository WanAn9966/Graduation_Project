"""Authorize evaluation snapshots and freeze independent scores before a run."""

import json
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, Row, text

from ..api.session import Actor
from ..domain.imports import Id, ImportFault, StoredStr, Text, _decimal
from .receipts import Command
from .snapshots import _check_numeric, load_snapshot


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Supported(_Record):
    status: Literal["supported"]
    basis: Text


class _Undetermined(_Record):
    status: Literal["undetermined"]


class _ReferenceItem(_Record):
    sub_id: Id
    point_id: Id
    score: StoredStr
    evidence: Annotated[_Supported | _Undetermined, Field(discriminator="status")]


class ReferenceCommand(_Record):
    request_id: Annotated[Id, StringConstraints(max_length=128)]
    items: list[_ReferenceItem]


class FreezeReceipt(BaseModel):
    snap_id: str
    frozen: int


def eval_scope(actor: Actor, snap_id: int, *, db: Connection,
               role: Literal["operator", "reviewer"], write: bool = False) -> Row:
    if actor.role != "teacher":
        raise HTTPException(404, "未找到评价快照")
    membership = {
        "operator": "created_by = :actor",
        "reviewer": "source->>'evaluation_reviewer' = :actor",
    }[role]
    lock = "UPDATE" if write else "SHARE"
    # A freeze and a pair enqueue take the same snapshot lock before checking their prerequisites.
    scope = db.execute(text(f"""
        SELECT snap_id, work_id, manifest->>'class_id' AS class_id,
               source->>'evaluation_reviewer' AS reviewer_id, created_by AS operator_id
        FROM snapshot
        WHERE snap_id = :snap AND dataset = 'eval' AND manifest->>'class_id' = :class_id
          AND source->>'evaluation_kind' = 'synthetic-v1'
          AND jsonb_typeof(source->'evaluation_reviewer') = 'string'
          AND source->>'evaluation_reviewer' <> created_by AND {membership}
        FOR {lock}
    """), dict(snap=snap_id, class_id=actor.class_id, actor=actor.user_id)).one_or_none()
    if scope is None:
        raise HTTPException(404, "未找到评价快照")
    assigned = db.scalar(text("""
        SELECT teacher_id FROM assignment
        WHERE work_id = :work AND teacher_id = :operator_id AND class_id = :class_id
        FOR SHARE
    """), dict(work=scope.work_id, operator_id=scope.operator_id, class_id=scope.class_id))
    if assigned is None:
        raise HTTPException(404, "未找到评价快照")
    members = dict(db.execute(text("""
        SELECT user_id, session_version FROM member
        WHERE user_id IN (:operator_id, :reviewer_id)
          AND class_id = :class_id AND role = 'teacher' AND enabled
        ORDER BY user_id FOR SHARE
    """), dict(operator_id=scope.operator_id, reviewer_id=scope.reviewer_id, class_id=scope.class_id)).all())
    if len(members) != 2 or members.get(actor.user_id) != actor.session_version:
        raise HTTPException(404, "未找到评价快照")
    return scope


def references_input(actor: Actor, snap_id: int, *, db: Connection) -> dict:
    scope = eval_scope(actor, snap_id, db=db, role="reviewer")
    batch = load_snapshot(db, scope.work_id, scope.snap_id, evaluation=True)
    items = []
    for (sub, pid), answer in batch.answers.items():
        if answer.status == "answered":
            criterion = batch.points[pid]
            items.append(dict(sub_id=sub, point_id=pid, question_id=criterion.question_id,
                              prompt=criterion.prompt, raw_value=answer.raw_value, process=answer.process,
                              standard=criterion.standard_raw, max_score=criterion.max_score_raw,
                              methods=[dict(concept_id=key, description=description)
                                       for key, description in criterion.methods]))
    return dict(snap_id=str(snap_id), items=items)


def require_frozen(db: Connection, scope: Row) -> None:
    complete = db.scalar(text("""
        SELECT count(*) FILTER (WHERE a.status = 'answered') > 0
            AND bool_and((a.status = 'answered') = (r.reviewer_id IS NOT NULL))
            AND bool_and(r.reference_score IS NULL OR r.reference_score <= p.max_score)
        FROM answer a
        JOIN point p USING (snap_id, point_id)
        LEFT JOIN teacher_ref r
          ON (r.snap_id, r.sub_id, r.point_id) = (a.snap_id, a.sub_id, a.point_id)
          AND r.reviewer_id = :reviewer
        WHERE a.snap_id = :snap
    """), dict(snap=scope.snap_id, reviewer=scope.reviewer_id))
    if not complete:
        raise HTTPException(409, "评价快照尚未冻结全部已答评分点的独立标注")


def freeze_reference(actor: Actor, snap_id: int, command: ReferenceCommand, *,
                     db: Connection) -> FreezeReceipt:
    items = sorted(command.items, key=lambda item: (item.sub_id, item.point_id))
    canonical = json.dumps([item.model_dump() for item in items], sort_keys=True,
                           ensure_ascii=False, separators=(",", ":"))
    identity = Command(actor.user_id, command.request_id, "eval-freeze-reference", str(snap_id),
                       "eval-v1:" + sha256(canonical.encode()).hexdigest())
    identity.lock(db)
    scope = eval_scope(actor, snap_id, db=db, role="reviewer", write=True)
    previous = identity.previous(db)
    if previous is not None:
        return FreezeReceipt.model_validate(previous)
    if db.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM teacher_ref WHERE snap_id = :snap)
            OR EXISTS (SELECT 1 FROM analysis_run WHERE snap_id = :snap)
    """), {"snap": snap_id}):
        raise HTTPException(409, "评价快照已冻结独立标注或已创建运行")
    batch = load_snapshot(db, scope.work_id, scope.snap_id, evaluation=True)
    expected = {key for key, answer in batch.answers.items() if answer.status == "answered"}
    keys = {(item.sub_id, item.point_id) for item in items}
    if not expected or keys != expected or len(items) != len(expected):
        raise HTTPException(422, "必须逐项提交全部已答评分点的独立标注，每项仅一次")
    rows = []
    for item in items:
        try:
            score = _decimal(item.score, "score")
            _check_numeric(score, "score")
        except ImportFault as exc:
            raise HTTPException(422, str(exc)) from None
        if not 0 <= score <= batch.points[item.point_id].max_score:
            raise HTTPException(422, "独立分数必须在零与评分点满分之间")
        rows.append(dict(snap=snap_id, sub=item.sub_id, point=item.point_id, reviewer=actor.user_id,
                         score=score, evidence=Jsonb(item.evidence.model_dump())))
    db.execute(text("""
        INSERT INTO teacher_ref (snap_id, sub_id, point_id, reviewer_id, reference_score, evidence)
        VALUES (:snap, :sub, :point, :reviewer, :score, :evidence)
    """), rows)
    receipt = FreezeReceipt(snap_id=str(snap_id), frozen=len(rows))
    identity.record(db, 201, receipt.model_dump())
    return receipt
