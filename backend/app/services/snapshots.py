"""Freeze validated inputs in the caller's transaction and read them by assignment."""

from decimal import Decimal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, text

from ..domain.imports import ImportFault, Manifest, Packet, ValidBatch, validate
from .receipts import packet_digest


class SnapshotReceipt(BaseModel):
    snap_id: str
    work_id: str
    manifest_id: str
    rule_version: str
    check_level: str
    dataset: str
    submissions: int
    questions: int
    points: int
    answers: int
    answered: int
    blank: int
    unsubmitted: int | None


def _lock_students(db: Connection, batch: ValidBatch) -> dict[str, str]:
    rows = db.execute(text("""
        SELECT m.student_code, m.user_id
        FROM member m JOIN assignment w ON w.class_id = m.class_id
        WHERE w.work_id = :work AND m.class_id = :class_id
          AND m.role = 'student' AND m.enabled AND m.student_code = ANY(:codes)
        ORDER BY m.user_id FOR SHARE OF m
    """), {"work": batch.work_id, "class_id": batch.class_id, "codes": list(batch.students.values())})
    users = dict(rows.all())
    for sub_id, code in batch.students.items():
        if code not in users:
            raise ImportFault(f"submissions[{sub_id}].student_code 未绑定本班启用的学生账号")
    # The same manifest may be corrected, but it cannot silently relabel old submissions.
    history = db.execute(text("""
        SELECT DISTINCT b.sub_id, b.student_code, b.student_user_id
        FROM snapshot s JOIN submission b USING (snap_id)
        WHERE s.work_id = :work AND s.manifest_id = :manifest
          AND s.manifest->>'class_id' = :class_id AND s.dataset <> 'eval'
    """), {"work": batch.work_id, "manifest": batch.manifest_id, "class_id": batch.class_id})
    for sub, code, user in history:
        if ((sub in batch.students and batch.students[sub] != code)
                or (code in users and users[code] != user)):
            raise ImportFault(f"submissions[{sub}].student_code 与历史清单绑定冲突，请核对账号")
    return users


def _check_numeric(value: Decimal, field: str) -> None:
    # Limits of an unconstrained PostgreSQL numeric column, before the driver encodes it.
    if value.adjusted() >= 131072 or value.as_tuple().exponent < -16383:
        raise ImportFault(f"{field} 超出 PostgreSQL 数值范围")


def save_snapshot(db: Connection, *, actor_id: str, manifest: Manifest, packet: Packet,
                  batch: ValidBatch, dataset: str) -> int:
    for pid, point in batch.points.items():
        _check_numeric(point.standard, f"points[{pid}].standard")
        _check_numeric(point.max_score, f"points[{pid}].max_score")
    for key, answer in batch.answers.items():
        if answer.value_num is not None:
            _check_numeric(answer.value_num, f"answers[{key}].raw_value")
    users = _lock_students(db, batch)
    source = {
        "manifest": manifest.source, "packet": packet.source, "schema_version": packet.schema_version,
        "packet_digest": packet_digest(packet), "submission_ids": list(batch.students),
    }
    snap_id = db.execute(text("""
        INSERT INTO snapshot (work_id, manifest_id, rule_version, check_level, dataset,
                              manifest, source, created_by)
        VALUES (:work, :manifest_id, :rule, :level, :dataset, :manifest, :source, :actor)
        RETURNING snap_id
    """), dict(work=batch.work_id, manifest_id=batch.manifest_id, rule=batch.rule_version,
               level=batch.check_level, dataset=dataset, manifest=Jsonb(manifest.model_dump()),
               source=Jsonb(source), actor=actor_id)).scalar_one()
    db.execute(text("""
        INSERT INTO point (snap_id, point_id, question_id, concept_id, standard, max_score, methods)
        VALUES (:snap, :point, :question, :concept, :standard, :maximum, :methods)
    """), [
        dict(snap=snap_id, point=pid, question=p.question_id, concept=p.concept_id,
             standard=p.standard, maximum=p.max_score,
             methods=Jsonb([{"concept_id": k, "description": d} for k, d in p.methods])
             if p.methods else None)
        for pid, p in batch.points.items()
    ])
    db.execute(text("""
        INSERT INTO submission (snap_id, sub_id, student_code, student_user_id)
        VALUES (:snap, :sub, :code, :user)
    """), [
        dict(snap=snap_id, sub=sub, code=code, user=users[code])
        for sub, code in batch.students.items()
    ])
    db.execute(text("""
        INSERT INTO answer (snap_id, sub_id, point_id, status, raw_value, value_num, process)
        VALUES (:snap, :sub, :point, :status, :raw, :value, :process)
    """), [
        dict(snap=snap_id, sub=sub, point=pid, status=a.status, raw=a.raw_value,
             value=a.value_num, process=a.process)
        for (sub, pid), a in batch.answers.items()
    ])
    return snap_id


