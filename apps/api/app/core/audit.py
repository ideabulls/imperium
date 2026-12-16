"""Audit writer. Always called with the connection of the transaction that
made the change, so the change and its audit event commit or fail together."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import asyncpg

from app.core.config import get_settings


@dataclass(frozen=True)
class Actor:
    type: str  # user, imperium, system
    id: UUID | None = None
    role: str | None = None
    ip: str | None = None
    device: str | None = None
    request_id: str | None = None


SYSTEM = Actor(type="system")


async def write_audit(
    conn: asyncpg.Connection,
    actor: Actor,
    action: str,
    record_type: str,
    record_id: UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    key = get_settings().audit_hash_key or ""
    await conn.execute("select set_config('imperium.audit_hash_key', $1, true)", key)
    await conn.execute(
        """
        insert into audit.events
          (actor_type, actor_id, actor_role, action, record_type, record_id,
           before, after, ip_address, device, request_id)
        values ($1::core.actor_type, $2, $3::core.user_role, $4, $5, $6, $7, $8,
                $9::inet, $10, $11)
        """,
        actor.type,
        actor.id,
        actor.role,
        action,
        record_type,
        record_id,
        before,
        after,
        actor.ip,
        actor.device,
        actor.request_id,
    )
