"""Prepare the repository's synthetic M01 fixture in an isolated evaluation database."""

import argparse
import json
from pathlib import Path

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from backend.app.api.session import _member
from backend.app.db.base import configured_engine
from backend.app.domain.imports import parse_manifest, parse_packet, validate
from backend.app.services.access import require_work
from backend.app.services.snapshots import save_snapshot

SAMPLES = Path(__file__).resolve().parents[1] / "docs/superpowers/specs/examples/descriptive-statistics"


def prepare(db: Connection, operator_id: str, reviewer_id: str) -> dict:
    manifest = parse_manifest((SAMPLES / "manifest.json").read_text(encoding="utf-8"))
    packet = parse_packet((SAMPLES / "answers.json").read_text(encoding="utf-8"))
    operator = _member(db, operator_id)
    if operator is None or operator.role != "teacher":
        raise ValueError("操作员须为启用的教师账号")
    work = require_work(operator, manifest.work_id, "review", db=db, lock="write")
    if (manifest.class_id, manifest.course_code) != (work.class_id, work.course_code):
        raise ValueError("模拟清单与本地作业不匹配")
    reviewer = db.execute(text("""
        SELECT user_id FROM member WHERE user_id=:uid AND class_id=:class
        AND role='teacher' AND enabled FOR SHARE
    """), {"uid": reviewer_id, "class": work.class_id}).scalar_one_or_none()
    if reviewer is None or reviewer == operator.user_id:
        raise ValueError("评阅人须为独立且启用的同班教师")
    batch = validate(manifest, packet)
    snap_id = save_snapshot(db, actor_id=operator.user_id, manifest=manifest, packet=packet,
                            batch=batch, dataset="eval")
    db.execute(text("UPDATE snapshot SET source=source || :metadata WHERE snap_id=:snap"),
               {"snap": snap_id, "metadata": Jsonb({"evaluation_kind": "synthetic-v1",
                                                    "evaluation_reviewer": reviewer})})
    return {"snap_id": str(snap_id), "dataset": "synthetic-v1", "reviewer_id": reviewer}


def main():
    parser = argparse.ArgumentParser(description="为独立模拟数据库建立 M01 盲评快照")
    parser.add_argument("--operator", required=True)
    parser.add_argument("--reviewer", required=True)
    args = parser.parse_args()
    engine = configured_engine()
    try:
        with engine.begin() as db:
            result = prepare(db, args.operator, args.reviewer)
    except (ValueError, HTTPException) as exc:
        parser.exit(1, f"{exc.detail if isinstance(exc, HTTPException) else exc}\n")
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
