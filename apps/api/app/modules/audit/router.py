from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.core import db
from app.core.security import Founder

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditEvent(BaseModel):
    seq: int
    occurred_at: datetime
    actor_type: str
    actor_id: UUID | None
    actor_name: str | None
    action: str
    record_type: str
    record_id: UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class AuditPage(BaseModel):
    items: list[AuditEvent]
    next_before_seq: int | None
    chain_ok: bool | None = None


@router.get("", response_model=AuditPage)
async def list_events(
    _: Founder,
    limit: int = Query(50, ge=1, le=200),
    before_seq: int | None = None,
    record_type: str | None = None,
    verify: bool = False,
) -> AuditPage:
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select e.seq, e.occurred_at, e.actor_type::text as actor_type, e.actor_id,
                      u.full_name as actor_name, e.action, e.record_type, e.record_id,
                      e.before, e.after
                 from audit.events e left join core.users u on u.id = e.actor_id
                where ($1::bigint is null or e.seq < $1)
                  and ($2::text is null or e.record_type = $2)
                order by e.seq desc limit $3""",
            before_seq,
            record_type,
            limit,
        )
        chain_ok = None
        if verify:
            from app.core.config import get_settings

            async with conn.transaction():
                await conn.execute(
                    "select set_config('imperium.audit_hash_key', $1, true)",
                    get_settings().audit_hash_key or "",
                )
                chain_ok = await conn.fetchval("select audit.verify_chain()") is None
    items = [AuditEvent(**dict(r)) for r in rows]
    nxt = items[-1].seq if len(items) == limit else None
    return AuditPage(items=items, next_before_seq=nxt, chain_ok=chain_ok)
