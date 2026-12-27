"""Request identity and final receipts share the caller's PostgreSQL transaction."""

import json
from dataclasses import dataclass
from hashlib import sha256

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, text

from ..domain.imports import Packet


def packet_digest(packet: Packet) -> str:
    """Ordering is not semantic. Keep original numeric strings and process text exact."""
    data = packet.model_dump()
    data["submissions"].sort(key=lambda item: item["sub_id"])
    for sub in data["submissions"]:
        sub["answers"].sort(key=lambda item: item["point_id"])
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "packet-v1:" + sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Command:
    actor_id: str
    request_id: str
    action: str
    target: str
    params_digest: str

    def lock(self, db: Connection) -> None:
        # Serialize even before a receipt exists. A hash collision only delays unrelated requests.
        key = json.dumps([self.actor_id, self.request_id])
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})

    def previous(self, db: Connection) -> dict | None:
        row = db.execute(text("""
            SELECT action, target, params_digest, result FROM command_receipt
            WHERE actor_id = :actor_id AND request_id = :request_id
        """), vars(self)).one_or_none()
        if row is None:
            return None
        if (row.action, row.target, row.params_digest) != (self.action, self.target, self.params_digest):
            raise HTTPException(409, "请求号已用于其他操作或内容。修改内容请使用新请求号。")
        return row.result

    def record(self, db: Connection, status: int, result: dict) -> None:
        db.execute(text("""
            INSERT INTO command_receipt
                (actor_id, request_id, action, target, params_digest, http_status, result)
            VALUES (:actor_id, :request_id, :action, :target, :params_digest, :status, :result)
        """), {**vars(self), "status": status, "result": Jsonb(result)})
