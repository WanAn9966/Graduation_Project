"""Freeze one confirmed revision and resolve reports through the assignment's current release."""

from decimal import Decimal
from typing import Annotated

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import StringConstraints
from sqlalchemy import Connection, text

from ..api.session import Actor
from ..domain.imports import Id
from . import drafts
from .access import require_work


class Publish(drafts.Request):
    expected_rev: drafts.Revision


class Practice(drafts.Form):
    point_id: Id
    release_no: drafts.Revision
    answer: Annotated[str, StringConstraints(pattern=r"^[+-]?[0-9]+(?:\.[0-9]+)?$")]


def _freeze_personal(db, row, batch, items, report):
    payloads = drafts.personal_payloads(batch, items, report)
    db.execute(text("""
        INSERT INTO personal_report(draft_id, snap_id, sub_id, payload)
        VALUES (:draft, :snap, :sub, :payload)
    """), [dict(draft=row.draft_id, snap=row.snap_id, sub=sub, payload=Jsonb(payload))
           for sub, payload in payloads.items()])
    written = db.scalars(text("""
        SELECT sub_id FROM personal_report WHERE draft_id=:draft AND snap_id=:snap
    """), dict(draft=row.draft_id, snap=row.snap_id))
    if set(written) != batch.students.keys():
        raise HTTPException(409, "个人报告写入不完整，请重新发布")


def _receipt(row):
    return dict(work_id=row.work_id, draft_id=str(row.draft_id), snap_id=str(row.snap_id),
                run_id=str(row.run_id), rev=row.rev, release_no=row.release_no,
                published_at=row.published_at.isoformat())


def publish(actor: Actor, draft_id: int, request: Publish, *, db: Connection) -> dict:
    """The request transaction owns the receipt, both report levels and the pointer switch."""
    if actor.role != "teacher":
        raise HTTPException(403, "仅任课教师可以发布")
    cmd, params = drafts._command(actor, request, "publish", [draft_id], db)
    row, pointers = drafts._draft(db, actor, draft_id, write=True)
    previous = cmd.previous(db)
    if previous is not None:
        return previous
    if row.state == "published" and row.rev == request.expected_rev:
        # A late retry, even after another correction, never changes the current version.
        result = _receipt(row)
        cmd.record(db, 201, result)
        return result

    drafts._active(row, pointers, request.expected_rev)
    base = drafts.current_base(db, row.work_id, row.base_draft_id, row.run_id, row.snap_id)
    batch, items = drafts._read_items(db, actor, row)
    if not drafts._checks(row, items)["can_publish"]:
        raise HTTPException(409, "请先补齐反馈并确认全部评分项和当前稿")
    report = drafts._report(batch, items)
    _freeze_personal(db, row, batch, items, report)
    release_no = 1 if base is None else base.release_no + 1
    released = db.execute(text("""
        UPDATE draft SET state='published', release_no=:version, published_at=clock_timestamp(),
                         class_report=:report
        WHERE draft_id=:draft
        RETURNING work_id, draft_id, snap_id, run_id, rev, release_no, published_at
    """), dict(draft=draft_id, version=release_no, report=Jsonb(report))).one()
    switched = db.execute(text("""
        UPDATE assignment SET current_release_id=:draft, active_draft_id=NULL
        WHERE work_id=:work AND active_draft_id=:draft
        RETURNING current_release_id, active_draft_id
    """), dict(work=row.work_id, draft=draft_id)).one_or_none()
    if switched != (draft_id, None):
        raise HTTPException(409, "发布版本未能切换，请重新核对当前稿")
    result = _receipt(released)
    drafts._event(db, cmd, params, draft_id, row.rev, after=result)
    cmd.record(db, 201, result)
    return result


# Every read resolves a single published version. No report is reconstructed from editable rows.
_CURRENT = """
    FROM assignment a
    JOIN draft d ON d.work_id=a.work_id AND d.draft_id=a.current_release_id AND d.state='published'
    JOIN snapshot s ON s.work_id=d.work_id AND s.snap_id=d.snap_id
        AND s.manifest->>'class_id'=a.class_id AND s.dataset IN ('demo','dev')
    JOIN analysis_run r ON r.run_id=d.run_id AND r.snap_id=d.snap_id AND r.work_id=d.work_id
        AND r.purpose='official' AND r.state='succeeded' AND (r.mode<>'replay' OR s.dataset='demo')
"""
_SCOPE = " WHERE a.work_id=:work AND a.class_id=:class_id"
_PERSONAL = _CURRENT + """
    JOIN personal_report p ON p.draft_id=d.draft_id AND p.snap_id=d.snap_id
    JOIN submission b ON b.snap_id=p.snap_id AND b.sub_id=p.sub_id
"""
_OWNER = """
    JOIN member m ON m.user_id=b.student_user_id AND m.student_code=b.student_code
        AND m.class_id=a.class_id AND m.enabled AND m.role='student'
        AND m.user_id=:uid AND m.session_version=:version
"""
_TEMPLATE = "mean_median_three_v1"
_TEMPLATE_PROMPT = "计算 2、4、9 的中位数。"


