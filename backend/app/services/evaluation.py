"""Pair and blind experimental runs without opening any formal review surface."""

from secrets import SystemRandom, token_urlsafe
from typing import Annotated

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import Connection, text

from ..api.session import Actor
from ..domain.imports import Id
from .drafts import Change, Request, _command
from .experiment_drafts import edit_blind_item, read_blind_edit
from .references import eval_scope, references_input, require_frozen
from .runs import read_verified_experiment

BlindId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{32}$")]


class CreateBatch(Request):
    pair_ids: Annotated[list[Id], Field(min_length=1, max_length=2)]

    @model_validator(mode="after")
    def distinct_pairs(self):
        if len(set(self.pair_ids)) != len(self.pair_ids):
            raise ValueError("配对号不能重复")
        return self


class Rating(Request):
    token: BlindId
    evidence_ok: bool
    cause_ok: bool
    advice_ok: bool


class BlindEdit(Change):
    token: BlindId


def _batch(db, actor, batch_id, *, role, write=False):
    params = {"batch": batch_id}
    snap_id = db.scalar(text("SELECT snap_id FROM blind_batch WHERE batch_id=:batch"), params)
    if snap_id is None:
        raise HTTPException(404, "未找到盲评批次")
    try:
        scope = eval_scope(actor, snap_id, db=db, role=role, write=write)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        raise HTTPException(404, "未找到盲评批次") from None
    require_frozen(db, scope)
    batch = db.execute(text("""
        SELECT batch_id, snap_id, reviewer_id, pair_ids, mapping, phase, sealed_at, edit_version
        FROM blind_batch WHERE batch_id=:batch
    """), params).one_or_none()
    if batch is None or batch.reviewer_id != scope.reviewer_id:
        raise HTTPException(404, "未找到盲评批次")
    return batch


def _key(mark):
    return mark["sub_id"], mark["point_id"]


def _paired_runs(db, snap_id, reviewer_id, pair_ids):
    result = {}
    for pair_id in pair_ids:
        runs = db.execute(text("""
            SELECT run_id, strategy, mode, state, reviewer_id FROM analysis_run
            WHERE snap_id=:snap AND pair_id=:pair AND purpose='experiment'
        """), {"snap": snap_id, "pair": pair_id}).all()
        if (len(runs) != 2 or {(r.strategy, r.mode) for r in runs} != {
            ("rule_only", "off"), ("assisted", "replay")
        } or any(r.state != "succeeded" or r.reviewer_id != reviewer_id for r in runs)):
            raise HTTPException(409, "配对须由同一评阅人评阅且两组均已完成")
        signature = None
        for run in runs:
            checked = read_verified_experiment(db, run.run_id, snap_id)
            marks = {_key(m): m for m in checked["marks"]}
            scores = {key: (m["status"], m["score"], m["basis"]) for key, m in marks.items()}
            if signature is not None and scores != signature:
                raise HTTPException(409, "同配对两组的初判分数或依据不一致")
            signature = scores
            result[run.run_id] = (checked, marks)
    return result


def create_blind_batch(actor: Actor, snap_id: int, request: CreateBatch, *, db: Connection) -> dict:
    cmd, _ = _command(actor, request, "eval-batch", snap_id, db)
    scope = eval_scope(actor, snap_id, db=db, role="operator", write=True)
    require_frozen(db, scope)
    if previous := cmd.previous(db):
        return previous
    for pair_ids in db.execute(text("""
        SELECT pair_ids FROM blind_batch WHERE snap_id=:snap AND reviewer_id=:reviewer
    """), {"snap": snap_id, "reviewer": scope.reviewer_id}).scalars():
        if set(request.pair_ids) & set(pair_ids):
            raise HTTPException(409, "所选配对已分配给该评阅人的盲评批次")

    runs = _paired_runs(db, snap_id, scope.reviewer_id, request.pair_ids)
    mapping = [{"run_id": run, "sub_id": sub, "point_id": point}
               for run, (_, marks) in runs.items()
               for (sub, point), m in marks.items() if m["status"] == "answered"]
    SystemRandom().shuffle(mapping)
    for entry in mapping:
        entry["token"] = token_urlsafe(24)
    if len({entry["token"] for entry in mapping}) != len(mapping):
        raise RuntimeError("盲号重复，未写入盲评批次")
    batch_id = token_urlsafe(24)
    db.execute(text("""
        INSERT INTO blind_batch(batch_id, snap_id, reviewer_id, pair_ids, mapping)
        VALUES (:batch, :snap, :reviewer, :pairs, :mapping)
    """), {"batch": batch_id, "snap": snap_id, "reviewer": scope.reviewer_id,
           "pairs": Jsonb(request.pair_ids), "mapping": Jsonb(mapping)})
    result = {"batch_id": batch_id, "phase": "rating"}
    cmd.record(db, 201, result)
    return result


