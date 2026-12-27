"""Authenticated catalog, raw JSON ingestion and teacher workspace."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..domain.imports import parse_command
from ..services.access import Assignment, require_work, visible_works
from ..services.imports import import_batch, matches_work
from ..services.snapshots import SnapshotReceipt, snapshot_summary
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


async def _raw_json(request: Request) -> bytes:
    # Reading raw bytes keeps duplicate keys visible to the same decoder as the CLI.
    return await request.body()


@router.post("/{work_id}/imports", status_code=201, openapi_extra={
    "requestBody": {"required": True, "content": {"application/json": {"schema": {
        "type": "object", "required": ["request_id", "packet"], "additionalProperties": False,
        "properties": {"request_id": {"type": "string"},
                       "packet": {"type": "object", "description": "mock-1 作答包"}},
    }}}}
})
def post_import(work_id: str, db: Database, request: Request,
                actor: Annotated[Actor, Depends(_import_teacher)],
                body: Annotated[bytes, Depends(_raw_json)]) -> SnapshotReceipt:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(422, "请提交 JSON 对象")
    try:
        data = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "作答包需要 UTF-8 编码") from None
    command = parse_command(data)
    return import_batch(actor, work_id, command.request_id, command.packet,
                        db=db, profiles=request.app.state.imports)


class Workspace(BaseModel):
    work: Assignment
    snapshot: SnapshotReceipt | None
    capabilities: dict[str, bool]


@router.get("/{work_id}/workspace")
def workspace(work_id: str, actor: CurrentActor, db: Database, request: Request,
              snap_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None) -> Workspace:
    work = require_work(actor, work_id, "review", db=db, lock="read")
    snapshot = snapshot_summary(db, work_id, snap_id)
    if snap_id is not None and snapshot is None:
        raise HTTPException(404, "未找到本作业的快照")
    profile = request.app.state.imports.get(work_id)
    return Workspace(work=work, snapshot=snapshot, capabilities={
        "can_import": profile is not None and matches_work(profile, work),
        "can_adjust": actor.can_adjust,
    })
