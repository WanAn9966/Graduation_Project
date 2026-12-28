"""Internal review of experimental marks through an authorized blind batch."""

from types import SimpleNamespace

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from ..api.session import Actor
from .drafts import Change, UNKNOWN_DIAGNOSIS, _event, _patch, _verify_item


_EDIT_FIELDS = ("score", "public_basis", "diagnosis", "diagnosis_unknown", "advice", "ever_adjusted")


def _draft(db: Connection, run_id: int, *, lock: bool = False):
    query = "SELECT draft_id, rev, state, base_draft_id FROM draft WHERE run_id=:run"
    drafts = db.execute(text(query + (" FOR UPDATE" if lock else "")), dict(run=run_id)).all()
    if not drafts:
        return None
    if len(drafts) != 1 or drafts[0].state != "reviewing" or drafts[0].base_draft_id is not None:
        raise HTTPException(409, "实验稿状态或数量不一致")
    return drafts[0]


def _item(db, run_id, sub_id, point_id, draft):
    row = db.execute(text("""
        SELECT a.status, p.max_score, m.score AS initial_score, m.basis, m.candidate,
               i.draft_id, i.score, i.public_basis, i.diagnosis, i.advice, i.ever_adjusted, i.item_rev
        FROM analysis_run r
        JOIN mark m ON m.run_id=r.run_id AND m.snap_id=r.snap_id
        JOIN answer a ON a.snap_id=m.snap_id AND a.sub_id=m.sub_id AND a.point_id=m.point_id
        JOIN point p ON p.snap_id=a.snap_id AND p.point_id=a.point_id
        LEFT JOIN draft_item i ON i.draft_id=:draft AND i.run_id=m.run_id
            AND i.sub_id=m.sub_id AND i.point_id=m.point_id
        WHERE r.run_id=:run AND r.purpose='experiment' AND r.state='succeeded'
            AND m.sub_id=:sub AND m.point_id=:point AND a.status='answered'
    """), dict(run=run_id, sub=sub_id, point=point_id,
               draft=draft.draft_id if draft is not None else None)).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到实验作答评分项")
    mark = dict(status=row.status, max_score=format(row.max_score, "f"),
                score=format(row.initial_score, "f"), candidate=row.candidate)
    if draft is None:
        return dict(mark, public_basis=row.basis, diagnosis=row.candidate, diagnosis_unknown=False,
                    advice=row.candidate["advice"] if row.candidate is not None else None,
                    ever_adjusted=False)
    if row.draft_id is None:
        raise HTTPException(409, "实验稿缺少评分项")
    _verify_item(draft, row, mark)
    unknown = row.diagnosis == UNKNOWN_DIAGNOSIS
    return dict(mark, score=format(row.score, "f"), public_basis=row.public_basis,
                diagnosis=None if unknown else row.diagnosis, diagnosis_unknown=unknown,
                advice=row.advice, ever_adjusted=row.ever_adjusted)


def read_blind_edit(db: Connection, run_id: int, sub_id: str, point_id: str) -> dict:
    """The caller has resolved the authorized token and pinned the batch phase."""
    item = _item(db, run_id, sub_id, point_id, _draft(db, run_id))
    diagnosis = item["diagnosis"]
    return dict(score=item["score"], public_basis=item["public_basis"],
                diagnosis=dict(category=diagnosis["category"], quote=diagnosis["evidence"]["quote"])
                if diagnosis is not None else None,
                diagnosis_unknown=item["diagnosis_unknown"], advice=item["advice"])


def edit_blind_item(actor: Actor, db: Connection, run_id: int, sub_id: str, point_id: str,
                    change: Change, request_id: str) -> bool:
    """The caller owns the batch lock, request receipt and batch version check."""
    run = db.execute(text("""
        SELECT work_id, snap_id, total FROM analysis_run
        WHERE run_id=:run AND purpose='experiment' AND state='succeeded' AND reviewer_id=:reviewer
        FOR UPDATE
    """), dict(run=run_id, reviewer=actor.user_id)).one_or_none()
    if run is None:
        raise HTTPException(404, "未找到实验运行")
    if change.score is not None and not actor.can_adjust:
        raise HTTPException(403, "未获准改分")
    draft = _draft(db, run_id, lock=True)
    item = _item(db, run_id, sub_id, point_id, draft)
    params = change.model_dump(exclude={"request_id"}, exclude_unset=True)
    changed = _patch(actor, item, params)
    before, after = ({key: data[key] for key in _EDIT_FIELDS} for data in (item, changed))
    if before == after:
        return False

    if draft is None:
        draft_id = db.scalar(text("""
            INSERT INTO draft(work_id,snap_id,run_id,state)
            VALUES (:work,:snap,:run,'reviewing') RETURNING draft_id
        """), dict(work=run.work_id, snap=run.snap_id, run=run_id))
        copied = db.execute(text("""
            INSERT INTO draft_item(draft_id,sub_id,point_id,run_id,score,public_basis,diagnosis,advice)
            SELECT :draft, sub_id, point_id, run_id, score, basis, candidate, candidate->>'advice'
            FROM mark WHERE run_id=:run AND snap_id=:snap
        """), dict(draft=draft_id, run=run_id, snap=run.snap_id))
        if copied.rowcount != run.total:
            raise HTTPException(409, "初判明细与实验运行不一致")
        rev = 2
    else:
        draft_id, rev = draft.draft_id, draft.rev + 1

    diagnosis = UNKNOWN_DIAGNOSIS if after["diagnosis_unknown"] else after["diagnosis"]
    db.execute(text("""
        UPDATE draft_item SET score=:score, public_basis=:public_basis, diagnosis=:diagnosis,
            advice=:advice, ever_adjusted=:ever_adjusted, item_rev=:rev, ok_rev=NULL
        WHERE draft_id=:draft AND sub_id=:sub AND point_id=:point
    """), dict(after, draft=draft_id, sub=sub_id, point=point_id, rev=rev,
               diagnosis=Jsonb(diagnosis) if diagnosis is not None else None))
    db.execute(text("UPDATE draft SET rev=:rev WHERE draft_id=:draft"), dict(draft=draft_id, rev=rev))
    event = SimpleNamespace(actor_id=actor.user_id, request_id=request_id, action="edit")
    _event(db, event, dict(params, sub_id=sub_id, point_id=point_id), draft_id, rev,
           before=before, after=after, reason=change.reason)
    return True
