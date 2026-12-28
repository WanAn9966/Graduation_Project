"""Review commands, in the same transaction as the receipt, active pointer and audit event."""

import json
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Connection, text

from ..api.session import Actor
from ..domain.imports import Id, Text
from ..domain.report import ScoreFault, summarize
from ..domain.scoring import InitialMark
from .access import require_work
from .receipts import Command
from .runs import read_run
from .snapshots import load_snapshot


Number = Annotated[Id, StringConstraints(pattern=r"^[1-9][0-9]{0,18}$"), Field(max_length=19)]
Revision = Annotated[int, Field(gt=0, le=2147483647)]
Note = Annotated[Text, StringConstraints(max_length=4000)]
Score = Annotated[str, StringConstraints(pattern=r"^[0-9]+(?:\.[0-9]+)?$", max_length=256)]
UNKNOWN_DIAGNOSIS = {"source": "teacher", "decision": "unknown"}
_PUBLIC_FIELDS = (
    "point_id", "question_id", "concept_id", "prompt", "status", "raw_value",
    "process", "score", "max_score", "public_basis", "advice",
)


class Form(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Request(Form):
    request_id: Annotated[Id, StringConstraints(max_length=128)]


class CreateDraft(Request):
    run_id: Number | None = None
    replace_draft_id: Number | None = None
    expected_rev: Revision | None = None
    base_draft_id: Number | None = None

    @model_validator(mode="after")
    def source(self):
        if self.run_id is None and self.base_draft_id is None:
            raise ValueError("请指定运行或当前发布稿")
        if (self.replace_draft_id is None) != (self.expected_rev is None):
            raise ValueError("替换必须同时指定原稿和修订")
        if self.base_draft_id and self.replace_draft_id:
            raise ValueError("更正与替换不能同时提交")
        if any(v and int(v) >= 2**63 for v in (self.run_id, self.replace_draft_id, self.base_draft_id)):
            raise ValueError("版本超出范围")
        return self


class TeacherDiagnosis(Form):
    category: Literal["calculation_mismatch", "mean_for_median"]
    quote: Note


class Change(Request):
    expected_rev: Revision
    reason: Note
    score: Score | None = None
    public_basis: Note | None = None
    diagnosis: Literal["accept", "unknown"] | TeacherDiagnosis | None = None
    advice: Note | None = None

    @model_validator(mode="after")
    def check_change(self):
        fields = self.model_fields_set & {"score", "public_basis", "diagnosis", "advice"}
        if not fields or any(k in fields and getattr(self, k) is None for k in ("score", "public_basis")):
            raise ValueError("请填写有效修订内容")
        return self


class ItemKey(Form):
    sub_id: Id
    point_id: Id


class AddressedChange(Change, ItemKey):
    """Imported identifiers may contain a slash or a dot segment."""


class Confirmation(Request):
    scope: Literal["single", "batch", "all"]
    expected_rev: Revision
    items: list[ItemKey] = Field(default_factory=list)

    @model_validator(mode="after")
    def keys(self):
        keys = [(p.sub_id, p.point_id) for p in self.items]
        if (len(set(keys)) != len(keys) or (self.scope == "single" and len(keys) != 1)
                or (self.scope == "batch" and not keys) or (self.scope == "all" and keys)):
            raise ValueError("请明确确认范围，且评分项不能重复")
        return self


def _command(actor, request, action, target, db):
    params = request.model_dump(exclude={"request_id"}, exclude_unset=True)
    canonical = json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    cmd = Command(actor.user_id, request.request_id, action, json.dumps(target),
                  "review-v1:" + sha256(canonical.encode()).hexdigest())
    cmd.lock(db)
    return cmd, params


def _event(db, cmd, params, draft_id, rev, *, before=None, after=None, reason=None, old=None):
    db.execute(text("""
        INSERT INTO review_event
            (draft_id, actor_id, request_id, action, params, before_data, after_data, reason, rev, related_draft_id)
        VALUES (:draft, :actor, :request, :action, :params, :before, :after, :reason, :rev, :old)
    """), dict(draft=draft_id, actor=cmd.actor_id, request=cmd.request_id, action=cmd.action,
               params=Jsonb(params), before=Jsonb(before) if before else None,
               after=Jsonb(after) if after else None, reason=reason, rev=rev, old=old))


def _lock_work(db, actor, work_id, *, write):
    require_work(actor, work_id, "review", db=db, lock="write" if write else "read")
    return db.execute(text("""
        SELECT active_draft_id, current_release_id FROM assignment WHERE work_id=:work
    """), {"work": work_id}).one()


def _draft(db, actor, draft_id, *, write=False):
    work_id = db.scalar(text("SELECT work_id FROM draft WHERE draft_id=:did"), {"did": draft_id})
    if work_id is None:
        raise HTTPException(404, "未找到复核稿")
    pointers = _lock_work(db, actor, work_id, write=write)
    # A receipt may contain the class report. Check its source even on a retry.
    query = """
        SELECT d.* FROM draft d JOIN snapshot s ON s.snap_id=d.snap_id AND s.work_id=d.work_id
        JOIN analysis_run r ON r.run_id=d.run_id AND r.snap_id=d.snap_id AND r.work_id=d.work_id
        WHERE d.draft_id=:did AND d.work_id=:work AND s.dataset IN ('demo','dev')
          AND s.manifest->>'class_id'=:class_id
          AND r.purpose='official' AND r.state='succeeded' AND (r.mode<>'replay' OR s.dataset='demo')
        FOR SHARE OF s, r
    """
    if write:
        query += " FOR UPDATE OF d"
    row = db.execute(text(query), dict(did=draft_id, work=work_id, class_id=actor.class_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到复核稿")
    return row, pointers


def _active(row, pointers, rev):
    if (pointers.active_draft_id != row.draft_id or row.state not in ("reviewing", "confirmed")
            or row.rev != rev):
        raise HTTPException(409, "复核稿或修订号已变化，请重新加载")


def _source(db, actor, run_id, work_id):
    # Never take a second assignment lock via read_run for a foreign run number.
    if not db.scalar(text("""
        SELECT 1 FROM analysis_run WHERE work_id=:work AND run_id=:rid AND purpose='official'
    """), dict(work=work_id, rid=run_id)):
        raise HTTPException(404, "未找到本作业的分析运行")
    source = read_run(actor, run_id, db=db)
    if (source["state"] != "succeeded" or not source["marks"]
            or source["purpose"] != "official"
            or source["mode"] == "replay" and source["dataset"] != "demo"):
        raise HTTPException(409, "请先选择本作业已成功的正式分析")
    return source


def current_base(db, work_id, base_draft_id, run_id, snap_id):
    """Check the release pointer after the caller locks the assignment."""
    base = db.execute(text("""
        SELECT d.* FROM assignment a
        JOIN draft d ON d.work_id=a.work_id AND d.draft_id=a.current_release_id
        WHERE a.work_id=:work FOR SHARE OF d
    """), dict(work=work_id)).one_or_none()
    if base is None and base_draft_id is None:
        return None
    if (base is None or base.draft_id != base_draft_id or base.state != "published"
            or run_id is not None and base.run_id != run_id
            or snap_id is not None and base.snap_id != snap_id):
        raise HTTPException(409, "更正须基于当前发布稿及其原运行和快照")
    return base


def personal_payloads(batch, items, report):
    """Use the same public fields when publishing and checking a correction's source."""
    people = report["by_student"]
    if people.keys() != batch.students.keys():
        raise HTTPException(409, "个人报告与提交清单不一致")
    payloads = {sub: dict(report=metrics, items=[]) for sub, metrics in people.items()}
    for (sub, _), item in items.items():
        payloads[sub]["items"].append({field: item[field] for field in _PUBLIC_FIELDS})
    return payloads


def _correction_items(db, actor, base):
    batch, items = _read_items(db, actor, base)
    if _checks(base, items)["blockers"]:
        raise HTTPException(409, "来源发布稿缺少已确认的反馈")
    report = _report(batch, items)
    frozen = db.execute(text("""
        SELECT sub_id,payload FROM personal_report WHERE draft_id=:draft AND snap_id=:snap
    """), dict(draft=base.draft_id, snap=base.snap_id))
    if report != base.class_report or dict(frozen.all()) != personal_payloads(batch, items, report):
        raise HTTPException(409, "来源评分或反馈与已发布报告不一致")
    return items


def create_draft(actor: Actor, request: CreateDraft, work_id: str, *, db: Connection) -> dict:
    action = "replace" if request.replace_draft_id else "create"
    cmd, params = _command(actor, request, action, [work_id], db)
    pointers = _lock_work(db, actor, work_id, write=True)
    previous = cmd.previous(db)
    if previous is not None:
        # Check snapshot visibility again even when returning the original receipt.
        _draft(db, actor, int(previous["draft_id"]))
        return previous
    base_id = int(request.base_draft_id) if request.base_draft_id is not None else None
    run_id = int(request.run_id) if request.run_id is not None else None
    base = current_base(db, work_id, base_id, run_id, None)
    old = pointers.active_draft_id
    if old is not None:
        if str(old) != request.replace_draft_id:
            raise HTTPException(409, "已有复核稿，替换须核对稿号和修订号")
        _draft(db, actor, old, write=True)
        archived = db.execute(text("""
            UPDATE draft SET state='archived', confirmed_rev=NULL
            WHERE draft_id=:old AND rev=:rev AND state IN ('reviewing','confirmed')
        """), dict(old=old, rev=request.expected_rev))
        if archived.rowcount != 1:
            raise HTTPException(409, "旧稿已变化")
    elif request.replace_draft_id:
        raise HTTPException(409, "没有可替换的复核稿")
    initial = []
    if base is None:
        source = _source(db, actor, run_id, work_id)
        snap_id = int(source["snap_id"])
        for m in source["marks"]:
            candidate = m["candidate"]
            initial.append(dict(sub=m["sub_id"], point=m["point_id"], score=Decimal(m["score"]),
                                basis=m["basis"], diagnosis=Jsonb(candidate) if candidate else None,
                                advice=candidate["advice"] if candidate else None, adjusted=False))
    else:
        run_id, snap_id = base.run_id, base.snap_id
        for (sub, point), item in _correction_items(db, actor, base).items():
            diagnosis = UNKNOWN_DIAGNOSIS if item["diagnosis_unknown"] else item["diagnosis"]
            initial.append(dict(sub=sub, point=point, score=Decimal(item["score"]),
                                basis=item["public_basis"], diagnosis=Jsonb(diagnosis) if diagnosis else None,
                                advice=item["advice"], adjusted=item["ever_adjusted"]))
    draft_id = db.scalar(text("""
        INSERT INTO draft(work_id,snap_id,run_id,state,base_draft_id)
        VALUES (:work,:snap,:run,'reviewing',:base) RETURNING draft_id
    """), dict(work=work_id, snap=snap_id, run=run_id, base=base_id))
    db.execute(text("""
        INSERT INTO draft_item(draft_id,sub_id,point_id,run_id,score,public_basis,diagnosis,advice,ever_adjusted)
        VALUES (:draft,:sub,:point,:run,:score,:basis,:diagnosis,:advice,:adjusted)
    """), [dict(row, draft=draft_id, run=run_id) for row in initial])
    db.execute(text("UPDATE assignment SET active_draft_id=:did WHERE work_id=:work"),
               dict(did=draft_id, work=work_id))
    result = dict(draft_id=str(draft_id), run_id=str(run_id), rev=1, state="reviewing")
    if base is not None:
        result["base_draft_id"] = request.base_draft_id
    _event(db, cmd, params, draft_id, 1, after=result, old=old)
    cmd.record(db, 201, result)
    return result


def current_review(actor, work_id, snap_id, *, db):
    pointers = _lock_work(db, actor, work_id, write=False)
    did = pointers.active_draft_id
    if did is None:
        return {"draft_id": None}
    if snap_id is not None and db.scalar(
            text("SELECT snap_id FROM draft WHERE draft_id=:id"), {"id": did}) != snap_id:
        return {"draft_id": None}
    return read_draft(actor, did, db=db)


class DraftSummary(BaseModel):
    draft_id: str
    run_id: str
    rev: int
    state: str


def active_summary(db: Connection, work_id: str, snap_id: int) -> DraftSummary | None:
    """The workspace has already authorized and locked the selected snapshot's assignment."""
    row = db.execute(text("""
        SELECT CAST(d.draft_id AS text) AS draft_id, CAST(d.run_id AS text) AS run_id, d.rev, d.state
        FROM assignment a JOIN draft d ON d.draft_id=a.active_draft_id AND d.work_id=a.work_id
        JOIN analysis_run r ON r.run_id=d.run_id AND r.purpose='official'
        WHERE a.work_id=:work AND d.snap_id=:snap AND d.state IN ('reviewing','confirmed')
    """), dict(work=work_id, snap=snap_id)).mappings().one_or_none()
    return DraftSummary(**row) if row else None


def _verify_item(draft, item, mark):
    if item.item_rev > draft.rev or (not item.ever_adjusted and item.score != Decimal(mark["score"])):
        raise HTTPException(409, "评分项的修订或分数与原判不一致")
    if item.diagnosis is None:
        return
    if mark["status"] != "answered" or item.score >= Decimal(mark["max_score"]):
        raise HTTPException(409, "满分或未答项不能有错因")
    if item.diagnosis == UNKNOWN_DIAGNOSIS:
        return
    candidate = mark["candidate"]
    if candidate is not None:
        if item.diagnosis == candidate and not item.ever_adjusted:
            return
        if item.diagnosis == dict(source="teacher", category=candidate["category"],
                                  evidence=candidate["evidence"]):
            return
    raise HTTPException(409, "复核稿的错因与本项证据不一致")


def _legacy_dismissals(db, draft_id):
    # Before the explicit marker, only an edit event distinguished a dismissal from no decision.
    rows = db.execute(text("""
        SELECT DISTINCT ON (params->>'sub_id', params->>'point_id')
               params->>'sub_id', params->>'point_id', params->>'diagnosis' AS decision,
               after_data ? 'diagnosis_unknown' AS has_marker
        FROM review_event
        WHERE draft_id=:did AND action='edit'
          AND (params ? 'diagnosis' OR before_data->>'score' IS DISTINCT FROM after_data->>'score')
        ORDER BY params->>'sub_id', params->>'point_id', event_id DESC
    """), dict(did=draft_id))
    return {(sub, point) for sub, point, decision, marker in rows if decision == "unknown" and not marker}


def _read_items(db, actor, row):
    source = _source(db, actor, row.run_id, row.work_id)
    batch = load_snapshot(db, row.work_id, row.snap_id)
    records = db.execute(text("""
        SELECT sub_id,point_id,score,public_basis,diagnosis,advice,ever_adjusted,item_rev,ok_rev
        FROM draft_item WHERE draft_id=:did
    """), dict(did=row.draft_id))
    stored = {(r.sub_id, r.point_id): r for r in records}
    legacy = _legacy_dismissals(db, row.draft_id) if row.rev > 1 else set()
    items = {}
    for mark in source["marks"]:
        key = mark["sub_id"], mark["point_id"]
        if key not in stored:
            raise HTTPException(409, "复核清单缺少评分项")
        r = stored[key]
        _verify_item(row, r, mark)
        answer = batch.answers[key]
        point = batch.points[key[1]]
        unknown = r.diagnosis == UNKNOWN_DIAGNOSIS or (
            r.diagnosis is None and key in legacy and answer.status == "answered" and r.score < point.max_score
        )
        items[key] = dict(mark, initial_score=mark["score"], raw_value=answer.raw_value,
                          process=answer.process, standard=point.standard_raw, prompt=point.prompt) | dict(
            score=format(r.score, "f"), public_basis=r.public_basis,
            diagnosis=None if unknown else r.diagnosis, diagnosis_unknown=unknown,
            advice=r.advice, ever_adjusted=r.ever_adjusted, item_rev=r.item_rev, ok_rev=r.ok_rev)
    if items.keys() != stored.keys():
        raise HTTPException(409, "复核清单超出快照")
    return batch, items


def _report(batch, items):
    marks = [InitialMark(*key, Decimal(item["score"]), item["public_basis"])
             for key, item in items.items()]
    try:
        result = summarize(batch, marks)
    except ScoreFault:
        raise HTTPException(409, "稿件明细无法复算，请核对快照") from None
    return jsonable_encoder(asdict(result), sqlalchemy_safe=False,
                            custom_encoder={Decimal: lambda d: format(d, "f")})


def _checks(draft, items):
    blockers = []
    for key, item in items.items():
        reasons = []
        if item["ok_rev"] != item["item_rev"]:
            reasons.append("待单项确认")
        if item["status"] == "blank" or Decimal(item["score"]) < Decimal(item["max_score"]):
            if not item["public_basis"] or not item["advice"]:
                reasons.append("需补充评分依据和练习建议")
        if reasons:
            blockers.append(dict(sub_id=key[0], point_id=key[1], reasons=reasons))
    confirmed = draft.state == "confirmed" and draft.confirmed_rev == draft.rev
    return dict(rev=draft.rev, blockers=blockers, confirmed=confirmed, can_publish=confirmed and not blockers)


def read_draft(actor, draft_id, *, db, checks=False):
    row, pointers = _draft(db, actor, draft_id)
    batch, items = _read_items(db, actor, row)
    report = _report(batch, items)
    status = _checks(row, items)
    if pointers.active_draft_id != row.draft_id or pointers.current_release_id != row.base_draft_id:
        status["can_publish"] = False
    if checks:
        return status
    events = db.execute(text("""
        SELECT event_id, draft_id, actor_id, action, reason, params, before_data, after_data,
               rev, created_at, related_draft_id
        FROM review_event WHERE draft_id=:did OR related_draft_id=:did ORDER BY event_id
    """), dict(did=draft_id)).mappings()
    return dict(draft_id=str(draft_id), work_id=row.work_id, run_id=str(row.run_id),
                snap_id=str(row.snap_id), rev=row.rev, confirmed_rev=row.confirmed_rev, state=row.state,
                base_draft_id=str(row.base_draft_id) if row.base_draft_id is not None else None,
                release_no=row.release_no,
                items=list(items.values()), report=report, checks=status,
                events=[dict(e) for e in events])


def _begin(actor, draft_id, request, cmd, db):
    row, pointers = _draft(db, actor, draft_id, write=True)
    if isinstance(request, Change) and request.score is not None and not actor.can_adjust:
        raise HTTPException(403, "未获准改分")
    previous = cmd.previous(db)
    if previous is not None:
        return row, previous
    _active(row, pointers, request.expected_rev)
    return row, None


def _patch(actor, item, changes):
    updated = item.copy()
    if "score" in changes:
        value = Decimal(changes["score"])
        if not 0 <= value <= Decimal(item["max_score"]) or item["status"] == "blank" and value != 0:
            raise HTTPException(422, "改分越界或试图给未答项加分")
        if value != Decimal(item["score"]):
            if (not changes.get("public_basis")
                    or changes["public_basis"].strip() == item["public_basis"].strip()):
                raise HTTPException(422, "改分需要更新公开评分依据")
            updated.update(score=format(value, "f"), ever_adjusted=True, diagnosis_unknown=False)
            updated["diagnosis"] = updated["advice"] = None
    if "diagnosis" in changes:
        diagnosis = changes["diagnosis"]
        if diagnosis is not None and (
            item["status"] != "answered" or Decimal(updated["score"]) >= Decimal(item["max_score"])
        ):
            raise HTTPException(422, "仅已答失分项可标记错因或无法归因")
        updated["diagnosis_unknown"] = diagnosis == "unknown"
        if diagnosis == "accept":
            if not item["candidate"] or updated["ever_adjusted"]:
                raise HTTPException(422, "当前作答没有可采纳的依据")
            updated["diagnosis"] = item["candidate"]
        elif isinstance(diagnosis, dict):
            candidate = item["candidate"]
            if (candidate is None or candidate["category"] != diagnosis["category"]
                    or candidate["evidence"]["quote"] != diagnosis["quote"]):
                raise HTTPException(422, "修订须与本项核实的类别及原句相符")
            updated["diagnosis"] = dict(source="teacher", category=diagnosis["category"],
                                         evidence=candidate["evidence"])
        else:
            updated["diagnosis"] = None
        if updated["diagnosis"] is None and item["diagnosis"] is not None:
            updated["advice"] = None
    for key in ("public_basis", "advice"):
        if key in changes:
            updated[key] = changes[key]
    return updated


def edit_item(actor, draft_id, key, request: Change, *, db):
    cmd, params = _command(actor, request, "edit", [draft_id, *key], db)
    row, prev = _begin(actor, draft_id, request, cmd, db)
    if prev is not None:
        return prev
    batch, items = _read_items(db, actor, row)
    if key not in items:
        raise HTTPException(404, "未找到评分点")
    item = items[key]
    changed = _patch(actor, item, params)
    previous_report = _report(batch, items) if changed["score"] != item["score"] else None
    fields = ("score", "public_basis", "diagnosis", "diagnosis_unknown", "advice", "ever_adjusted")
    before, after = ({k: v[k] for k in fields} for v in (item, changed))
    if before != after:
        rev = row.rev + 1
        diagnosis = UNKNOWN_DIAGNOSIS if after["diagnosis_unknown"] else after["diagnosis"]
        db.execute(text("""
            UPDATE draft_item SET score=:score, public_basis=:public_basis, diagnosis=:diagnosis,
                advice=:advice, ever_adjusted=:ever_adjusted, item_rev=:rev, ok_rev=NULL
            WHERE draft_id=:draft AND sub_id=:sub AND point_id=:point
        """), dict(**after, draft=draft_id, sub=key[0], point=key[1], rev=rev)
            | {"diagnosis": Jsonb(diagnosis) if diagnosis is not None else None})
        db.execute(text("""
            UPDATE draft SET state='reviewing', rev=:rev, confirmed_rev=NULL WHERE draft_id=:draft
        """), dict(draft=draft_id, rev=rev))
        items[key] = changed
        _event(db, cmd, params | dict(sub_id=key[0], point_id=key[1]), draft_id, rev,
               before=before, after=after, reason=request.reason)
    else:
        rev = row.rev
    report = _report(batch, items)
    result = dict(draft_id=str(draft_id), rev=rev, report=report,
                  item=dict(sub_id=key[0], point_id=key[1]), impact=None,
                  item_rev=rev if before != after else item["item_rev"],
                  ok_rev=None if before != after else item["ok_rev"])
    if previous_report is not None:
        concept = batch.points[key[1]].concept_id
        reports = (previous_report, report)
        result["impact"] = dict(
            concept_id=concept, score=[before["score"], after["score"]],
            student_earned=[r["by_student"][key[0]]["earned"] for r in reports],
            class_earned=[r["earned"] for r in reports],
            concept_earned=[r["by_concept"][concept]["earned"] for r in reports],
        )
    cmd.record(db, 200, result)
    return result


def confirm(actor, draft_id, request: Confirmation, *, db):
    cmd, params = _command(actor, request, "confirm", [draft_id], db)
    row, prev = _begin(actor, draft_id, request, cmd, db)
    if prev is not None:
        return prev
    batch, items = _read_items(db, actor, row)
    scope = request.scope
    keys = [(i.sub_id, i.point_id) for i in request.items]
    if scope == "all":
        _report(batch, items)
        checks = _checks(row, items)
        if checks["blockers"]:
            raise HTTPException(409, "请先完成逐项复核并补齐公开反馈")
        db.execute(text("""
            UPDATE draft SET state='confirmed', confirmed_rev=rev WHERE draft_id=:draft
        """), dict(draft=draft_id))
        rev = row.rev
    else:
        for k in keys:
            if k not in items:
                raise HTTPException(422, "确认项不存在")
            v = items[k]
            if scope == "batch" and (
                v["item_rev"] != 1 or v["ever_adjusted"] or v["outcome"] != "skip"
                or not (v["status"] == "blank" or Decimal(v["score"]) == Decimal(v["max_score"]))
            ):
                raise HTTPException(422, "批量只能确认未经修订的普通满分项和未答项")
        db.execute(text("""
            UPDATE draft_item SET ok_rev=item_rev
            WHERE draft_id=:draft AND sub_id=:sub AND point_id=:point
        """), [dict(draft=draft_id, sub=sub, point=pid) for sub, pid in keys])
        for key in keys:
            items[key]["ok_rev"] = items[key]["item_rev"]
        checks = _checks(row, items)
        rev = row.confirmed_rev
    receipt = dict(draft_id=str(draft_id), state="confirmed" if rev else "reviewing",
                   rev=row.rev, confirmed_rev=rev,
                   items=[dict(sub_id=sub, point_id=pid) for sub, pid in keys])
    _event(db, cmd, params, draft_id, row.rev, after=receipt)
    receipt["blockers"] = checks["blockers"]
    cmd.record(db, 200, receipt)
    return receipt
