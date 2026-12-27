"""Only the assigned teacher or a submitter with the same stable identity sees a work."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, text

from .session import Actor, Database, get_actor

router = APIRouter(prefix="/works")
CurrentActor = Annotated[Actor, Depends(get_actor)]


class Assignment(BaseModel):
    work_id: str
    class_id: str
    course_code: str
    title: str


def _visible(db: Connection, actor: Actor, work_id: str | None = None) -> list[Assignment]:
    query = """
        SELECT a.work_id, a.class_id, a.course_code, a.title
        FROM assignment a
        JOIN member m ON m.class_id = a.class_id
        WHERE m.user_id = :user_id AND m.enabled AND m.session_version = :version
          AND m.role = :role AND m.class_id = :class_id
    """
    params = {"user_id": actor.user_id, "version": actor.session_version,
              "role": actor.role, "class_id": actor.class_id}
    if actor.role == "teacher":
        query += " AND a.teacher_id = m.user_id"
    elif actor.role == "student":
        query += """
            AND EXISTS (
                SELECT 1 FROM snapshot s
                JOIN submission b ON b.snap_id = s.snap_id
                WHERE s.work_id = a.work_id AND s.dataset IN ('demo', 'dev')
                  AND b.student_user_id = m.user_id AND b.student_code = m.student_code
            )
        """
    else:
        raise HTTPException(403, "无作业访问权限")
    if work_id is not None:
        query += " AND a.work_id = :work_id"
        params["work_id"] = work_id
    rows = db.execute(text(query + " ORDER BY a.work_id"), params).mappings()
    return [Assignment(**row) for row in rows]


def require_work(actor: Actor, work_id: str, capability: Literal["read", "review", "adjust"],
                 *, db: Connection) -> Assignment:
    allowed = _visible(db, actor, work_id)
    if not allowed:
        raise HTTPException(404, "未找到作业")
    if capability == "read":
        return allowed[0]
    if actor.role == "teacher" and (capability == "review" or capability == "adjust" and actor.can_adjust):
        return allowed[0]
    raise HTTPException(403, "未获准执行该操作")


@router.get("")
def list_works(actor: CurrentActor, db: Database) -> list[Assignment]:
    return _visible(db, actor)


@router.get("/{work_id}")
def read_work(work_id: str, actor: CurrentActor, db: Database) -> Assignment:
    return require_work(actor, work_id, "read", db=db)
