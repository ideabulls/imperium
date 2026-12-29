"""Tasks and accountability (Sprint 3).

Bimad creates and assigns tasks. The owner acknowledges or pushes back within
2 working hours, starts, blocks with a named reason, and finishes with proof.
Bimad verifies or reopens. Every change is a task event and an audit event.
Queen (coordinator) sees the team board read-only.
"""

from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.clock import now_wat
from app.core.errors import ApiError
from app.core.security import CoordinatorOrFounder, CurrentUser, Founder, SignedIn

router = APIRouter(prefix="/tasks", tags=["tasks"])

Priority = Literal["low", "normal", "high", "urgent"]
Effort = Literal["small", "medium", "large"]
OPEN = ("assigned", "acknowledged", "pushed_back", "in_progress", "blocked")
CLOSED = ("verified", "cancelled")


class Task(BaseModel):
    id: UUID
    number: int
    title: str
    description: str | None
    definition_of_done: str | None
    hat_id: UUID | None
    hat_name: str | None
    owner_id: UUID | None
    owner_name: str | None
    state: str
    priority: str
    effort_size: str | None
    source: str
    objective_id: UUID | None
    objective_title: str | None
    initiative_id: UUID | None
    initiative_number: int | None
    meeting_id: UUID | None
    due_on: date | None
    original_due_on: date | None
    slip_count: int
    overdue: bool
    assigned_at: datetime | None
    ack_due_at: datetime | None
    ack_overdue: bool
    acknowledged_at: datetime | None
    started_at: datetime | None
    blocked_reason: str | None
    blocked_by_user_id: UUID | None
    blocked_by_name: str | None
    pushback_reason: str | None
    done_at: datetime | None
    proof: str | None
    verified_at: datetime | None
    closed_reason: str | None
    # Set on tasks that come from the year plan or a realignment.
    starts_on: date | None
    country: str | None
    division: str | None
    supports: str | None
    kpi: str | None
    kpi_target: str | None
    needs: str | None
    progress_pct: int
    plan_period: str | None
    created_at: datetime
    updated_at: datetime


class TaskEvent(BaseModel):
    id: UUID
    kind: str
    actor_name: str | None
    from_state: str | None
    to_state: str | None
    note: str | None
    data: dict[str, Any] | None
    created_at: datetime


Helped = Literal["yes", "no", "too_early"]


class TaskDetail(Task):
    events: list[TaskEvent]
    # Founder only: a verdict on Imperium's recommendation, not on the person.
    from_recommendation: bool = False
    helped: Helped | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    definition_of_done: str | None = Field(default=None, max_length=1000)
    owner_id: UUID | None = None
    hat_id: UUID | None = None
    priority: Priority = "normal"
    effort_size: Effort | None = None
    due_on: date | None = None
    objective_id: UUID | None = None


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    definition_of_done: str | None = Field(default=None, max_length=1000)
    owner_id: UUID | None = None
    hat_id: UUID | None = None
    priority: Priority | None = None
    effort_size: Effort | None = None
    due_on: date | None = None
    objective_id: UUID | None = None


Action = Literal[
    "acknowledge",
    "push_back",
    "start",
    "block",
    "unblock",
    "done",
    "verify",
    "reopen",
    "approve",
    "cancel",
    "rate",
    "comment",
    "progress",
    "support",
]


class ActionBody(BaseModel):
    action: Action
    note: str | None = Field(default=None, max_length=2000)
    proof: str | None = Field(default=None, max_length=2000)
    blocked_by_user_id: UUID | None = None
    # Did Imperium's recommendation help? Asked on verify and rate.
    helped: Helped | None = None
    progress_pct: int | None = Field(default=None, ge=0, le=100)


# action -> (who may do it, allowed from-states, to-state, required field)
RULES: dict[str, tuple[str, tuple[str, ...], str | None, str | None]] = {
    "acknowledge": ("owner", ("assigned",), "acknowledged", None),
    "push_back": ("owner", ("assigned", "acknowledged"), "pushed_back", "note"),
    "start": ("owner", ("acknowledged",), "in_progress", None),
    "block": ("owner", ("acknowledged", "in_progress"), "blocked", "note"),
    "unblock": ("owner_or_founder", ("blocked",), "in_progress", None),
    "done": ("owner", ("acknowledged", "in_progress", "blocked"), "done", "proof"),
    "verify": ("founder", ("done",), "verified", None),
    "reopen": ("founder", ("done",), "in_progress", "note"),
    "approve": ("founder", ("suggested",), None, None),
    "cancel": ("founder", ("suggested", "approved", *OPEN, "done"), "cancelled", "note"),
    "rate": ("founder", ("verified",), None, None),
    "comment": ("involved", (), None, "note"),
    "progress": ("owner", ("acknowledged", "in_progress", "blocked"), None, None),
    "support": ("owner", OPEN, None, "note"),
}

