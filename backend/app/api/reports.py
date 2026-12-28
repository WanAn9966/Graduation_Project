"""Only the assigned teacher may select an individual submission."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from ..services.publish import personal, published_class
from .session import Actor, Database, get_actor

router = APIRouter()
CurrentActor = Annotated[Actor, Depends(get_actor)]


@router.get("/me/reports/{work_id}")
def mine(work_id: str, actor: CurrentActor, db: Database, request: Request) -> dict:
    if request.query_params:
        raise HTTPException(422, "仅可查询本人当前版本，无需指定学生或版本")
    return personal(actor, work_id, db=db)


@router.get("/works/{work_id}/published")
def report(work_id: str, actor: CurrentActor, db: Database) -> dict:
    return published_class(actor, work_id, db=db)


# Browsers normalize dot segments in paths, so imported IDs can also be passed as query data.
@router.get("/works/{work_id}/published/submissions")
@router.get("/works/{work_id}/published/submissions/{sub_id:path}")
def submission(work_id: str, sub_id: str, actor: CurrentActor, db: Database) -> dict:
    return personal(actor, work_id, sub_id=sub_id, db=db)
