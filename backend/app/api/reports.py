"""Only the assigned teacher may select an individual submission."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from ..domain.imports import decode_record
from ..services.publish import Practice, check_practice, personal, published_class
from .json_body import RawJson
from .session import Actor, Database, get_actor, require_csrf

router = APIRouter()
CurrentActor = Annotated[Actor, Depends(get_actor)]
Csrf = Annotated[None, Depends(require_csrf)]


@router.get("/me/reports/{work_id}")
def mine(work_id: str, actor: CurrentActor, db: Database, request: Request) -> dict:
    if request.query_params:
        raise HTTPException(422, "仅可查询本人当前版本，无需指定学生或版本")
    return personal(actor, work_id, db=db)


@router.post("/me/reports/{work_id}/practice")
def practice(work_id: str, actor: CurrentActor, db: Database, request: Request, _: Csrf, body: RawJson) -> dict:
    if request.query_params:
        raise HTTPException(422, "请在请求体中指定补练评分点和发布版本")
    return check_practice(actor, work_id, decode_record(body, Practice), db=db)


@router.get("/works/{work_id}/published")
def report(work_id: str, actor: CurrentActor, db: Database) -> dict:
    return published_class(actor, work_id, db=db)


# Browsers normalize dot segments in paths, so imported IDs can also be passed as query data.
@router.get("/works/{work_id}/published/submissions")
@router.get("/works/{work_id}/published/submissions/{sub_id:path}")
def submission(work_id: str, sub_id: str, actor: CurrentActor, db: Database) -> dict:
    return personal(actor, work_id, sub_id=sub_id, db=db)