def current_release(db: Connection, work_id: str, class_id: str, *, include_report=False):
    """For the workspace or class report, after the caller locks the authorized assignment."""
    fields = "d.work_id, d.draft_id, d.snap_id, d.run_id, d.rev, d.release_no, d.published_at"
    if include_report:
        fields += ", d.class_report"
    row = db.execute(text("SELECT " + fields + _CURRENT + _SCOPE),
                     dict(work=work_id, class_id=class_id)).one_or_none()
    if row is None:
        return None
    result = _receipt(row)
    if include_report:
        result["report"] = row.class_report
    return result


def published_class(actor: Actor, work_id: str, *, db: Connection) -> dict:
    require_work(actor, work_id, "review", db=db, lock="read")
    result = current_release(db, work_id, actor.class_id, include_report=True)
    if result is None:
        raise HTTPException(404, "本作业尚无已发布的班级报告")
    return result


def _owner(actor: Actor) -> dict:
    if actor.role != "student":
        raise HTTPException(403, "请使用学生账号查询本人反馈")
    return dict(uid=actor.user_id, version=actor.session_version)


def _practice_templates(manifest: dict, items: list[dict]) -> dict:
    points = {point["point_id"]: point for point in manifest["points"]}
    matching_questions = {
        question["question_id"] for question in manifest["questions"]
        if question["kind"] == "numeric" and question["prompt"] == _TEMPLATE_PROMPT
    }
    templates = {}
    for item in items:
        point = points.get(item["point_id"])
        if (point and point.get("practice_template") == _TEMPLATE and point["standard"] == "4"
                and item["question_id"] == point["question_id"] in matching_questions
                and item["prompt"] == _TEMPLATE_PROMPT):
            templates[item["point_id"]] = _TEMPLATE
    return templates


def personal(actor: Actor, work_id: str, *, db: Connection, sub_id: str | None = None) -> dict:
    query = """
        SELECT d.release_no, d.published_at, p.payload,
            CASE WHEN s.dataset='demo' AND s.manifest->>'purpose'='design_example'
                 THEN s.manifest END AS template_manifest
    """ + _PERSONAL
    params = dict(work=work_id, class_id=actor.class_id)
    if sub_id is None:
        query += _OWNER + _SCOPE
        params.update(_owner(actor))
    else:
        require_work(actor, work_id, "review", db=db, lock="read")
        query += _SCOPE + " AND b.sub_id=:sub"
        params["sub"] = sub_id
    row = db.execute(text(query), params).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到可查看的已发布反馈")
    items = row.payload["items"]
    result = dict(work_id=work_id, release_no=row.release_no, published_at=row.published_at.isoformat(),
                  report=row.payload["report"], items=items)
    if row.template_manifest is not None:
        templates = _practice_templates(row.template_manifest, items)
        if templates:
            result["practice_templates"] = templates
            concepts = row.template_manifest["concepts"]
            result["concept_names"] = {item["concept_id"]: concepts[item["concept_id"]] for item in items}
    return result


def check_practice(actor: Actor, work_id: str, request: Practice, *, db: Connection) -> dict:
    row = db.execute(text("""
        SELECT d.release_no, p.payload->'items' AS items, criterion.standard
    """ + _PERSONAL + _OWNER + """
        LEFT JOIN point criterion ON criterion.snap_id=p.snap_id AND criterion.point_id=:point
            AND d.release_no=:release
    """ + _SCOPE), dict(work=work_id, class_id=actor.class_id, point=request.point_id,
                         release=request.release_no, **_owner(actor))).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到可查看的已发布反馈")
    if row.release_no != request.release_no:
        raise HTTPException(409, "反馈已更新，请重新加载后再补练")
    item = next((item for item in row.items if item["point_id"] == request.point_id), None)
    if row.standard is None or item is None or Decimal(item["score"]) >= Decimal(item["max_score"]):
        raise HTTPException(404, "未找到可补练的评分点")
    return {"correct": Decimal(request.answer) == row.standard}