_SELECT = """
select t.*, t.state::text as state, t.priority::text as priority,
       t.effort_size::text as effort_size,
       h.name as hat_name, o.full_name as owner_name, b.full_name as blocked_by_name,
       obj.title as objective_title, ini.number as initiative_number, pi.period as plan_period,
       (t.due_on is not null and t.due_on < $1
        and t.state not in ('done', 'verified', 'cancelled')) as overdue,
       (t.state = 'assigned' and t.ack_due_at is not null and t.ack_due_at < now()) as ack_overdue
  from work.tasks t
  left join core.hats h on h.id = t.hat_id
  left join core.users o on o.id = t.owner_id
  left join core.users b on b.id = t.blocked_by_user_id
  left join work.objectives obj on obj.id = t.objective_id
  left join work.initiatives ini on ini.id = t.initiative_id
  left join work.plan_items pi on pi.id = t.plan_item_id
"""


def _task(r: asyncpg.Record) -> Task:
    return Task(**{k: r[k] for k in Task.model_fields})


def _today() -> date:
    return now_wat().date()


async def _founder_id(conn: asyncpg.Connection) -> UUID | None:
    v: UUID | None = await conn.fetchval(
        "select id from core.users where role = 'founder' and status = 'active' limit 1"
    )
    return v


async def _notify(
    conn: asyncpg.Connection, to: UUID | None, kind: str, task_id: UUID, title: str
) -> None:
    if to is None:
        return
    await conn.execute(
        """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
           values ($1, $2, 'task', $3, $4)""",
        to,
        kind,
        task_id,
        title,
    )


async def _event(
    conn: asyncpg.Connection,
    task_id: UUID,
    actor: UUID | None,
    kind: str,
    from_state: str | None = None,
    to_state: str | None = None,
    note: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        """insert into work.task_events (task_id, actor_id, kind, from_state, to_state, note, data)
           values ($1, $2, $3, $4::work.task_state, $5::work.task_state, $6, $7)""",
        task_id,
        actor,
        kind,
        from_state,
        to_state,
        note,
        data,
    )


async def _check_owner(conn: asyncpg.Connection, owner_id: UUID) -> None:
    ok = await conn.fetchval(
        "select 1 from core.users where id = $1 and status = 'active' and role <> 'founder'",
        owner_id,
    )
    if not ok:
        raise ApiError(422, "invalid_owner", "Tasks go to an active staff member")


async def _ack_due(conn: asyncpg.Connection, owner_id: UUID) -> datetime:
    hours = await conn.fetchval(
        "select (value #>> '{}')::numeric from core.settings where key = 'task_ack_working_hours'"
    )
    v: datetime = await conn.fetchval(
        "select core.add_working_hours(now(), $1, $2)", hours or 2, owner_id
    )
    return v


async def _load(conn: asyncpg.Connection, task_id: UUID, lock: bool = False) -> asyncpg.Record:
    r = await conn.fetchrow(
        "select *, state::text as state from work.tasks where id = $1"
        + (" for update" if lock else ""),
        task_id,
    )
    if r is None:
        raise ApiError(404, "not_found", "No such task")
    return r


def _can_see(user: CurrentUser, t: asyncpg.Record) -> bool:
    return (
        user.is_founder
        or user.is_coordinator
        or t["owner_id"] == user.id
        or t["blocked_by_user_id"] == user.id
    )


async def _detail(conn: asyncpg.Connection, task_id: UUID, user: CurrentUser) -> TaskDetail:
    r = await conn.fetchrow(_SELECT + " where t.id = $2", _today(), task_id)
    events = await conn.fetch(
        """select e.id, e.kind, u.full_name as actor_name, e.from_state::text as from_state,
                  e.to_state::text as to_state, e.note, e.data, e.created_at
             from work.task_events e left join core.users u on u.id = e.actor_id
            where e.task_id = $1 order by e.created_at, e.id""",
        task_id,
    )
    out = TaskDetail(**_task(r).model_dump(), events=[TaskEvent(**dict(e)) for e in events])
    if user.is_founder:
        out.from_recommendation = r["source_draft_id"] is not None
        out.helped = r["helped"]
    return out


