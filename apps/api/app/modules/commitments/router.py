"""Weekly commitments: each person's top 3 outcomes, set on Monday and
closed out on Friday (done, partly done or missed, with a note)."""

from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CoordinatorOrFounder, SignedIn

router = APIRouter(prefix="/commitments", tags=["commitments"])


def week_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


class Commitment(BaseModel):
    id: UUID
    rank: int
    outcome: str
    status: str
    close_note: str | None
    closed_at: datetime | None


class Week(BaseModel):
    week_start: date
    can_edit: bool
    closing: bool
    items: list[Commitment]


class WeekBody(BaseModel):
    outcomes: list[str] = Field(min_length=1, max_length=3)


class CloseBody(BaseModel):
    status: Literal["done", "partly", "missed"]
    note: str | None = Field(default=None, max_length=1000)


class TeamRow(BaseModel):
    user_id: UUID
    full_name: str
    items: list[Commitment]


_COLS = "id, rank, outcome, status, close_note, closed_at"


async def _items(conn: asyncpg.Connection, user_id: UUID, week: date) -> list[Commitment]:
    rows = await conn.fetch(
        f"select {_COLS} from work.weekly_commitments"
        " where user_id = $1 and week_start = $2 order by rank",
        user_id,
        week,
    )
    return [Commitment(**dict(r)) for r in rows]


def _week(user_id: UUID, week: date, items: list[Commitment]) -> Week:
    today = clock.now_wat().date()
    current = week == week_of(today)
    return Week(
        week_start=week,
        can_edit=current and all(i.status == "open" for i in items),
        closing=current and today.weekday() >= 3 or week < week_of(today),
        items=items,
    )


@router.get("", response_model=Week)
async def my_week(user: SignedIn, week: date | None = None) -> Week:
    w = week_of(week or clock.now_wat().date())
    async with db.connection() as conn:
        return _week(user.id, w, await _items(conn, user.id, w))


@router.put("", response_model=Week)
async def set_week(body: WeekBody, user: SignedIn, request: Request) -> Week:
    if user.is_founder:
        raise ApiError(403, "forbidden", "Weekly commitments are for staff")
    outcomes = [o.strip() for o in body.outcomes if o.strip()]
    if not outcomes or any(len(o) < 3 or len(o) > 300 for o in outcomes):
        raise ApiError(422, "invalid", "Each outcome needs 3 to 300 characters")
    w = week_of(clock.now_wat().date())
    async with db.transaction() as conn:
        closed = await conn.fetchval(
            """select count(*) from work.weekly_commitments
                where user_id = $1 and week_start = $2 and status <> 'open'""",
            user.id,
            w,
        )
        if closed:
            raise ApiError(409, "closing", "This week is being closed out; outcomes are fixed")
        for rank, text in enumerate(outcomes, start=1):
            await conn.execute(
                """insert into work.weekly_commitments (user_id, week_start, rank, outcome)
                   values ($1, $2, $3, $4)
                   on conflict (user_id, week_start, rank)
                   do update set outcome = excluded.outcome""",
                user.id,
                w,
                rank,
                text,
            )
        await conn.execute(
            """delete from work.weekly_commitments
                where user_id = $1 and week_start = $2 and rank > $3""",
            user.id,
            w,
            len(outcomes),
        )
        await write_audit(
            conn,
            user.actor(request),
            "commitments.set",
            "weekly_commitments",
            None,
            after={"week_start": str(w), "outcomes": outcomes},
        )
        return _week(user.id, w, await _items(conn, user.id, w))


@router.post("/{commitment_id}/close", response_model=Week)
async def close(commitment_id: UUID, body: CloseBody, user: SignedIn, request: Request) -> Week:
    if body.status != "done" and not (body.note and body.note.strip()):
        raise ApiError(422, "missing", "Say briefly why it was not fully done")
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """update work.weekly_commitments
                  set status = $3, close_note = $4, closed_at = now()
                where id = $1 and user_id = $2 returning week_start""",
            commitment_id,
            user.id,
            body.status,
            body.note,
        )
        if r is None:
            raise ApiError(404, "not_found", "No such commitment")
        await write_audit(
            conn,
            user.actor(request),
            "commitments.closed",
            "weekly_commitment",
            commitment_id,
            after={"status": body.status, "note": body.note},
        )
        return _week(user.id, r["week_start"], await _items(conn, user.id, r["week_start"]))


@router.get("/team", response_model=list[TeamRow])
async def team(_: CoordinatorOrFounder, week: date | None = None) -> list[TeamRow]:
    w = week_of(week or clock.now_wat().date())
    async with db.connection() as conn:
        users = await conn.fetch(
            """select id, full_name from core.users
                where status = 'active' and role <> 'founder' order by full_name"""
        )
        return [
            TeamRow(user_id=u["id"], full_name=u["full_name"], items=await _items(conn, u["id"], w))
            for u in users
        ]
