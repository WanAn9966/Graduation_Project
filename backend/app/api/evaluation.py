"""Independent annotation and anonymous evaluation of synthetic experiments."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path

from ..domain.imports import decode_record
from ..services.drafts import Request
from ..services.evaluation import (
    BlindEdit, BlindId, CreateBatch, Rating, assess_blind, blind_items, create_blind_batch,
    edit_blind, seal_batch, seal_ratings, sealed_results,
)
from ..services.references import ReferenceCommand, freeze_reference, references_input
from ..services.runs import ExperimentPair, start_experiment_pair
from .json_body import RawJson
from .session import Actor, Database, get_actor, require_csrf

router = APIRouter(tags=["实验盲评"])
Teacher = Annotated[Actor, Depends(get_actor)]
SnapshotId = Annotated[int, Path(gt=0, le=2**63 - 1)]
Csrf = Annotated[None, Depends(require_csrf)]


@router.get("/snapshots/{snap_id}/references")
def independent_inputs(snap_id: SnapshotId, actor: Teacher, db: Database) -> dict:
    return references_input(actor, snap_id, db=db)


@router.post("/snapshots/{snap_id}/references", status_code=201)
def lock_reference(snap_id: SnapshotId, actor: Teacher, db: Database, _: Csrf, body: RawJson):
    return freeze_reference(actor, snap_id, decode_record(body, ReferenceCommand), db=db)


@router.post("/snapshots/{snap_id}/experiment-pairs", status_code=202)
def enqueue_pair(snap_id: SnapshotId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return start_experiment_pair(actor, snap_id, decode_record(body, ExperimentPair), db=db)


@router.post("/snapshots/{snap_id}/evaluations", status_code=201)
def assign_batch(snap_id: SnapshotId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return create_blind_batch(actor, snap_id, decode_record(body, CreateBatch), db=db)


@router.get("/evaluations/{batch_id}/items")
def items(batch_id: BlindId, actor: Teacher, db: Database) -> dict:
    return blind_items(actor, batch_id, db=db)


@router.post("/evaluations/{batch_id}/ratings")
def rate(batch_id: BlindId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return assess_blind(actor, batch_id, decode_record(body, Rating), db=db)


@router.post("/evaluations/{batch_id}/ratings/seal")
def lock_ratings(batch_id: BlindId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return seal_ratings(actor, batch_id, decode_record(body, Request), db=db)


@router.post("/evaluations/{batch_id}/edits")
def edit(batch_id: BlindId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return edit_blind(actor, batch_id, decode_record(body, BlindEdit), db=db)


@router.post("/evaluations/{batch_id}/seal")
def lock_batch(batch_id: BlindId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return seal_batch(actor, batch_id, decode_record(body, Request), db=db)


@router.get("/evaluations/{batch_id}/results")
def get_sealed_results(batch_id: BlindId, actor: Teacher, db: Database) -> dict:
    return sealed_results(actor, batch_id, db=db)