# Reading ---------------------------------------------------------------------


@router.get("", response_model=list[Task])
async def list_tasks(
    user: SignedIn,
    scope: Literal["mine", "all"] = "mine",
    state: Literal["open", "done", "closed", "any"] = "open",
    owner_id: UUID | None = None,
) -> list[Task]:
    if scope == "all" and not (user.is_founder or user.is_coordinator):
        raise ApiError(403, "forbidden", "Only Bimad and the coordinator see all tasks")
    where = ["true"]
    args: list[Any] = [_today()]
    if scope == "mine":
        args.append(user.id)
        where.append(f"t.owner_id = ${len(args)}")
    elif owner_id:
        args.append(owner_id)
        where.append(f"t.owner_id = ${len(args)}")
    states = {
        "open": ("suggested", "approved", *OPEN),
        "done": ("done",),
        "closed": CLOSED,
        "any": None,
    }[state]
    if states:
        args.append(list(states))
        where.append(f"t.state::text = any(${len(args)})")
    order = """ order by case t.state when 'pushed_back' then 0 when 'blocked' then 1
                when 'assigned' then 2 else 3 end,
                t.due_on nulls last, t.number"""
    async with db.connection() as conn:
        rows = await conn.fetch(_SELECT + " where " + " and ".join(where) + order, *args)
    return [_task(r) for r in rows]


class BoardColumn(BaseModel):
    owner_id: UUID | None
    owner_name: str
    open: int
    overdue: int
    blocked: int
    awaiting_ack: int
    done_awaiting_verify: int
    load: int
    capacity: int | None  # weekly load points from the person's profile
    tasks: list[Task]


EFFORT_POINTS = {"small": 1, "medium": 3, "large": 8}


@router.get("/board", response_model=list[BoardColumn])
async def board(_: CoordinatorOrFounder) -> list[BoardColumn]:
    async with db.connection() as conn:
        people = await conn.fetch(
            """select id, full_name, core.weekly_capacity(id) as capacity from core.users
                where role <> 'founder' and status = 'active' order by full_name"""
        )
        rows = await conn.fetch(
            _SELECT
            + """ where t.state not in ('verified', 'cancelled')
                  order by t.due_on nulls last, t.number""",
            _today(),
        )
    tasks = [_task(r) for r in rows]
    cols: list[BoardColumn] = []
    capacity = {p["id"]: p["capacity"] for p in people}
    soon = _today() + timedelta(days=6)  # work that starts later is not this week's load
    for owner_id, name in [(p["id"], p["full_name"]) for p in people] + [(None, "Unassigned")]:
        mine = [t for t in tasks if t.owner_id == owner_id]
        if owner_id is None and not mine:
            continue
        cols.append(
            BoardColumn(
                owner_id=owner_id,
                owner_name=name,
                open=sum(t.state in OPEN for t in mine),
                overdue=sum(t.overdue for t in mine),
                blocked=sum(t.state == "blocked" for t in mine),
                awaiting_ack=sum(t.state == "assigned" for t in mine),
                done_awaiting_verify=sum(t.state == "done" for t in mine),
                load=sum(
                    EFFORT_POINTS.get(t.effort_size or "", 2)
                    for t in mine
                    if t.state in OPEN and (t.starts_on is None or t.starts_on <= soon)
                ),
                capacity=capacity.get(owner_id) if owner_id else None,
                tasks=mine,
            )
        )
    return cols


class LedgerRow(BaseModel):
    user_id: UUID
    full_name: str
    assigned: int
    acknowledged_on_time: int
    acknowledged_late: int
    awaiting_ack_overdue: int
    pushed_back: int
    done: int
    done_on_time: int
    done_late: int
    open_overdue: int
    blocked_now: int
    slips: int


