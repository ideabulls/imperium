"""Meeting Memory and the Decision Log. Anyone can record a meeting with the
close-meeting form: summary, decisions, actions. Actions become suggested tasks
that Bimad approves; decisions recorded by staff wait for Bimad to confirm."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn

router = APIRouter(tags=["meetings"])

Kind = Literal["internal", "client", "vendor", "government", "other"]


class ActionIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    owner_id: UUID | None = None
    due_on: date | None = None


class DecisionIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    decision: str = Field(min_length=3, max_length=2000)
    reason: str | None = Field(default=None, max_length=2000)
    revisit_on: date | None = None


class MeetingBody(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    held_on: date | None = None
    kind: Kind = "internal"
    counterpart: str | None = Field(default=None, max_length=200)
    attendee_ids: list[UUID] = Field(default_factory=list, max_length=20)
    summary: str | None = Field(default=None, max_length=4000)
    objective_id: UUID | None = None
    decisions: list[DecisionIn] = Field(default_factory=list, max_length=10)
    actions: list[ActionIn] = Field(default_factory=list, max_length=15)


class Decision(BaseModel):
    id: UUID
    title: str
    decision: str
    reason: str | None
    decided_on: date
    status: str
    meeting_id: UUID | None
    meeting_title: str | None
    objective_id: UUID | None
    revisit_on: date | None
    created_by_name: str | None
    reversed_reason: str | None
    created_at: datetime


class MeetingAction(BaseModel):
    task_id: UUID
    number: int
    title: str
    owner_name: str | None
    state: str
    due_on: date | None


class Meeting(BaseModel):
    id: UUID
    title: str
    held_on: date
    kind: str
    counterpart: str | None
    attendees: list[str]
    summary: str | None
    objective_id: UUID | None
    created_by_name: str | None
    decisions: list[Decision]
    actions: list[MeetingAction]


class DecisionBody(DecisionIn):
    objective_id: UUID | None = None
    decided_on: date | None = None


class ReverseBody(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


_DEC = """select d.*, m.title as meeting_title, u.full_name as created_by_name
            from work.decisions d left join work.meetings m on m.id = d.meeting_id
            left join core.users u on u.id = d.created_by"""


def _decision(r: asyncpg.Record) -> Decision:
    return Decision(**{k: r[k] for k in Decision.model_fields})


async def _meeting(conn: asyncpg.Connection, mid: UUID) -> Meeting:
    m = await conn.fetchrow(
        """select m.*, u.full_name as created_by_name,
                  array(select full_name from core.users where id = any(m.attendee_ids)
                        order by full_name) as attendees
             from work.meetings m left join core.users u on u.id = m.created_by
            where m.id = $1""",
        mid,
    )
    if m is None:
        raise ApiError(404, "not_found", "No such meeting")
    decs = await conn.fetch(_DEC + " where d.meeting_id = $1 order by d.created_at", mid)
    acts = await conn.fetch(
        """select t.id as task_id, t.number, t.title, u.full_name as owner_name,
                  t.state::text as state, t.due_on
             from work.tasks t left join core.users u on u.id = t.owner_id
            where t.meeting_id = $1 order by t.number""",
        mid,
    )
    return Meeting(
        id=m["id"],
        title=m["title"],
        held_on=m["held_on"],
        kind=m["kind"],
        counterpart=m["counterpart"],
        attendees=list(m["attendees"]),
        summary=m["summary"],
        objective_id=m["objective_id"],
        created_by_name=m["created_by_name"],
        decisions=[_decision(d) for d in decs],
        actions=[MeetingAction(**dict(a)) for a in acts],
    )


@router.get("/meetings", response_model=list[Meeting])
async def list_meetings(user: SignedIn, limit: int = 30) -> list[Meeting]:
    async with db.connection() as conn:
        if user.is_founder or user.is_coordinator:
            ids = await conn.fetch(
                "select id from work.meetings order by held_on desc, created_at desc limit $1",
                min(limit, 100),
            )
        else:
            ids = await conn.fetch(
                """select id from work.meetings where created_by = $1 or $1 = any(attendee_ids)
                    order by held_on desc, created_at desc limit $2""",
                user.id,
                min(limit, 100),
            )
        return [await _meeting(conn, r["id"]) for r in ids]


@router.post("/meetings", response_model=Meeting, status_code=201)
async def close_meeting(body: MeetingBody, user: SignedIn, request: Request) -> Meeting:
    day = body.held_on or clock.now_wat().date()
    async with db.transaction() as conn:
        attendees = list(dict.fromkeys([*body.attendee_ids, user.id]))
        mid = await conn.fetchval(
            """insert into work.meetings (title, held_on, kind, counterpart, attendee_ids, summary,
                   objective_id, created_by)
               values ($1, $2, $3, $4, $5, $6, $7, $8) returning id""",
            body.title.strip(),
            day,
            body.kind,
            body.counterpart,
            attendees,
            body.summary,
            body.objective_id,
            user.id,
        )
        status = "active" if user.is_founder else "proposed"
        for d in body.decisions:
            await conn.execute(
                """insert into work.decisions (title, decision, reason, decided_on, status,
                       meeting_id, objective_id, revisit_on, created_by, confirmed_by, confirmed_at)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
                d.title,
                d.decision,
                d.reason,
                day,
                status,
                mid,
                body.objective_id,
                d.revisit_on,
                user.id,
                user.id if user.is_founder else None,
                clock.now_wat() if user.is_founder else None,
            )
        for a in body.actions:
            tid = await conn.fetchval(
                """insert into work.tasks (title, owner_id, due_on, original_due_on, state, source,
                       meeting_id, objective_id, description, created_by)
                   values ($1, $2, $3, $3, 'suggested', 'meeting', $4, $5, $6, $7) returning id""",
                a.title,
                a.owner_id,
                a.due_on,
                mid,
                body.objective_id,
                f"From the meeting: {body.title}",
                user.id,
            )
            await conn.execute(
                """insert into work.task_events (task_id, actor_id, kind, to_state, note)
                   values ($1, $2, 'created', 'suggested', 'Action from a meeting')""",
                tid,
                user.id,
            )
        founder = await conn.fetchval(
            "select id from core.users where role = 'founder' and status = 'active' limit 1"
        )
        if founder and founder != user.id and (body.actions or body.decisions):
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, record_id,
                       title) values ($1, 'meeting.closed', 'meeting', $2, $3)""",
                founder,
                mid,
                f"{user.full_name} recorded '{body.title}': {len(body.actions)} action(s), "
                f"{len(body.decisions)} decision(s) to approve",
            )
        await write_audit(
            conn,
            user.actor(request),
            "meeting.recorded",
            "meeting",
            mid,
            after={
                "title": body.title,
                "actions": len(body.actions),
                "decisions": len(body.decisions),
            },
        )
        return await _meeting(conn, mid)


@router.get("/decisions", response_model=list[Decision])
async def list_decisions(
    _: SignedIn, status: Literal["active", "proposed", "all"] = "active", q: str | None = None
) -> list[Decision]:
    where: list[str] = ["true"]
    args: list[str] = []
    if status != "all":
        args.append(status)
        where.append(f"d.status = ${len(args)}")
    if q:
        args.append(f"%{q}%")
        where.append(f"(d.title ilike ${len(args)} or d.decision ilike ${len(args)})")
    async with db.connection() as conn:
        rows = await conn.fetch(
            _DEC + " where " + " and ".join(where) + " order by d.decided_on desc limit 200", *args
        )
    return [_decision(r) for r in rows]


@router.post("/decisions", response_model=Decision, status_code=201)
async def log_decision(body: DecisionBody, user: Founder, request: Request) -> Decision:
    async with db.transaction() as conn:
        did = await conn.fetchval(
            """insert into work.decisions (title, decision, reason, decided_on, status,
                   objective_id, revisit_on, created_by, confirmed_by, confirmed_at)
               values ($1, $2, $3, $4, 'active', $5, $6, $7, $7, now()) returning id""",
            body.title,
            body.decision,
            body.reason,
            body.decided_on or clock.now_wat().date(),
            body.objective_id,
            body.revisit_on,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "decision.logged",
            "decision",
            did,
            after=body.model_dump(mode="json"),
        )
        return _decision(await conn.fetchrow(_DEC + " where d.id = $1", did))


@router.post("/decisions/{did}/{action}", response_model=Decision)
async def decide(
    did: UUID,
    action: Literal["confirm", "reject", "reverse"],
    user: Founder,
    request: Request,
    body: ReverseBody | None = None,
) -> Decision:
    allowed = {"confirm": ("proposed",), "reject": ("proposed",), "reverse": ("active",)}[action]
    new = {"confirm": "active", "reject": "rejected", "reverse": "reversed"}[action]
    if action == "reverse" and not body:
        raise ApiError(422, "missing", "Give a reason for reversing")
    async with db.transaction() as conn:
        cur = await conn.fetchval("select status from work.decisions where id = $1", did)
        if cur is None:
            raise ApiError(404, "not_found", "No such decision")
        if cur not in allowed:
            raise ApiError(409, "wrong_state", f"Can't {action} a decision that is {cur}")
        await conn.execute(
            """update work.decisions set status = $2,
                      confirmed_by = coalesce($3, confirmed_by),
                      confirmed_at = case when $3::uuid is null then confirmed_at else now() end,
                      reversed_reason = $4
                where id = $1""",
            did,
            new,
            user.id if new == "active" else None,
            body.reason if body else None,
        )
        await write_audit(
            conn,
            user.actor(request),
            f"decision.{action}",
            "decision",
            did,
            after={"reason": body.reason if body else None},
        )
        return _decision(await conn.fetchrow(_DEC + " where d.id = $1", did))
