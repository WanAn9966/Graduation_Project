"""Opt-in provisioner for a fresh local database. Does not import scores or answers."""

import json
import os
from collections.abc import Callable
from getpass import getpass
from pathlib import Path

from argon2 import PasswordHasher
from sqlalchemy import Engine, text

from .db.base import configured_engine


def provision(engine: Engine, path: Path, *, password_prompt: Callable[[str], str] | None = None,
              evaluation_reviewer: bool = False) -> None:
    if path.exists():
        raise FileExistsError("凭据文件已存在，拒绝覆盖")
    members = [
        ("T01", "C01", "teacher", None, True),
        ("T02", "C02", "teacher", None, False),
        ("U01", "C01", "student", "S01", False),
        ("U02", "C01", "student", "S02", False),
        ("U03", "C01", "student", "S03", False),
    ]
    if evaluation_reviewer:
        members.append(("T03", "C01", "teacher", None, True))
    hasher = PasswordHasher()
    hashes = {}
    ask_password = getpass if password_prompt is None else password_prompt
    for user_id, *_ in members:
        password = ask_password(f"为模拟账号 {user_id} 设置本地口令：")
        if not password.strip():
            raise ValueError("口令不能为空")
        hashes[user_id] = hasher.hash(password)

    with engine.begin() as db:
        if db.scalar(text("SELECT EXISTS (SELECT 1 FROM member)")):
            raise ValueError("仅可在空成员库预置演示账号")
        db.execute(text("""
            INSERT INTO member (user_id, class_id, role, student_code, can_adjust)
            VALUES (:uid, :cid, :role, :code, :adjust)
        """), [dict(uid=u, cid=c, role=r, code=s, adjust=a) for u,c,r,s,a in members])
        db.execute(text("""
            INSERT INTO assignment (work_id, class_id, teacher_id, course_code, title)
            VALUES ('W01', 'C01', 'T01', 'STAT', '描述统计')
        """))
        with open(path, "x", encoding="utf-8", opener=private_opener) as stream:
            json.dump(hashes, stream)


def private_opener(name, flags):
    return os.open(name, flags, 0o600)


if __name__ == "__main__":
    engine = configured_engine()
    try:
        provision(engine, Path(os.environ["ZHIXU_ACCOUNTS_FILE"]))
    finally:
        engine.dispose()