@router.get("/ledger", response_model=list[LedgerRow])
async def ledger(_: Founder, days: int = Query(default=30, ge=1, le=365)) -> list[LedgerRow]:
    """Accountability ledger: what each person was given in the period and how
    they handled it. Facts only, no ranking."""
    async with db.connection() as conn:
        rows = await conn.fetch(
            """
            with t as (
              select * from work.tasks
               where assigned_at >= now() - make_interval(days => $2) and owner_id is not null
            ),
            pb as (
              select e.actor_id, count(*) n from work.task_events e
               where e.kind = 'push_back' and e.created_at >= now() - make_interval(days => $2)
               group by e.actor_id
            )
            select u.id as user_id, u.full_name,
                   count(t.id)::int as assigned,
                   count(*) filter (where t.acknowledged_at <= t.ack_due_at)::int
                     as acknowledged_on_time,
                   count(*) filter (where t.acknowledged_at > t.ack_due_at)::int
                     as acknowledged_late,
                   count(*) filter (where t.state = 'assigned' and t.ack_due_at < now())::int
                     as awaiting_ack_overdue,
                   coalesce(max(pb.n), 0)::int as pushed_back,
                   count(*) filter (where t.done_at is not null)::int as done,
                   count(*) filter (where t.done_at is not null and (t.due_on is null
                     or (t.done_at at time zone 'Africa/Lagos')::date <= t.due_on))::int
                     as done_on_time,
                   count(*) filter (where t.done_at is not null and t.due_on is not null
                     and (t.done_at at time zone 'Africa/Lagos')::date > t.due_on)::int
                     as done_late,
                   count(*) filter (where t.due_on < $1
                     and t.state not in ('done', 'verified', 'cancelled'))::int as open_overdue,
                   count(*) filter (where t.state = 'blocked')::int as blocked_now,
                   coalesce(sum(t.slip_count), 0)::int as slips
              from core.users u
              left join t on t.owner_id = u.id
              left join pb on pb.actor_id = u.id
             where u.role <> 'founder' and u.status = 'active'
             group by u.id, u.full_name
             order by u.full_name
            """,
            _today(),
            days,
        )
    return [LedgerRow(**dict(r)) for r in rows]


@router.get("/{task_id}", response_model=TaskDetail)
async def get_task(task_id: UUID, user: SignedIn) -> TaskDetail:
    async with db.connection() as conn:
        t = await _load(conn, task_id)
        if not _can_see(user, t):
            raise ApiError(404, "not_found", "No such task")
        return await _detail(conn, task_id, user)


# Writing ---------------------------------------------------------------------


@router.post("", response_model=TaskDetail, status_code=201)
async def create_task(body: TaskCreate, user: Founder, request: Request) -> TaskDetail:
    async with db.transaction() as conn:
        state = "approved"
        assigned_at = ack_due = None
        if body.owner_id:
            await _check_owner(conn, body.owner_id)
            state = "assigned"
            assigned_at = await conn.fetchval("select now()")
            ack_due = await _ack_due(conn, body.owner_id)
        r = await conn.fetchrow(
            """insert into work.tasks (title, description, definition_of_done, owner_id, hat_id,
                   priority, effort_size, due_on, original_due_on, state, assigned_at,
                   ack_due_at, created_by, objective_id)
               values ($1, $2, $3, $4, $5, $6::work.task_priority, $7::work.effort_size, $8, $8,
                       $9::work.task_state, $10, $11, $12, $13)
               returning id, number""",
            body.title.strip(),
            body.description,
            body.definition_of_done,
            body.owner_id,
            body.hat_id,
            body.priority,
            body.effort_size,
            body.due_on,
            state,
            assigned_at,
            ack_due,
            user.id,
            body.objective_id,
        )
        await _event(conn, r["id"], user.id, "created", None, state)
        await _notify(
            conn, body.owner_id, "task.assigned", r["id"], f"New task #{r['number']}: {body.title}"
        )
        await write_audit(
            conn,
            user.actor(request),
            "task.created",
            "task",
            r["id"],
            after=body.model_dump(mode="json"),
        )
        return await _detail(conn, r["id"], user)