def _resolved(db, batch):
    runs = _paired_runs(db, batch.snap_id, batch.reviewer_id, batch.pair_ids)
    expected = {(run, *key) for run, (_, marks) in runs.items() for key, m in marks.items()
                if m["status"] == "answered"}
    actual = {(m["run_id"], *_key(m)) for m in batch.mapping}
    if (expected != actual or len(actual) != len(batch.mapping)
            or len({m["token"] for m in batch.mapping}) != len(actual)):
        raise HTTPException(409, "盲号映射与已核验明细不一致")
    return runs


def _ratings(db, batch, runs):
    rows = db.execute(text("""
        SELECT run_id, sub_id, point_id, evidence_ok, cause_ok, advice_ok, reviewed_at
        FROM candidate_review WHERE reviewer_id=:reviewer AND run_id=ANY(:runs)
    """), {"reviewer": batch.reviewer_id, "runs": list(runs)}).mappings()
    return {(r["run_id"], *_key(r)): dict(r) for r in rows}


def _find_token(batch, token):
    for entry in batch.mapping:
        if entry["token"] == token:
            return entry["run_id"], *_key(entry)
    raise HTTPException(404, "未找到此批次的盲号")


def _visible_candidate(candidate):
    if candidate is None:
        return None
    return {"category": candidate["category"], "advice": candidate["advice"],
            "evidence": {k: candidate["evidence"][k] for k in ("field", "start", "end", "quote")}}


def _visible_rating(rating):
    if rating is None:
        return None
    return {k: rating[k] for k in ("evidence_ok", "cause_ok", "advice_ok")}


def blind_items(actor: Actor, batch_id: str, *, db: Connection) -> dict:
    batch = _batch(db, actor, batch_id, role="reviewer")
    inputs = {_key(m): m for m in references_input(actor, batch.snap_id, db=db)["items"]}
    runs = _resolved(db, batch)
    ratings = _ratings(db, batch, runs)
    items = []
    for entry in batch.mapping:
        run = entry["run_id"]
        key = _key(entry)
        candidate = runs[run][1][key]["candidate"]
        if batch.phase == "rating" and candidate is None:
            continue
        m = inputs[key]
        item = {
            "token": entry["token"],
            "answer": {k: m[k] for k in ("raw_value", "process")},
            "rubric": {k: m[k] for k in ("prompt", "standard", "max_score", "methods")},
            "candidate": _visible_candidate(candidate),
            "rating": _visible_rating(ratings.get((run, *key))),
        }
        if batch.phase != "rating":
            item["edit"] = read_blind_edit(db, run, *key)
        items.append(item)
    return {"phase": batch.phase, "rev": batch.edit_version, "items": items}


def assess_blind(actor: Actor, batch_id: str, request: Rating, *, db: Connection) -> dict:
    cmd, _ = _command(actor, request, "eval-rate", batch_id, db)
    batch = _batch(db, actor, batch_id, role="reviewer", write=True)
    if previous := cmd.previous(db):
        return previous
    if batch.phase != "rating":
        raise HTTPException(409, "原候选评阅已封存")
    runs = _resolved(db, batch)
    run, sub, point = _find_token(batch, request.token)
    if runs[run][1][(sub, point)]["candidate"] is None:
        raise HTTPException(404, "未找到此批次的候选盲号")
    rating = {k: getattr(request, k) for k in ("evidence_ok", "cause_ok", "advice_ok")}
    written = db.execute(text("""
        INSERT INTO candidate_review
            (run_id, sub_id, point_id, reviewer_id, evidence_ok, cause_ok, advice_ok)
        VALUES (:run, :sub, :point, :reviewer, :evidence_ok, :cause_ok, :advice_ok)
        ON CONFLICT DO NOTHING RETURNING run_id
    """), {"run": run, "sub": sub, "point": point, "reviewer": batch.reviewer_id, **rating})
    if written.scalar_one_or_none() is None:
        raise HTTPException(409, "此候选已提交评阅")
    result = {"token": request.token, "rating": rating}
    cmd.record(db, 200, result)
    return result


