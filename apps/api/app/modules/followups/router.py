"""Follow-up questions: Bimad asks one person something; it is asked first in
their next check-in (or at the top of today's, if still open)."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.checkins.engine import ask_now

router = APIRouter(prefix="/followups", tags=["followups"])


class Followup(BaseModel):
    id: UUID
    user_id: UUID
    full_name: str
    question: str
    ask_on: date
    status: str
    answer: Any | None
    answered_at: datetime | None
    task_id: UUID | None
    created_at: datetime


class FollowupBody(BaseModel):
    user_id: UUID
    question: str = Field(min_length=3, max_length=500)
    task_id: UUID | None = None


_SELECT = """select f.id, f.user_id, u.full_name, f.question, f.ask_on, f.status,
                    f.answer -> 'value' as answer, f.answered_at, f.task_id, f.created_at
               from work.followups f join core.users u on u.id = f.user_id"""


async def create_followup(
    conn: asyncpg.Connection,
    user_id: UUID,
    question: str,
    created_by: UUID | None,
    task_id: UUID | None = None,
    draft_id: UUID | None = None,
) -> UUID:
    ok = await conn.fetchval(
        "select 1 from core.users where id = $1 and status = 'active' and role <> 'founder'",
        user_id,
    )
    if not ok:
        raise ApiError(422, "invalid_user", "Follow-ups go to an active staff member")
    today = clock.now_wat().date()
    open_checkin = await conn.fetchval(
        "select id from work.checkins where user_id = $1 and day = $2 and status = 'open'",
        user_id,
        today,
    )
    has_checkin = await conn.fetchval(
        "select 1 from work.checkins where user_id = $1 and day = $2", user_id, today
    )
    if open_checkin or (
        not has_checkin
        and await conn.fetchval("select core.is_working_day($1, $2)", today, user_id)
    ):
        ask_on = today
    else:
        ask_on = await conn.fetchval(
            """select min(g::date) from generate_series($1::date + 1, $1::date + 60, '1 day') g
                where core.is_working_day(g::date, $2)""",
            today,
            user_id,
        )
    fid: UUID = await conn.fetchval(
        """insert into work.followups (user_id, question, ask_on, task_id, draft_id, created_by)
           values ($1, $2, $3, $4, $5, $6) returning id""",
        user_id,
        question.strip(),
        ask_on,
        task_id,
        draft_id,
        created_by,
    )
    if open_checkin:
        await ask_now(conn, fid, open_checkin)
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
               values ($1, 'followup.asked', 'checkin', $2,
                       'Bimad added a question to today''s check-in')""",
            user_id,
            open_checkin,
        )
    return fid


@router.get("", response_model=list[Followup])
async def list_followups(
    _: Founder, status: Literal["open", "answered", "all"] = "open"
) -> list[Followup]:
    where = {
        "open": "where f.status in ('pending', 'asked')",
        "answered": "where f.status = 'answered'",
        "all": "",
    }[status]
    async with db.connection() as conn:
        rows = await conn.fetch(f"{_SELECT} {where} order by f.created_at desc limit 200")
    return [Followup(**dict(r)) for r in rows]


@router.post("", response_model=Followup, status_code=201)
async def create(body: FollowupBody, user: Founder, request: Request) -> Followup:
    async with db.transaction() as conn:
        fid = await create_followup(conn, body.user_id, body.question, user.id, body.task_id)
        await write_audit(
            conn,
            user.actor(request),
            "followup.created",
            "followup",
            fid,
            after={"user_id": str(body.user_id), "question": body.question},
        )
        r = await conn.fetchrow(f"{_SELECT} where f.id = $1", fid)
    return Followup(**dict(r))


@router.post("/{followup_id}/cancel", response_model=Followup)
async def cancel(followup_id: UUID, user: Founder, request: Request) -> Followup:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """with old as (select id, checkin_item_id from work.followups
                             where id = $1 and status in ('pending', 'asked') for update)
               update work.followups f set status = 'cancelled', checkin_item_id = null
                 from old where f.id = old.id returning old.checkin_item_id""",
            followup_id,
        )
        if r is None:
            raise ApiError(409, "not_open", "Only an unanswered follow-up can be cancelled")
        if r["checkin_item_id"]:
            await conn.execute(
                """delete from work.checkin_items i using work.checkins c
                    where i.id = $1 and c.id = i.checkin_id and c.status = 'open'
                      and i.answer is null""",
                r["checkin_item_id"],
            )
        await write_audit(conn, user.actor(request), "followup.cancelled", "followup", followup_id)
        row = await conn.fetchrow(f"{_SELECT} where f.id = $1", followup_id)
    return Followup(**dict(row))