@router.patch("/{task_id}", response_model=TaskDetail)
async def edit_task(task_id: UUID, body: TaskPatch, user: Founder, request: Request) -> TaskDetail:
    changes = body.model_dump(exclude_unset=True)
    async with db.transaction() as conn:
        t = await _load(conn, task_id, lock=True)
        if t["state"] in CLOSED:
            raise ApiError(409, "closed", "This task is closed")
        sets: dict[str, Any] = {}
        for k in (
            "title",
            "description",
            "definition_of_done",
            "hat_id",
            "priority",
            "effort_size",
            "objective_id",
        ):
            if k in changes and changes[k] != t[k]:
                sets[k] = changes[k]
        if "due_on" in changes and changes["due_on"] != t["due_on"]:
            sets["due_on"] = changes["due_on"]
            if t["due_on"] and changes["due_on"] and changes["due_on"] > t["due_on"]:
                sets["slip_count"] = t["slip_count"] + 1
            if t["original_due_on"] is None:
                sets["original_due_on"] = changes["due_on"]
        new_owner = changes.get("owner_id")
        resend = t["state"] == "pushed_back"
        if new_owner and (new_owner != t["owner_id"] or resend or t["state"] == "approved"):
            await _check_owner(conn, new_owner)
            sets.update(
                owner_id=new_owner,
                state="assigned",
                assigned_at=await conn.fetchval("select now()"),
                ack_due_at=await _ack_due(conn, new_owner),
                acknowledged_at=None,
                pushback_reason=None,
            )
        elif resend and sets:
            sets.update(
                state="assigned",
                assigned_at=await conn.fetchval("select now()"),
                ack_due_at=await _ack_due(conn, t["owner_id"]),
                pushback_reason=None,
            )
        if not sets:
            return await _detail(conn, task_id, user)
        casts = {
            "priority": "::work.task_priority",
            "effort_size": "::work.effort_size",
            "state": "::work.task_state",
        }
        cols = ", ".join(f"{k} = ${i + 2}{casts.get(k, '')}" for i, k in enumerate(sets))
        await conn.execute(f"update work.tasks set {cols} where id = $1", task_id, *sets.values())
        before = {k: (str(t[k]) if t[k] is not None else None) for k in sets if k in t}
        after = {k: (str(v) if v is not None else None) for k, v in sets.items()}
        kind = (
            "reassigned"
            if "owner_id" in sets
            else (
                "due_changed"
                if set(sets) <= {"due_on", "slip_count", "original_due_on"}
                else "edited"
            )
        )
        await _event(
            conn,
            task_id,
            user.id,
            kind,
            t["state"],
            sets.get("state"),
            data={"before": before, "after": after},
        )
        if "state" in sets:
            await _notify(
                conn,
                sets.get("owner_id", t["owner_id"]),
                "task.assigned",
                task_id,
                f"Task #{t['number']} assigned to you: {sets.get('title', t['title'])}",
            )
        elif "due_on" in sets:
            await _notify(
                conn,
                t["owner_id"],
                "task.changed",
                task_id,
                f"Task #{t['number']} due date changed to {sets['due_on']}",
            )
        await write_audit(
            conn, user.actor(request), f"task.{kind}", "task", task_id, before=before, after=after
        )
        return await _detail(conn, task_id, user)


