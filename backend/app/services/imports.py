"""Server-controlled import profiles and all-or-nothing ingestion."""

from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, RootModel
from sqlalchemy import Connection

from ..api.session import Actor
from ..domain.imports import Manifest, Packet, decode_record, parse_manifest, validate
from .access import Assignment, require_work
from .receipts import Command, packet_digest
from .snapshots import SnapshotReceipt, save_snapshot, snapshot_summary


class ProfileSettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    dataset: Literal["demo", "dev"]
    independent: bool


class _Entry(ProfileSettings):
    file: str


class ImportProfile(ProfileSettings):
    manifest: Manifest


def read_profiles(path: Path) -> dict[str, ImportProfile]:
    entries = decode_record(path.read_text("utf-8-sig"), RootModel[dict[str, _Entry]])
    profiles = {}
    for work_id, entry in entries.root.items():
        manifest = parse_manifest((path.parent / entry.file).read_text("utf-8-sig"))
        if manifest.work_id != work_id:
            raise ValueError(f"{work_id} 与配置的清单作业号不一致")
        if manifest.purpose == "design_example" and entry.dataset != "demo":
            raise ValueError(f"{work_id} 设计样例只能配置为 demo")
        profiles[work_id] = ImportProfile(
            manifest=manifest, dataset=entry.dataset, independent=entry.independent,
        )
    return profiles


def matches_work(profile: ImportProfile, work: Assignment) -> bool:
    m = profile.manifest
    return (m.work_id, m.class_id, m.course_code) == (work.work_id, work.class_id, work.course_code)


def import_batch(actor: Actor, work_id: str, request_id: str, packet: Packet, *,
                 db: Connection, profiles: dict[str, ImportProfile]) -> SnapshotReceipt:
    # Authorization must precede replay, including after waiting for a competing writer.
    cmd = Command(actor.user_id, request_id, "import", work_id, packet_digest(packet))
    cmd.lock(db)
    work = require_work(actor, work_id, "review", db=db, lock="write")
    previous = cmd.previous(db)
    if previous is not None:
        receipt = SnapshotReceipt.model_validate(previous)
        if snapshot_summary(db, work_id, int(receipt.snap_id)) is None:
            raise HTTPException(404, "未找到本作业的快照")
        return receipt

    profile = profiles.get(work_id)
    if profile is None or not matches_work(profile, work):
        raise HTTPException(409, "本作业尚无匹配的服务端清单，请核对班级与课程配置。")
    manifest = profile.manifest
    batch = validate(manifest, packet, independent=profile.independent)
    snap_id = save_snapshot(db, actor_id=actor.user_id, manifest=manifest, packet=packet,
                            batch=batch, dataset=profile.dataset)
    result = snapshot_summary(db, work_id, snap_id)
    if result is None or (result.submissions, result.points, result.answers) != (
        len(batch.students), len(batch.points), len(batch.answers)
    ):
        raise RuntimeError("入库明细与快照不一致")
    cmd.record(db, 201, result.model_dump())
    return result
