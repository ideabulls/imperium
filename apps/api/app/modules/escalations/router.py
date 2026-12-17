"""Escalations: Bimad and the coordinator see all; staff see their own."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn

router = APIRouter(prefix="/escalations", tags=["escalations"])


class Escalation(BaseModel):
    id: UUID
    rule_key: str
    subject_user_id: UUID | None
    subject_name: str | None
    record_type: str | None
    record_id: UUID | None
    level: int
    status: str
    title: str
    detail: str | None
    opened_at: datetime
    raised_at: datetime
    resolved_at: datetime | None
    resolution: str | None


class ResolveBody(BaseModel):
    note: str = Field(min_length=2, max_length=500)


_SELECT = """select e.id, e.rule_key, e.subject_user_id, u.full_name as subject_name,
                    e.record_type, e.record_id, e.level, e.status, e.title, e.detail,
                    e.opened_at, e.raised_at, e.resolved_at, e.resolution
               from work.escalations e left join core.users u on u.id = e.subject_user_id"""


@router.get("", response_model=list[Escalation])
async def list_escalations(
    user: SignedIn, status: Literal["open", "resolved"] = "open"
) -> list[Escalation]:
    where = "e.status = $1"
    args: list[object] = [status]
    if not (user.is_founder or user.is_coordinator):
        args.append(user.id)
        where += " and e.subject_user_id = $2"
    async with db.connection() as conn:
        rows = await conn.fetch(
            f"{_SELECT} where {where} order by e.level desc, e.raised_at desc limit 200", *args
        )
    return [Escalation(**dict(r)) for r in rows]


@router.post("/{esc_id}/resolve", response_model=Escalation)
async def resolve(esc_id: UUID, body: ResolveBody, user: Founder, request: Request) -> Escalation:
    async with db.transaction() as conn:
        r = await conn.execute(
            """update work.escalations set status = 'resolved', resolved_at = now(),
                      resolved_by = $2, resolution = $3
                where id = $1 and status = 'open'""",
            esc_id,
            user.id,
            body.note,
        )
        if r.endswith(" 0"):
            raise ApiError(404, "not_found", "No open escalation with that id")
        await write_audit(
            conn,
            user.actor(request),
            "escalation.resolved",
            "escalation",
            esc_id,
            after={"note": body.note},
        )
        row = await conn.fetchrow(f"{_SELECT} where e.id = $1", esc_id)
    return Escalation(**dict(row))