def load_snapshot(db: Connection, work_id: str, snap_id: int, *, evaluation: bool = False) -> ValidBatch:
    params = {"work": work_id, "snap": snap_id, "evaluation": evaluation}
    snapshot = db.execute(text("""
        SELECT manifest_id, rule_version, check_level, manifest, source
        FROM snapshot s JOIN assignment w USING (work_id)
        WHERE work_id = :work AND snap_id = :snap AND (dataset = 'eval') = :evaluation
          AND s.manifest->>'class_id' = w.class_id
    """), params).one_or_none()
    if snapshot is None:
        raise ImportFault("未找到作业快照")

    fault = "作业快照完整性校验失败"
    source = snapshot.source
    if not isinstance(source, dict) or not isinstance(source.get("submission_ids"), list):
        raise ImportFault(fault)
    order = source["submission_ids"]
    codes = dict(db.execute(text("""
        SELECT sub_id, student_code FROM submission WHERE snap_id = :snap
    """), params).all())
    if not all(isinstance(sub, str) for sub in order) or set(order) != codes.keys():
        raise ImportFault(fault)

    answers = {sub: [] for sub in codes}
    numbers = {}
    for a in db.execute(text("""
        SELECT sub_id, point_id, status, raw_value, value_num, process
        FROM answer WHERE snap_id = :snap
    """), params):
        if a.sub_id not in answers:
            raise ImportFault(fault)
        answers[a.sub_id].append(dict(point_id=a.point_id, status=a.status,
                                      raw_value=a.raw_value, process=a.process))
        numbers[a.sub_id, a.point_id] = a.value_num

    # Only source records the order of submissions absent from an incomplete manifest.
    try:
        manifest = Manifest.model_validate(snapshot.manifest)
        packet = Packet(
            work_id=work_id, manifest_id=snapshot.manifest_id,
            schema_version=source["schema_version"], source=source["packet"],
            submissions=[dict(sub_id=sub, student_code=codes[sub], answers=answers[sub])
                         for sub in order],
        )
        batch = validate(manifest, packet, independent=snapshot.check_level == "independent", historical=True)
    except (KeyError, ValidationError, ImportFault):
        raise ImportFault(fault) from None
    if (source.get("manifest") != manifest.source or source.get("packet_digest") != packet_digest(packet)
            or snapshot.rule_version != batch.rule_version or snapshot.check_level != batch.check_level
            or order != list(batch.students)
            or numbers != {key: answer.value_num for key, answer in batch.answers.items()}):
        raise ImportFault(fault)

    points = {p.point_id: p for p in db.execute(text("""
        SELECT point_id, question_id, concept_id, standard, max_score, methods
        FROM point WHERE snap_id = :snap
    """), params)}
    if points.keys() != batch.points.keys():
        raise ImportFault(fault)
    for pid, criterion in batch.points.items():
        point = points[pid]
        methods = [dict(concept_id=k, description=d) for k, d in criterion.methods]
        if (point.question_id != criterion.question_id or point.concept_id != criterion.concept_id
                or point.standard != criterion.standard or point.max_score != criterion.max_score
                or point.methods != (methods if methods else None)):
            raise ImportFault(fault)
    return batch


def snapshot_summary(db: Connection, work_id: str, snap_id: int | None = None) -> SnapshotReceipt | None:
    row = db.execute(text("""
        WITH selected AS (
            SELECT snap_id, work_id, manifest_id, rule_version, check_level, dataset, manifest
            FROM snapshot s JOIN assignment w USING (work_id)
            WHERE work_id = :work AND dataset <> 'eval'
              AND s.manifest->>'class_id' = w.class_id
              AND (CAST(:snap AS bigint) IS NULL OR snap_id = :snap)
            ORDER BY snap_id DESC LIMIT 1
        )
        SELECT CAST(s.snap_id AS text) AS snap_id, s.work_id, s.manifest_id, s.rule_version,
               s.check_level, s.dataset, b.submissions, p.questions, p.points,
               a.answers, a.answered, a.blank,
               CASE WHEN s.check_level = 'independent'
                    THEN jsonb_array_length(s.manifest->'roster') - b.submissions END AS unsubmitted
        FROM selected s
        CROSS JOIN LATERAL (
            SELECT count(*) AS submissions FROM submission WHERE snap_id = s.snap_id
        ) b
        CROSS JOIN LATERAL (
            SELECT count(DISTINCT question_id) AS questions, count(*) AS points
            FROM point WHERE snap_id = s.snap_id
        ) p
        CROSS JOIN LATERAL (
            SELECT count(*) AS answers, count(*) FILTER (WHERE status = 'answered') AS answered,
                   count(*) FILTER (WHERE status = 'blank') AS blank
            FROM answer WHERE snap_id = s.snap_id
        ) a
    """), {"work": work_id, "snap": snap_id}).mappings().one_or_none()
    return SnapshotReceipt(**row) if row is not None else None
