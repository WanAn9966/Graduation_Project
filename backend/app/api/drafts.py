"""Teacher-only review and explicit publication of a frozen run."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from ..domain.imports import decode_record
from ..services.drafts import (
    AddressedChange, Change, Confirmation, CreateDraft, confirm, create_draft, current_review,
    edit_item, read_draft,
)
from ..services.publish import Publish, publish
from .json_body import RawJson
from .session import Actor, Database, get_actor, require_csrf

router = APIRouter()
Teacher = Annotated[Actor, Depends(get_actor)]
DraftId = Annotated[int, Path(gt=0, le=2**63 - 1)]
Csrf = Annotated[None, Depends(require_csrf)]


def _body(command):
    schema = command.model_json_schema()
    if command is Confirmation:
        schema["properties"]["items"]["items"] = schema.pop("$defs")["ItemKey"]
    if command in (Change, AddressedChange):
        options = schema["properties"]["diagnosis"]["anyOf"]
        definition = schema.pop("$defs")["TeacherDiagnosis"]
        options[:] = [definition if "$ref" in option else option for option in options]
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}}}


@router.post("/works/{work_id}/drafts", status_code=201, openapi_extra=_body(CreateDraft))
def create(work_id: str, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return create_draft(actor, decode_record(body, CreateDraft), work_id, db=db)


@router.get("/works/{work_id}/drafts/active")
def resume(work_id: str, actor: Teacher, db: Database,
           snap_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None) -> dict:
    return current_review(actor, work_id, snap_id, db=db)


@router.get("/drafts/{draft_id}")
def view(draft_id: DraftId, actor: Teacher, db: Database) -> dict:
    return read_draft(actor, draft_id, db=db)


@router.patch("/drafts/{draft_id}/items/{sub_id}/{point_id}", openapi_extra=_body(Change))
def edit(draft_id: DraftId, sub_id: str, point_id: str, actor: Teacher,
         db: Database, _: Csrf, body: RawJson) -> dict:
    return edit_item(actor, draft_id, (sub_id, point_id), decode_record(body, Change), db=db)


@router.patch("/drafts/{draft_id}/items", openapi_extra=_body(AddressedChange))
def edit_by_key(draft_id: DraftId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    data = decode_record(body, AddressedChange)
    change = Change.model_validate(data.model_dump(exclude={"sub_id", "point_id"}, exclude_unset=True))
    return edit_item(actor, draft_id, (data.sub_id, data.point_id), change, db=db)


@router.post("/drafts/{draft_id}/confirmations", openapi_extra=_body(Confirmation))
def review(draft_id: DraftId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return confirm(actor, draft_id, decode_record(body, Confirmation), db=db)


@router.get("/drafts/{draft_id}/checks")
def checks(draft_id: DraftId, actor: Teacher, db: Database) -> dict:
    return read_draft(actor, draft_id, db=db, checks=True)


@router.post("/drafts/{draft_id}/publish", status_code=201, openapi_extra=_body(Publish))
def release(draft_id: DraftId, actor: Teacher, db: Database, _: Csrf, body: RawJson) -> dict:
    return publish(actor, draft_id, decode_record(body, Publish), db=db)