def _advance(actor, batch_id, request, *, db, phase, next_phase, action):
    cmd, _ = _command(actor, request, action, batch_id, db)
    batch = _batch(db, actor, batch_id, role="reviewer", write=True)
    if previous := cmd.previous(db):
        return previous
    if batch.phase != phase:
        raise HTTPException(409, "当前盲评阶段不能执行此操作")
    _resolved(db, batch)
    db.execute(text("""
        UPDATE blind_batch SET phase=:phase,
                               sealed_at=CASE WHEN :phase='sealed' THEN clock_timestamp() END
        WHERE batch_id=:batch
    """), {"phase": next_phase, "batch": batch_id})
    result = {"phase": next_phase, "rev": batch.edit_version}
    cmd.record(db, 200, result)
    return result


def seal_ratings(actor, batch_id, request, *, db):
    return _advance(actor, batch_id, request, db=db, phase="rating", next_phase="editing",
                    action="eval-rating-seal")


def edit_blind(actor: Actor, batch_id: str, request: BlindEdit, *, db: Connection) -> dict:
    cmd, _ = _command(actor, request, "eval-edit", batch_id, db)
    batch = _batch(db, actor, batch_id, role="reviewer", write=True)
    if previous := cmd.previous(db):
        return previous
    if batch.phase != "editing":
        raise HTTPException(409, "仅可在原候选评阅封存后编辑实验稿")
    if request.expected_rev != batch.edit_version:
        raise HTTPException(409, "实验稿已更新，请重新读取盲评条目")
    run, sub, point = _find_token(batch, request.token)
    _resolved(db, batch)
    change = Change.model_validate(request.model_dump(exclude={"token"}, exclude_unset=True))
    changed = edit_blind_item(actor, db, run, sub, point, change, request.request_id)
    rev = batch.edit_version
    if changed:
        rev = db.scalar(text("""
            UPDATE blind_batch SET edit_version=edit_version+1 WHERE batch_id=:batch
            RETURNING edit_version
        """), {"batch": batch_id})
    result = {"token": request.token, "rev": rev}
    cmd.record(db, 200, result)
    return result


def seal_batch(actor, batch_id, request, *, db):
    return _advance(actor, batch_id, request, db=db, phase="editing", next_phase="sealed",
                    action="eval-seal")


def sealed_results(actor: Actor, batch_id: str, *, db: Connection) -> dict:
    batch = _batch(db, actor, batch_id, role="operator")
    if batch.phase != "sealed":
        raise HTTPException(409, "评阅记录与实验稿尚未封存")
    runs = _resolved(db, batch)
    ratings = _ratings(db, batch, runs)
    refs = db.execute(text("""
        SELECT sub_id, point_id, reference_score, evidence, frozen_at FROM teacher_ref
        WHERE snap_id=:snap AND reviewer_id=:reviewer
    """), {"snap": batch.snap_id, "reviewer": batch.reviewer_id}).mappings()
    references = [{"sub_id": r["sub_id"], "point_id": r["point_id"],
                   "score": format(r["reference_score"], "f"), "evidence": r["evidence"],
                   "frozen_at": r["frozen_at"]} for r in refs]
    events = db.execute(text("""
        SELECT d.run_id, e.request_id, e.params, e.created_at, e.reason, e.rev, e.before_data, e.after_data
        FROM review_event e JOIN draft d USING (draft_id)
        WHERE d.run_id=ANY(:runs) AND e.actor_id=:reviewer
        ORDER BY e.event_id
    """), {"runs": list(runs), "reviewer": batch.reviewer_id}).mappings()
    items = []
    for entry in batch.mapping:
        run, key = entry["run_id"], _key(entry)
        result, marks = runs[run]
        rating = ratings.get((run, *key))
        items.append({**entry, "run_id": str(run), "pair_id": result["pair_id"],
                      "strategy": result["strategy"], "mode": result["mode"],
                      "score": marks[key]["score"], "basis": marks[key]["basis"],
                      "candidate": _visible_candidate(marks[key]["candidate"]),
                      "rating": _visible_rating(rating),
                      "reviewed_at": rating["reviewed_at"] if rating is not None else None})
    return {"phase": batch.phase, "sealed_at": batch.sealed_at, "reviewer_id": batch.reviewer_id,
            "snap_id": str(batch.snap_id), "references": references, "items": items,
            "events": [{**e, "run_id": str(e["run_id"])} for e in events]}
