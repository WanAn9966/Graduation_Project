"""Authenticated catalog, raw JSON ingestion and teacher workspace."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..domain.imports import parse_command
from ..services.access import Assignment, require_work, visible_works
from ..services.drafts import DraftSummary, active_summary
from ..services.imports import import_batch, matches_work
from ..services.publish import current_release
from ..services.runs import RunSummary, latest_run
from ..services.snapshots import SnapshotReceipt, snapshot_summary
from .json_body import RawJson
from .session import Actor, Database, get_actor, require_csrf

router = APIRouter(prefix="/works")
CurrentActor = Annotated[Actor, Depends(get_actor)]


@router.get("")
def list_works(actor: CurrentActor, db: Database) -> list[Assignment]:
    return visible_works(db, actor)


@router.get("/{work_id}")
def read_work(work_id: str, actor: CurrentActor, db: Database) -> Assignment:
    return require_work(actor, work_id, "read", db=db)


def _import_teacher(work_id: str, actor: CurrentActor, db: Database,
                    _: Annotated[None, Depends(require_csrf)]) -> Actor:
    require_work(actor, work_id, "review", db=db)
    return actor


@router.post("/{work_id}/imports", status_code=201, openapi_extra={
    "requestBody": {"required": True, "content": {"application/json": {"schema": {
        "type": "object", "required": ["request_id", "packet"], "additionalProperties": False,
        "properties": {"request_id": {"type": "string"},
                       "packet": {"type": "object", "description": "mock-1 作答包"}},
    }}}}
})
def post_import(work_id: str, db: Database, request: Request,
                actor: Annotated[Actor, Depends(_import_teacher)],
                body: RawJson) -> SnapshotReceipt:
    command = parse_command(body)
    return import_batch(actor, work_id, command.request_id, command.packet,
                        db=db, profiles=request.app.state.imports)


class Workspace(BaseModel):
    work: Assignment
    snapshot: SnapshotReceipt | None
    latest_run: RunSummary | None
    active_draft: DraftSummary | None = None
    current_release: dict | None = None
    capabilities: dict[str, bool]


@router.get("/{work_id}/workspace", response_model_exclude_unset=True)
def workspace(work_id: str, actor: CurrentActor, db: Database, request: Request,
              snap_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None) -> Workspace:
    work = require_work(actor, work_id, "review", db=db, lock="read")
    snapshot = snapshot_summary(db, work_id, snap_id)
    if snap_id is not None and snapshot is None:
        raise HTTPException(404, "未找到本作业的快照")
    profile = request.app.state.imports.get(work_id)
    latest = latest_run(db, work_id, int(snapshot.snap_id)) if snapshot is not None else None
    result = Workspace(work=work, snapshot=snapshot, latest_run=latest, capabilities={
        "can_import": profile is not None and matches_work(profile, work),
        "can_adjust": actor.can_adjust,
    })
    if snapshot is not None:
        draft = active_summary(db, work_id, int(snapshot.snap_id))
        if draft is not None:
            result.active_draft = draft
    release = current_release(db, work_id, actor.class_id)
    if release is not None:
        result.current_release = release
    return result
