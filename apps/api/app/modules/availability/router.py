"""Holidays, staff leave and Bimad's own leave. Queen (coordinator) and Bimad
write; everyone reads company holidays, their own leave and the founder banner."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field, model_validator

from app.core import db
from app.core.audit import write_audit
from app.core.clock import now_wat
from app.core.errors import ApiError
from app.core.security import CoordinatorOrFounder, Founder, SignedIn

router = APIRouter(prefix="/availability", tags=["availability"])

LeaveKind = Literal["annual", "casual", "sick", "travel", "field_day"]


class Holiday(BaseModel):
    id: UUID
    day: date
    name: str


class HolidayBody(BaseModel):
    day: date
    name: str = Field(min_length=2, max_length=120)


class Leave(BaseModel):
    id: UUID
    user_id: UUID
    user_name: str
    kind: LeaveKind
    starts_on: date
    ends_on: date
    half_day: Literal["morning", "afternoon"] | None
    note: str | None
    status: str


class LeaveBody(BaseModel):
    user_id: UUID
    kind: LeaveKind
    starts_on: date
    ends_on: date
    half_day: Literal["morning", "afternoon"] | None = None
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _dates(self) -> "LeaveBody":
        if self.ends_on < self.starts_on:
            raise ValueError("End date is before start date")
        if self.half_day and self.ends_on != self.starts_on:
            raise ValueError("A half day must start and end on the same date")
        return self


class FounderLeave(BaseModel):
    id: UUID
    starts_on: date
    ends_on: date
    note: str | None


class FounderLeaveBody(BaseModel):
    starts_on: date
    ends_on: date
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _dates(self) -> "FounderLeaveBody":
        if self.ends_on < self.starts_on:
            raise ValueError("End date is before start date")
        return self


# Holidays -----------------------------------------------------------------


@router.get("/holidays", response_model=list[Holiday])
async def holidays(_: SignedIn, year: int | None = None) -> list[Holiday]:
    y = year or now_wat().year
    async with db.connection() as conn:
        rows = await conn.fetch(
            "select id, day, name from core.holidays"
            " where extract(year from day) = $1 order by day",
            y,
        )
    return [Holiday(**dict(r)) for r in rows]


@router.post("/holidays", response_model=Holiday, status_code=201)
async def add_holiday(body: HolidayBody, user: CoordinatorOrFounder, request: Request) -> Holiday:
    async with db.transaction() as conn:
        if await conn.fetchval("select 1 from core.holidays where day = $1", body.day):
            raise ApiError(409, "duplicate", "That date is already a holiday")
        r = await conn.fetchrow(
            "insert into core.holidays (day, name, created_by) values ($1, $2, $3) "
            "returning id, day, name",
            body.day,
            body.name.strip(),
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "holiday.added",
            "holiday",
            r["id"],
            after={"day": str(body.day), "name": body.name},
        )
    return Holiday(**dict(r))


@router.delete("/holidays/{holiday_id}", status_code=204)
async def remove_holiday(holiday_id: UUID, user: CoordinatorOrFounder, request: Request) -> None:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            "delete from core.holidays where id = $1 returning day, name", holiday_id
        )
        if r is None:
            raise ApiError(404, "not_found", "No such holiday")
        await write_audit(
            conn,
            user.actor(request),
            "holiday.removed",
            "holiday",
            holiday_id,
            before={"day": str(r["day"]), "name": r["name"]},
        )


# Staff leave ----------------------------------------------------------------

_LEAVE = """select l.id, l.user_id, u.full_name as user_name, l.kind::text as kind, l.starts_on,
                   l.ends_on, l.half_day::text as half_day, l.note, l.status
              from core.leave_entries l join core.users u on u.id = l.user_id"""


@router.get("/leave", response_model=list[Leave])
async def list_leave(
    user: SignedIn,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> list[Leave]:
    everyone = user.is_founder or user.is_coordinator
    async with db.connection() as conn:
        rows = await conn.fetch(
            _LEAVE
            + """ where l.status = 'active'
                    and ($1::date is null or l.ends_on >= $1)
                    and ($2::date is null or l.starts_on <= $2)
                    and ($3 or l.user_id = $4)
                  order by l.starts_on, u.full_name""",
            from_,
            to,
            everyone,
            user.id,
        )
    return [Leave(**dict(r)) for r in rows]


@router.post("/leave", response_model=Leave, status_code=201)
async def add_leave(body: LeaveBody, user: CoordinatorOrFounder, request: Request) -> Leave:
    async with db.transaction() as conn:
        target = await conn.fetchrow(
            "select role::text as role, status::text as status from core.users where id = $1",
            body.user_id,
        )
        if target is None or target["status"] != "active":
            raise ApiError(422, "invalid", "Choose an active staff member")
        if target["role"] == "founder":
            raise ApiError(422, "invalid", "Bimad's own leave is set under Founder leave")
        overlap = await conn.fetchval(
            """select 1 from core.leave_entries where user_id = $1 and status = 'active'
                and starts_on <= $3 and ends_on >= $2""",
            body.user_id,
            body.starts_on,
            body.ends_on,
        )
        if overlap:
            raise ApiError(409, "overlap", "This person already has leave on some of these dates")
        lid = await conn.fetchval(
            """insert into core.leave_entries (user_id, kind, starts_on, ends_on, half_day, note,
                 created_by)
               values ($1, $2::core.leave_kind, $3, $4, $5::core.half_day, $6, $7) returning id""",
            body.user_id,
            body.kind,
            body.starts_on,
            body.ends_on,
            body.half_day,
            body.note,
            user.id,
        )
        # Leave entered for today takes effect at once: a later sprint's check-in
        # builder skips this person and moves their hats to the backup.
        await write_audit(
            conn,
            user.actor(request),
            "leave.added",
            "leave",
            lid,
            after=body.model_dump(mode="json"),
        )
        r = await conn.fetchrow(_LEAVE + " where l.id = $1", lid)
    return Leave(**dict(r))


@router.post("/leave/{leave_id}/cancel", response_model=Leave)
async def cancel_leave(leave_id: UUID, user: CoordinatorOrFounder, request: Request) -> Leave:
    async with db.transaction() as conn:
        n = await conn.execute(
            "update core.leave_entries set status = 'cancelled'"
            " where id = $1 and status = 'active'",
            leave_id,
        )
        if n.endswith(" 0"):
            raise ApiError(404, "not_found", "No such active leave")
        await write_audit(conn, user.actor(request), "leave.cancelled", "leave", leave_id)
        r = await conn.fetchrow(_LEAVE + " where l.id = $1", leave_id)
    return Leave(**dict(r))


# Founder leave --------------------------------------------------------------


@router.get("/founder-leave", response_model=list[FounderLeave])
async def founder_leave(_: SignedIn) -> list[FounderLeave]:
    """Current and upcoming leave for Bimad; the first entry drives the staff banner."""
    today = now_wat().date()
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select id, starts_on, ends_on, note from core.founder_leave
                where status = 'active' and ends_on >= $1 order by starts_on""",
            today,
        )
    return [FounderLeave(**dict(r)) for r in rows]


@router.post("/founder-leave", response_model=FounderLeave, status_code=201)
async def add_founder_leave(
    body: FounderLeaveBody, user: Founder, request: Request
) -> FounderLeave:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """insert into core.founder_leave (starts_on, ends_on, note, created_by)
               values ($1, $2, $3, $4) returning id, starts_on, ends_on, note""",
            body.starts_on,
            body.ends_on,
            body.note,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "founder_leave.added",
            "founder_leave",
            r["id"],
            after=body.model_dump(mode="json"),
        )
    return FounderLeave(**dict(r))


@router.post("/founder-leave/{leave_id}/cancel", status_code=204)
async def cancel_founder_leave(leave_id: UUID, user: Founder, request: Request) -> None:
    async with db.transaction() as conn:
        n = await conn.execute(
            "update core.founder_leave set status = 'cancelled'"
            " where id = $1 and status = 'active'",
            leave_id,
        )
        if n.endswith(" 0"):
            raise ApiError(404, "not_found", "No such active leave")
        await write_audit(
            conn, user.actor(request), "founder_leave.cancelled", "founder_leave", leave_id
        )