@router.post("/{task_id}/actions", response_model=TaskDetail)
async def act(task_id: UUID, body: ActionBody, user: SignedIn, request: Request) -> TaskDetail:
    who, from_states, to_state, needs = RULES[body.action]
    async with db.transaction() as conn:
        t = await _load(conn, task_id, lock=True)
        is_owner = t["owner_id"] == user.id
        allowed = {
            "owner": is_owner,
            "founder": user.is_founder,
            "owner_or_founder": is_owner or user.is_founder,
            "involved": is_owner or user.is_founder or t["blocked_by_user_id"] == user.id,
        }[who]
        if not allowed:
            if not _can_see(user, t):
                raise ApiError(404, "not_found", "No such task")
            raise ApiError(403, "forbidden", "You can't do that on this task")
        if from_states and t["state"] not in from_states:
            raise ApiError(
                409,
                "wrong_state",
                f"Can't {body.action.replace('_', ' ')} a task that is "
                f"{t['state'].replace('_', ' ')}",
            )
        value = getattr(body, needs) if needs else None
        if needs and not (value and value.strip()):
            label = {"note": "a reason or note", "proof": "proof of what was done"}[needs]
            raise ApiError(422, "missing", f"Please give {label}")
        rated = body.action in ("verify", "rate") and t["source_draft_id"] is not None
        if rated and body.helped is None:
            raise ApiError(422, "missing", "Did Imperium's recommendation help? Choose an answer")
        if body.action == "rate" and not rated:
            raise ApiError(409, "wrong_state", "This task did not come from a recommendation")
        if body.action == "progress" and body.progress_pct is None:
            raise ApiError(422, "missing", "Please give the progress in percent")
        if body.action == "progress" and body.progress_pct and t["state"] == "acknowledged":
            to_state = "in_progress"  # work has begun
        if body.action == "approve":
            to_state = "assigned" if t["owner_id"] else "approved"

        sets: dict[str, Any] = {}
        a = body.action
        if a == "acknowledge":
            sets["acknowledged_at"] = "now()"
        elif a == "push_back":
            sets["pushback_reason"] = body.note
        elif a == "start":
            sets["started_at"] = "now()"
        elif a == "block":
            if body.blocked_by_user_id == user.id:
                raise ApiError(422, "invalid", "Name someone else, or leave the person empty")
            sets.update(
                blocked_at="now()",
                blocked_reason=body.note,
                blocked_by_user_id=body.blocked_by_user_id,
            )
        elif a == "unblock":
            sets.update(blocked_at=None, blocked_reason=None, blocked_by_user_id=None)
            if t["started_at"] is None:
                sets["started_at"] = "now()"
        elif a == "done":
            sets.update(done_at="now()", proof=body.proof, progress_pct=100)
            if t["started_at"] is None:
                sets["started_at"] = "now()"
            if t["state"] == "blocked":
                sets.update(blocked_at=None, blocked_reason=None, blocked_by_user_id=None)
        elif a == "verify":
            sets.update(verified_at="now()", verified_by=user.id)
        elif a == "reopen":
            sets.update(done_at=None, proof=None, progress_pct=90)
        elif a == "progress":
            sets["progress_pct"] = body.progress_pct
            if to_state and t["started_at"] is None:
                sets["started_at"] = "now()"
        elif a == "cancel":
            sets["closed_reason"] = body.note
        elif a == "approve" and to_state == "assigned":
            sets.update(assigned_at="now()", ack_due_at=await _ack_due(conn, t["owner_id"]))
        if rated:
            sets["helped"] = body.helped
        if to_state:
            sets["state"] = to_state
        if sets:
            parts, vals = [], []
            for k, v in sets.items():
                if v == "now()":
                    parts.append(f"{k} = now()")
                else:
                    vals.append(v)
                    cast = "::work.task_state" if k == "state" else ""
                    parts.append(f"{k} = ${len(vals) + 1}{cast}")
            await conn.execute(
                f"update work.tasks set {', '.join(parts)} where id = $1", task_id, *vals
            )
        if a == "rate":  # kept out of the task history, which the owner reads
            await write_audit(
                conn,
                user.actor(request),
                "task.rate",
                "task",
                task_id,
                before={"helped": t["helped"]},
                after={"helped": body.helped},
            )
            return await _detail(conn, task_id, user)
        note = body.proof if a == "done" else body.note
        await _event(
            conn,
            task_id,
            user.id,
            a,
            t["state"] if to_state else None,
            to_state,
            note,
            {"blocked_by_user_id": str(body.blocked_by_user_id)}
            if a == "block" and body.blocked_by_user_id
            else {"progress_pct": body.progress_pct}
            if a == "progress"
            else None,
        )

        num, title = t["number"], t["title"]
        founder = await _founder_id(conn)
        if a in ("push_back", "block", "done", "support"):
            verb = {
                "push_back": "pushed back",
                "block": "is blocked on",
                "done": "finished",
                "support": "asks for help with",
            }[a]
            await _notify(
                conn, founder, f"task.{a}", task_id, f"{user.full_name} {verb} task #{num}: {title}"
            )
        if a == "block" and body.blocked_by_user_id:
            await _notify(
                conn,
                body.blocked_by_user_id,
                "task.blocked_on_you",
                task_id,
                f"{user.full_name} is waiting on you for task #{num}: {title}",
            )
        if a in ("verify", "reopen", "cancel", "approve") and t["owner_id"]:
            await _notify(
                conn,
                t["owner_id"],
                f"task.{a}",
                task_id,
                f"Task #{num} {a}d by Bimad: {title}"
                if a != "reopen"
                else f"Task #{num} reopened by Bimad: {title}",
            )
        if a == "comment":
            other = founder if is_owner else t["owner_id"]
            await _notify(
                conn, other, "task.comment", task_id, f"{user.full_name} commented on task #{num}"
            )
        await write_audit(
            conn,
            user.actor(request),
            f"task.{a}",
            "task",
            task_id,
            before={"state": t["state"]},
            after={"state": to_state or t["state"], "note": note}
            | ({"helped": body.helped} if rated else {}),
        )
        return await _detail(conn, task_id, user)
