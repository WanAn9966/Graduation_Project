"""Authorized numeric trials, official analysis requests and status polling."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path

from ..domain.imports import decode_record
from ..services.runs import Preview, RunReceipt, StartRun, preview, read_run, review_inputs, start_run
from .json_body import RawJson
from .session import Actor, Database, get_actor, require_csrf

router = APIRouter()
CurrentActor = Annotated[Actor, Depends(get_actor)]
ObjectId = Annotated[int, Path(gt=0, le=2**63 - 1)]


def _body(schema: dict) -> dict:
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}}}


@router.post("/runs", status_code=202, openapi_extra=_body(StartRun.model_json_schema()))
def create_run(actor: CurrentActor, db: Database, _: Annotated[None, Depends(require_csrf)],
               body: RawJson) -> RunReceipt:
    return start_run(actor, decode_record(body, StartRun), db=db)


@router.get("/runs/{run_id}")
def get_run(run_id: ObjectId, actor: CurrentActor, db: Database) -> dict:
    return read_run(actor, run_id, db=db)


@router.get("/snapshots/{snap_id}/review-inputs")
def get_review_inputs(snap_id: ObjectId, actor: CurrentActor, db: Database) -> dict:
    return review_inputs(actor, snap_id, db=db)


@router.post("/snapshots/{snap_id}/preview", openapi_extra=_body({
    "type": "object", "required": ["items"], "additionalProperties": False,
    "properties": {"items": {"type": "array", "minItems": 1, "items": {
        "type": "object", "required": ["sub_id", "point_id"], "additionalProperties": False,
        "properties": {"sub_id": {"type": "string"}, "point_id": {"type": "string"}},
    }}},
}))
def trial(snap_id: ObjectId, actor: CurrentActor, db: Database,
          _: Annotated[None, Depends(require_csrf)], body: RawJson) -> dict:
    return preview(actor, snap_id, decode_record(body, Preview), db=db)
