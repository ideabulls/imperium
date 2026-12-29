"""Employee tasks of the plan. Bimad reviews proposals (every /plan-tasks endpoint is for
Bimad only); staff read their own approved work under /my-plan and can report something
urgent. An approval publishes all chosen items in one transaction, or none."""

from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser, Founder, SignedIn
from app.modules.plans import content as c
from app.modules.plans import tasks as e
from app.modules.tasks.router import (
    _SELECT,
    Task,
    _check_owner,
    _event,
    _founder_id,
    _notify,
    _task,
)

router = APIRouter(prefix="/plan-tasks", tags=["plans"])
my_router = APIRouter(prefix="/my-plan", tags=["plans"])

URGENT_AT_ONCE = 3  # open reports one person may have, so a slip cannot start many AI runs


# Reading ------------------------------------------------------------------------------


class ProposalRow(BaseModel):
    id: UUID
    kind: Literal["quarter", "realign"]
    period: str | None
    status: str
    request: str | None
    about_id: UUID | None
    about_name: str | None
    happens_on: date | None
    created_by_name: str
    created_at: AwareDatetime
    waiting_for_you: int
    approved: int


class Item(BaseModel):
    id: UUID
    action: Literal["new", "change"]
    task_id: UUID | None
    task_number: int | None
    task_title: str | None
    owner_id: UUID | None
    owner_name: str | None
    part_title: str | None  # the plan part it serves
    part_period: str | None
    content: dict[str, Any]
    before: dict[str, Any] | None
    names: dict[str, str]  # people named by id in content or before
    reason: str | None
    flags: list[str]
    checks: list[str]
    edited: bool
    decision: str
    note: str | None


class PersonLoad(BaseModel):
    user_id: UUID
    name: str
    tasks: int
    peak_points: float
    peak_week: date | None
    capacity_points: int
    note: str | None


class Proposal(ProposalRow):
    error: str | None
    summary: str | None
    updated_at: AwareDatetime
    writing: bool
    still_to_write: list[str]
    plan_version: int | None
    release_from: date | None  # when this quarter's tasks may reach staff
    blocked_because: str | None  # why nothing can be approved now
    move_to_version: int | None  # its plan was replaced: the version it can move to
    people: list[PersonLoad]
    checks: list[str]
    items: list[Item]


_ROW = """
select p.*, u.full_name as created_by_name, a.full_name as about_name,
       pl.version as plan_version, pl.status as plan_status,
       (select count(*) from work.task_proposal_items i
         where i.proposal_id = p.id and i.decision = 'pending')::int as waiting_for_you,
       (select count(*) from work.task_proposal_items i
         where i.proposal_id = p.id and i.decision = 'approved')::int as approved
  from work.task_proposals p join core.users u on u.id = p.created_by
  left join core.users a on a.id = p.about_id
  left join work.plans pl on pl.id = p.plan_id
"""


def _outdated(p: asyncpg.Record) -> bool:
    return p["kind"] == "quarter" and p["plan_status"] not in ("approved", "active")


async def _plan_for(conn: asyncpg.Connection, period: str) -> asyncpg.Record | None:
    """The approved plan of the year, if it includes this quarter."""
    return await conn.fetchrow(
        """select p.id, p.version, exists (select 1 from work.plan_items i
                     where i.plan_id = p.id and i.period = $2 and i.decision = 'approved') as has
             from work.plans p where p.year = $1 and p.status in ('approved', 'active')
            order by p.status = 'approved' desc limit 1""",
        int(period[:4]),
        period,
    )


def _blocked(p: asyncpg.Record, today: date) -> str | None:
    if p["kind"] != "quarter":
        return None
    if _outdated(p):
        return (
            f"These tasks were written from plan version {p['plan_version']}, which was replaced."
        )
    first, last = c.period_days(p["period"])
    if today > last:
        return "This quarter is over."
    opens = first - timedelta(days=e.RELEASE_DAYS)
    if today < opens:
        return f"Tasks for {p['period']} can be given to staff from {opens:%d %B %Y}."
    return None


async def _proposal(conn: asyncpg.Connection, proposal_id: UUID) -> Proposal:
    p = await conn.fetchrow(_ROW + " where p.id = $1", proposal_id)
    if p is None:
        raise ApiError(404, "not_found", "Not found")
    today = clock.now_wat().date()
    items = [
        dict(r)
        for r in await conn.fetch(
            """select i.*, t.number as task_number, t.title as task_title,
                      u.full_name as owner_name, pi.content ->> 'title' as part_title,
                      pi.period as part_period
                 from work.task_proposal_items i left join work.tasks t on t.id = i.task_id
                 left join core.users u on u.id = i.owner_id
                 left join work.plan_items pi on pi.id = i.plan_item_id
                where i.proposal_id = $1 and i.decision <> 'replaced'
                order by u.full_name nulls first, i.action desc,
                         i.content ->> 'due_on' nulls last, i.created_at, i.id""",
            proposal_id,
        )
    ]
    people = {
        r["id"]: r
        for r in await conn.fetch(
            """select id, full_name, status::text as status, role::text as role,
                      core.weekly_capacity(id) as capacity from core.users"""
        )
    }
    pending = [i for i in items if i["decision"] == "pending"]
    open_ = await e._open_tasks(conn)
    off = {
        (r["id"], r["due_on"])
        for r in await conn.fetch(
            """select i.id, (i.content ->> 'due_on')::date as due_on
                 from work.task_proposal_items i
                where i.proposal_id = $1 and i.decision = 'pending'
                  and i.content ->> 'due_on' is not null
                  and coalesce((i.content ->> 'owner_id')::uuid, i.owner_id) is not null
                  and not core.works_on(coalesce((i.content ->> 'owner_id')::uuid, i.owner_id),
                                        (i.content ->> 'due_on')::date)""",
            proposal_id,
        )
    }
    days_off = {x for x, _ in off}
    for n, i in enumerate(items):
        i["checks"] = []
        ids = [x["owner_id"] for x in (i["content"], i["before"] or {}) if x.get("owner_id")]
        i["names"] = {x: people[UUID(x)]["full_name"] for x in ids}
        if i["decision"] != "pending":
            continue
        due = e.day_of(i["content"].get("due_on"))
        if i["action"] == "new":
            if i["owner_id"] is None:
                i["checks"].append("Choose who does it.")
            if due is None:
                i["checks"].append("Set a due date.")
            if p["kind"] == "quarter" and i["plan_item_id"] is None:
                i["checks"].append("No part of the approved plan matches this task.")
            same = [f"#{t['number']}" for t in open_ if e.alike(t["title"], i["content"]["title"])]
            same += [
                f"“{x['content']['title']}” ({x['owner_name'] or 'nobody yet'})"
                for x in items[:n]
                if x["action"] == "new"
                and x["decision"] == "pending"
                and e.alike(x["content"]["title"], i["content"]["title"])
            ]
            if same:
                i["checks"].append(f"Looks like {same[0]}.")
        if due and due < today:
            i["checks"].append("The due date has passed.")
        if i["id"] in days_off:
            i["checks"].append("The due date is a day off.")

    loads = await e.weekly(conn, pending, today)
    notes = {n["user_id"]: n["text"] for n in p["notes"]}
    involved = (
        {i["owner_id"] for i in items if i["owner_id"]}
        | {UUID(i["content"]["owner_id"]) for i in items if i["content"].get("owner_id")}
        | {UUID(u) for u in notes}
    )
    rows = []
    for uid in sorted(involved, key=lambda u: people[u]["full_name"]):
        mine = {w: v for (who, w), v in loads.items() if who == uid}
        peak = max(mine, key=lambda w: mine[w], default=None)
        rows.append(
            PersonLoad(
                user_id=uid,
                name=people[uid]["full_name"],
                tasks=sum(i["owner_id"] == uid for i in items if i["action"] == "new"),
                peak_points=mine[peak] if peak else 0,
                peak_week=peak,
                capacity_points=people[uid]["capacity"],
                note=notes.get(str(uid)),
            )
        )
    checks = [
        f"{r.name} would have {r.peak_points:g} points of work in the week of "
        f"{r.peak_week:%d %b}, and can take {r.capacity_points}."
        for r in rows
        if r.peak_week and r.peak_points > r.capacity_points
    ]
    if p["kind"] == "quarter" and p["status"] in ("pending", "closed"):
        staffed = {i["owner_id"] for i in items if i["action"] == "new"}
        idle = [
            u["full_name"]
            for k, u in people.items()
            if u["status"] == "active" and u["role"] != "founder" and k not in staffed
        ]
        if idle:
            checks.append(f"No tasks for {', '.join(sorted(idle))}.")
        checks += [
            f"No task serves “{r['title']}”."
            for r in await conn.fetch(
                """select content ->> 'title' as title from work.plan_items x
                    where x.plan_id = $1 and x.period = $2 and x.kind = 'line'
                      and x.decision = 'approved'
                      and not exists (select 1 from work.task_proposal_items i
                                       where i.proposal_id = $3 and i.plan_item_id = x.id
                                         and i.decision in ('pending', 'approved'))
                    order by country, division""",
                p["plan_id"],
                p["period"],
                proposal_id,
            )
        ]
    newer = await _plan_for(conn, p["period"]) if _outdated(p) else None
    return Proposal.model_validate(
        dict(p)
        | {
            "writing": await e.busy(conn, proposal_id),
            "still_to_write": [people[u]["full_name"] for u in p["waiting"]],
            "release_from": c.period_days(p["period"])[0] - timedelta(days=e.RELEASE_DAYS)
            if p["period"]
            else None,
            "blocked_because": _blocked(p, today),
            "move_to_version": newer["version"] if newer and newer["has"] else None,
            "people": rows,
            "checks": checks,
            "items": items,
        }
    )


@router.get("", response_model=list[ProposalRow])
async def list_proposals(
    _: Founder,
    kind: Literal["quarter", "realign"] | None = None,
    period: str | None = None,
    open_only: bool = False,
) -> list[ProposalRow]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            _ROW
            + """ where ($1::text is null or p.kind = $1) and ($2::text is null or p.period = $2)
                    and p.status <> 'replaced'
                    and (not $3 or p.status in ('writing', 'failed', 'pending'))
                  order by p.created_at desc limit 50""",
            kind,
            period,
            open_only,
        )
    return [ProposalRow.model_validate(dict(r)) for r in rows]


@router.get("/{proposal_id}", response_model=Proposal)
async def get_proposal(proposal_id: UUID, _: Founder) -> Proposal:
    async with db.connection() as conn:
        return await _proposal(conn, proposal_id)


# Asking Imperium ----------------------------------------------------------------------


class Started(BaseModel):
    id: UUID


def _run(tasks: BackgroundTasks) -> None:
    from app.jobs.runner import run_jobs

    tasks.add_task(run_jobs, 540)


class QuarterBody(BaseModel):
    period: str = Field(pattern=r"^[0-9]{4}-Q[1-4]$")
    instructions: str | None = Field(default=None, max_length=4000)
    person_ids: list[UUID] | None = Field(default=None, max_length=30)  # empty: everyone


@router.post("/quarter", response_model=Started, status_code=202)
async def write_quarter(
    body: QuarterBody, user: Founder, request: Request, tasks: BackgroundTasks
) -> Started:
    """Write the tasks of a quarter for each person. An undecided earlier draft of the same
    quarter gives way; tasks that were approved stay."""
    if c.period_days(body.period)[1] < clock.now_wat().date():
        raise ApiError(422, "over", "This quarter is over")
    async with db.transaction() as conn:
        plan = await _plan_for(conn, body.period)
        if plan is None:
            raise ApiError(
                409, "no_plan", f"Approve a plan for {body.period[:4]} first, on the Plan tab"
            )
        if not plan["has"]:
            raise ApiError(409, "not_approved", f"{body.period} was left out of the approved plan")
        staff = [
            r["id"]
            for r in await conn.fetch(
                """select id from core.users where status = 'active' and role <> 'founder'
                    order by full_name"""
            )
        ]
        who = [u for u in staff if body.person_ids is None or u in body.person_ids]
        if not who:
            raise ApiError(422, "nobody", "Choose at least one active staff account")
        old = await conn.fetchval(
            """select id from work.task_proposals where kind = 'quarter' and period = $1
                  and status in ('writing', 'failed', 'pending') for update""",
            body.period,
        )
        if old:
            if await e.busy(conn, old):
                raise ApiError(409, "running", "Imperium is still writing these tasks")
            await conn.execute(
                """update work.task_proposal_items set decision = 'replaced'
                    where proposal_id = $1 and decision = 'pending'""",
                old,
            )
            await conn.execute(
                """update work.task_proposals set status = case when exists (
                          select 1 from work.task_proposal_items
                           where proposal_id = $1 and decision = 'approved')
                          then 'closed' else 'replaced' end where id = $1""",
                old,
            )
        try:
            async with conn.transaction():
                pid: UUID = await conn.fetchval(
                    """insert into work.task_proposals (kind, plan_id, period, request, waiting,
                           created_by) values ('quarter', $1, $2, $3, $4, $5) returning id""",
                    plan["id"],
                    body.period,
                    (body.instructions or "").strip() or None,
                    who,
                    user.id,
                )
        except asyncpg.UniqueViolationError as x:
            raise ApiError(409, "running", "Imperium is still writing these tasks") from x
        await e.queue(conn, "tasks.person", pid)
        await write_audit(
            conn,
            user.actor(request),
            "plan_tasks.requested",
            "task_proposal",
            pid,
            after={"period": body.period, "people": len(who)},
        )
    _run(tasks)
    return Started(id=pid)


async def _start_realign(
    conn: asyncpg.Connection,
    user: CurrentUser,
    request: Request,
    what: str,
    about: UUID | None,
    on: date | None,
) -> UUID:
    if on and on < clock.now_wat().date():
        raise ApiError(422, "past", "Choose today or a later date")
    pid: UUID = await conn.fetchval(
        """insert into work.task_proposals (kind, plan_id, request, about_id, happens_on,
               created_by)
           values ('realign', (select id from work.plans where status = 'active'
                                order by year desc limit 1), $1, $2, $3, $4) returning id""",
        what,
        about,
        on,
        user.id,
    )
    await e.queue(conn, "tasks.realign", pid)
    await write_audit(
        conn, user.actor(request), "plan_tasks.realign_requested", "task_proposal", pid
    )
    return pid


class RealignBody(BaseModel):
    what: str = Field(min_length=5, max_length=2000)
    about_id: UUID | None = None
    happens_on: date | None = None


@router.post("/realign", response_model=Started, status_code=202)
async def realign(
    body: RealignBody, user: Founder, request: Request, tasks: BackgroundTasks
) -> Started:
    async with db.transaction() as conn:
        if body.about_id:
            await _check_owner(conn, body.about_id)
        pid = await _start_realign(
            conn, user, request, body.what.strip(), body.about_id, body.happens_on
        )
    _run(tasks)
    return Started(id=pid)


async def _locked(conn: asyncpg.Connection, proposal_id: UUID) -> asyncpg.Record:
    if (
        await conn.fetchval(
            "select id from work.task_proposals where id = $1 for update", proposal_id
        )
        is None
    ):
        raise ApiError(404, "not_found", "Not found")
    return await conn.fetchrow(_ROW + " where p.id = $1", proposal_id)


async def _open(conn: asyncpg.Connection, proposal_id: UUID) -> asyncpg.Record:
    p = await _locked(conn, proposal_id)
    if await e.busy(conn, proposal_id):
        raise ApiError(409, "running", "Imperium is still writing. Wait until it is finished.")
    if p["status"] != "pending":
        raise ApiError(409, "not_open", "This proposal is not waiting for a decision")
    return p


async def _move(conn: asyncpg.Connection, p: asyncpg.Record, user: CurrentUser, r: Request) -> None:
    """A newer plan version was approved: the undecided tasks move to the same quarter,
    country and division in it. Tasks that were approved before keep their link."""
    plan = await _plan_for(conn, p["period"])
    if plan is None or not plan["has"]:
        raise ApiError(409, "no_plan", f"No approved plan includes {p['period']}")
    await conn.execute(
        "update work.task_proposals set plan_id = $2 where id = $1", p["id"], plan["id"]
    )
    figures, private = await e.confidential(conn, p["plan_id"])
    figures |= (await e.confidential(conn, plan["id"]))[0]
    for i in await conn.fetch(
        """select i.id, i.content, (
                  select n.id from work.plan_items o join work.plan_items n
                      on n.plan_id = $2 and n.decision = 'approved' and n.period = o.period
                     and n.kind = o.kind and n.country is not distinct from o.country
                     and n.division is not distinct from o.division
                   where o.id = i.plan_item_id) as part
             from work.task_proposal_items i
            where i.proposal_id = $1 and i.decision = 'pending'""",
        p["id"],
        plan["id"],
    ):
        await conn.execute(
            "update work.task_proposal_items set plan_item_id = $2, flags = $3 where id = $1",
            i["id"],
            i["part"],
            e.flags([i["content"][k] for k in e.READ_BY_STAFF], figures, private),
        )
    await write_audit(
        conn,
        user.actor(r),
        "plan_tasks.moved",
        "task_proposal",
        p["id"],
        before={"version": p["plan_version"]},
        after={"version": plan["version"]},
    )


@router.post("/{proposal_id}/move", response_model=Proposal)
async def move_to_current_plan(proposal_id: UUID, user: Founder, request: Request) -> Proposal:
    async with db.transaction() as conn:
        p = await _open(conn, proposal_id)
        if _outdated(p):
            await _move(conn, p, user, request)
        return await _proposal(conn, proposal_id)


@router.post("/{proposal_id}/continue", response_model=Started, status_code=202)
async def go_on(
    proposal_id: UUID, user: Founder, request: Request, tasks: BackgroundTasks
) -> Started:
    async with db.transaction() as conn:
        p = await _locked(conn, proposal_id)
        if p["status"] not in ("failed", "writing") or await e.busy(conn, proposal_id):
            raise ApiError(409, "not_stopped", "There is nothing to continue")
        if _outdated(p):  # carry on with the version in force, not the one it replaced
            await _move(conn, p, user, request)
        await conn.execute(
            "update work.task_proposals set status = 'writing', error = null where id = $1",
            proposal_id,
        )
        await e.queue(
            conn, "tasks.person" if p["kind"] == "quarter" else "tasks.realign", proposal_id
        )
        await write_audit(
            conn, user.actor(request), "plan_tasks.continued", "task_proposal", proposal_id
        )
    _run(tasks)
    return Started(id=proposal_id)


class AgainBody(BaseModel):
    person_id: UUID
    item_id: UUID | None = None  # empty: all undecided tasks of this person
    instructions: str = Field(min_length=3, max_length=2000)


@router.post("/{proposal_id}/regenerate", response_model=Started, status_code=202)
async def regenerate(
    proposal_id: UUID, body: AgainBody, user: Founder, request: Request, tasks: BackgroundTasks
) -> Started:
    async with db.transaction() as conn:
        p = await _open(conn, proposal_id)
        if p["kind"] != "quarter":
            raise ApiError(409, "not_quarter", "Report the change again with more detail instead")
        await _check_owner(conn, body.person_id)
        if body.item_id:
            i = await _item(conn, proposal_id, body.item_id)
            if i["decision"] != "pending" or i["owner_id"] != body.person_id:
                raise ApiError(409, "decided", "This task cannot be rewritten")
        await e.queue(
            conn,
            "tasks.again",
            proposal_id,
            person_id=str(body.person_id),
            item_id=str(body.item_id) if body.item_id else None,
            instructions=body.instructions.strip(),
        )
        await write_audit(
            conn, user.actor(request), "plan_tasks.rewrite_requested", "task_proposal", proposal_id
        )
    _run(tasks)
    return Started(id=proposal_id)


# Editing ------------------------------------------------------------------------------


async def _item(conn: asyncpg.Connection, proposal_id: UUID, item_id: UUID) -> asyncpg.Record:
    i = await conn.fetchrow(
        "select * from work.task_proposal_items where id = $1 and proposal_id = $2",
        item_id,
        proposal_id,
    )
    if i is None:
        raise ApiError(404, "not_found", "This task is not in the proposal")
    return i


class ItemBody(BaseModel):
    """Only the fields sent are changed. country and division follow the plan part."""

    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    definition_of_done: str | None = Field(default=None, max_length=1000)
    supports: str | None = Field(default=None, max_length=300)
    priority: e.Priority | None = None
    effort_size: e.Effort | None = None
    starts_on: date | None = None
    due_on: date | None = None
    kpi: str | None = Field(default=None, max_length=200)
    kpi_target: str | None = Field(default=None, max_length=200)
    needs: str | None = Field(default=None, max_length=1000)
    owner_id: UUID | None = None
    reason: str | None = Field(default=None, max_length=1000)


@router.patch("/{proposal_id}/items/{item_id}", response_model=Proposal)
async def edit_item(
    proposal_id: UUID, item_id: UUID, body: ItemBody, user: Founder, request: Request
) -> Proposal:
    sent = body.model_dump(mode="json", exclude_unset=True)
    async with db.transaction() as conn:
        p = await _open(conn, proposal_id)
        i = await _item(conn, proposal_id, item_id)
        if i["decision"] != "pending":
            raise ApiError(409, "decided", "This task is already decided")
        content, before = dict(i["content"]), i["before"]
        owner, reason = i["owner_id"], i["reason"]
        if "reason" in sent:
            reason = (sent.pop("reason") or "").strip() or None
        if sent.get("owner_id"):
            await _check_owner(conn, UUID(sent["owner_id"]))
        if i["action"] == "new":
            if "owner_id" in sent:
                to = sent.pop("owner_id")
                owner = UUID(to) if to else None
            # Dates may be emptied; every other field sent as null keeps its value.
            content |= {
                k: v for k, v in sent.items() if v is not None or k in ("starts_on", "due_on")
            }
            try:
                content = e.Work.model_validate(content).model_dump(mode="json")
            except ValidationError as x:
                raise ApiError(422, "invalid", "A field cannot be used as written") from x
            texts = [content[k] for k in e.READ_BY_STAFF]
        else:
            if set(sent) - set(e.CHANGEABLE):
                raise ApiError(
                    422, "invalid", "Only dates, priority and owner change here. Open the task."
                )
            t = await _task_now(conn, i["task_id"])
            # A value equal to the task's own is no change at all.
            content = {
                k: v
                for k, v in (content | sent).items()
                if v is not None and v != e.as_it_is(t, [k])[k]
            }
            if not content:
                raise ApiError(422, "no_change", "Nothing would change. Reject it instead.")
            before = e.as_it_is(t, content)
            texts = [reason or ""]
        figures, private = await e.confidential(conn, p["plan_id"])
        await conn.execute(
            """update work.task_proposal_items set content = $2, owner_id = $3, reason = $4,
                      before = $5, flags = $6, edited = true where id = $1""",
            item_id,
            content,
            owner,
            reason,
            before,
            e.flags(texts, figures, private),
        )
        await conn.execute(
            "update work.task_proposals set updated_at = now() where id = $1", proposal_id
        )
        await write_audit(
            conn,
            user.actor(request),
            "plan_tasks.item_edited",
            "task_proposal_item",
            item_id,
            after={"proposal": str(proposal_id), "fields": sorted(body.model_fields_set)},
        )
        return await _proposal(conn, proposal_id)


async def _task_now(conn: asyncpg.Connection, task_id: UUID) -> asyncpg.Record:
    return await conn.fetchrow(
        """select *, state::text as state, priority::text as priority from work.tasks
            where id = $1 for update""",
        task_id,
    )


# Deciding -----------------------------------------------------------------------------


class DecideBody(BaseModel):
    decision: Literal["approve", "reject"]
    # The proposal as Bimad saw it; a change since then stops the decision.
    seen: AwareDatetime
    item_ids: list[UUID] = Field(min_length=1, max_length=400)
    comments: str | None = Field(default=None, max_length=1000)


async def _ack_due(conn: asyncpg.Connection, owner_id: UUID, starts_on: date | None) -> datetime:
    """Two working hours, counted from the task's start when that is still ahead."""
    v: datetime = await conn.fetchval(
        """select core.add_working_hours(
                  greatest(now(), $2::date::timestamp at time zone 'Africa/Lagos'),
                  coalesce((select (value #>> '{}')::numeric from core.settings
                             where key = 'task_ack_working_hours'), 2), $1)""",
        owner_id,
        starts_on,
    )
    return v


async def _publish_new(
    conn: asyncpg.Connection, p: asyncpg.Record, i: asyncpg.Record, by: UUID, today: date
) -> UUID:
    w = e.Work.model_validate(i["content"])
    if i["owner_id"] is None:
        raise ApiError(422, "no_owner", f"Choose who does “{w.title}”")
    await _check_owner(conn, i["owner_id"])
    if w.due_on is None:
        raise ApiError(422, "no_date", f"Set a due date for “{w.title}”")
    if w.due_on < today or (w.starts_on and w.starts_on > w.due_on):
        raise ApiError(422, "bad_date", f"The dates of “{w.title}” cannot be used")
    r = await conn.fetchrow(
        """insert into work.tasks (title, description, definition_of_done, owner_id, priority,
               effort_size, starts_on, due_on, original_due_on, state, assigned_at, ack_due_at,
               created_by, source, country, division, supports, kpi, kpi_target, needs,
               plan_item_id, proposal_item_id)
           values ($1, $2, $3, $4, $5::work.task_priority, $6::work.effort_size, $7, $8, $8,
                   'assigned', now(), $9, $10, 'ai', $11, $12, $13, $14, $15, $16, $17, $18)
           returning id, number""",
        w.title,
        w.description or None,
        w.definition_of_done or None,
        i["owner_id"],
        w.priority,
        w.effort_size,
        w.starts_on,
        w.due_on,
        await _ack_due(conn, i["owner_id"], w.starts_on),
        by,
        w.country,
        w.division,
        w.supports or None,
        w.kpi or None,
        w.kpi_target or None,
        w.needs or None,
        i["plan_item_id"],
        i["id"],
    )
    tid: UUID = r["id"]
    note = f"From the plan for {p['period']}" if p["period"] else "Because something urgent came up"
    await _event(conn, tid, by, "created", None, "assigned", note)
    await _notify(conn, i["owner_id"], "task.assigned", tid, f"New task #{r['number']}: {w.title}")
    return tid


async def _publish_change(
    conn: asyncpg.Connection, i: asyncpg.Record, by: UUID, today: date
) -> None:
    t = await _task_now(conn, i["task_id"])
    name = f"Task #{t['number']} “{t['title']}”"
    if t["state"] not in e.OPEN:
        raise ApiError(409, "finished", f"{name} is no longer open. Leave it out.")
    if e.as_it_is(t, i["before"]) != i["before"]:
        raise ApiError(409, "changed", f"{name} was changed meanwhile. Leave it out or edit it.")
    to = i["content"]
    due = e.day_of(to.get("due_on")) or t["due_on"]
    start = e.day_of(to.get("starts_on")) or t["starts_on"]
    if ("due_on" in to and due < today) or (start and due and start > due):
        raise ApiError(422, "bad_date", f"The dates of {name} cannot be used")
    owner = UUID(to["owner_id"]) if to.get("owner_id") else t["owner_id"]
    # A new owner, or one who pushed the task back, has to acknowledge it (again).
    resend = owner != t["owner_id"] or t["state"] == "pushed_back"
    if resend:
        await _check_owner(conn, owner)
    # Not counted as a slip: the date moves because Bimad put something else first.
    await conn.execute(
        """update work.tasks set due_on = $2, starts_on = $3, priority = $4::work.task_priority,
                  owner_id = $5, original_due_on = coalesce(original_due_on, $2) where id = $1""",
        t["id"],
        due,
        start,
        to.get("priority") or t["priority"],
        owner,
    )
    if resend:
        await conn.execute(
            """update work.tasks set state = 'assigned', assigned_at = now(), ack_due_at = $2,
                      acknowledged_at = null, pushback_reason = null, blocked_at = null,
                      blocked_reason = null, blocked_by_user_id = null where id = $1""",
            t["id"],
            await _ack_due(conn, owner, start),
        )
    elif t["state"] == "assigned" and "starts_on" in to:
        await conn.execute(
            "update work.tasks set ack_due_at = $2 where id = $1",
            t["id"],
            await _ack_due(conn, owner, start),
        )
    await _event(
        conn,
        t["id"],
        by,
        "realigned",
        t["state"],
        "assigned" if resend else None,
        i["reason"],
        {"before": i["before"], "after": to},
    )
    if owner != t["owner_id"]:
        await _notify(
            conn, owner, "task.assigned", t["id"], f"{name} is now yours. {i['reason'] or ''}"[:300]
        )
        await _notify(
            conn,
            t["owner_id"],
            "task.changed",
            t["id"],
            f"{name} moved to a colleague. {i['reason'] or ''}"[:300],
        )
    else:
        said = [
            f"due {due:%d %b}" if "due_on" in to and due else "",
            f"starts {start:%d %b}" if "starts_on" in to and start else "",
            f"priority {to['priority']}" if "priority" in to else "",
        ]
        await _notify(
            conn,
            owner,
            "task.changed",
            t["id"],
            f"{name}: now {', '.join(x for x in said if x)}. {i['reason'] or ''}"[:300],
        )


@router.post("/{proposal_id}/decide", response_model=Proposal)
async def decide(proposal_id: UUID, body: DecideBody, user: Founder, request: Request) -> Proposal:
    """Publish or refuse the chosen items, all in one transaction. The rest keep waiting."""
    today = clock.now_wat().date()
    wanted = set(body.item_ids)
    async with db.transaction() as conn:
        await _locked(conn, proposal_id)
        items = await conn.fetch(
            """select * from work.task_proposal_items where proposal_id = $1
                  and id = any($2::uuid[]) order by action desc, created_at, id""",
            proposal_id,
            list(wanted),
        )
        if len(items) != len(wanted):
            raise ApiError(422, "unknown_item", "A chosen task is not in this proposal")
        done = "approved" if body.decision == "approve" else "rejected"
        if all(i["decision"] == done for i in items):
            return await _proposal(conn, proposal_id)  # the same decision sent twice
        p = await _open(conn, proposal_id)
        if p["updated_at"] != body.seen or any(i["decision"] != "pending" for i in items):
            raise ApiError(409, "changed", "This changed since you opened it. Look at it again.")
        if done == "approved" and (why := _blocked(p, today)):
            raise ApiError(409, "not_yet", why)
        note = (body.comments or "").strip() or None
        for i in items:
            task_id = i["task_id"]
            if done == "approved":
                if i["action"] == "new":
                    task_id = await _publish_new(conn, p, i, user.id, today)
                else:
                    await _publish_change(conn, i, user.id, today)
            await conn.execute(
                """update work.task_proposal_items set decision = $2, task_id = $3, note = $4,
                          decided_by = $5, decided_at = now() where id = $1""",
                i["id"],
                done,
                task_id,
                note,
                user.id,
            )
        await conn.execute(
            """update work.task_proposals p set updated_at = now(),
                      status = case when x.left then p.status else 'closed' end,
                      decided_at = case when x.left then null else now() end
                 from (select exists (select 1 from work.task_proposal_items
                        where proposal_id = $1 and decision = 'pending') as left) x
                where p.id = $1""",
            proposal_id,
        )
        if p["kind"] == "realign" and p["created_by"] != user.id:
            await _notify_reporter(conn, p, done)
        await write_audit(
            conn,
            user.actor(request),
            f"plan_tasks.{done}",
            "task_proposal",
            proposal_id,
            after={"items": sorted(str(i) for i in wanted), "period": p["period"], "note": note},
        )
        return await _proposal(conn, proposal_id)


@router.post("/{proposal_id}/close", response_model=Proposal)
async def close(proposal_id: UUID, user: Founder, request: Request) -> Proposal:
    """Set a proposal aside that needs no decision, such as one without any change."""
    async with db.transaction() as conn:
        p = await _locked(conn, proposal_id)
        if p["status"] == "closed":
            return await _proposal(conn, proposal_id)
        if await e.busy(conn, proposal_id):
            raise ApiError(409, "running", "Imperium is still writing")
        await conn.execute(
            """update work.task_proposal_items set decision = 'rejected', decided_by = $2,
                      decided_at = now() where proposal_id = $1 and decision = 'pending'""",
            proposal_id,
            user.id,
        )
        await conn.execute(
            """update work.task_proposals set status = 'closed', decided_at = now()
                where id = $1""",
            proposal_id,
        )
        if p["kind"] == "realign" and p["created_by"] != user.id and not p["approved"]:
            await _notify_reporter(conn, p, "rejected")
        await write_audit(
            conn, user.actor(request), "plan_tasks.closed", "task_proposal", proposal_id
        )
        return await _proposal(conn, proposal_id)


async def _notify_reporter(conn: asyncpg.Connection, p: asyncpg.Record, done: str) -> None:
    text = (
        "Bimad decided on what you reported as urgent. Your plan is up to date."
        if done == "approved"
        else "Bimad saw what you reported as urgent and leaves the tasks as they are."
    )
    await conn.execute(
        """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
           select $1, 'my_plan.decided', 'my_plan', $2, $3
            where not exists (select 1 from core.notifications
                               where recipient_id = $1 and record_id = $2 and title = $3)""",
        p["created_by"],
        p["id"],
        text,
    )


# My Plan ------------------------------------------------------------------------------


class Moved(BaseModel):
    on: AwareDatetime
    reason: str | None
    before: dict[str, Any]
    after: dict[str, Any]


class MyTask(Task):
    moved: Moved | None  # the latest realignment, for two weeks
    files: int


class Report(BaseModel):
    id: UUID
    what: str
    happens_on: date | None
    created_at: AwareDatetime
    state: Literal["with_bimad", "decided"]


class MyPlan(BaseModel):
    name: str
    today: date
    tasks: list[MyTask]
    reports: list[Report]


async def _mine(conn: asyncpg.Connection, user_id: UUID, name: str) -> MyPlan:
    """Only what was approved: no proposal, plan text or company figure is read here."""
    today = clock.now_wat().date()
    rows = await conn.fetch(
        _SELECT
        + """ where t.owner_id = $2 and t.state not in ('suggested', 'approved', 'cancelled')
                and (t.state <> 'verified' or t.verified_at > now() - interval '92 days')
              order by t.due_on nulls last, t.number""",
        today,
        user_id,
    )
    moves = {
        r["task_id"]: r
        for r in await conn.fetch(
            """select distinct on (task_id) task_id, created_at, note, data from work.task_events
                where kind = 'realigned' and task_id = any($1::uuid[])
                  and created_at > now() - interval '14 days'
                order by task_id, created_at desc""",
            [r["id"] for r in rows],
        )
    }
    files = {
        r["task_id"]: r["n"]
        for r in await conn.fetch(
            """select task_id, count(*)::int as n from work.daily_log_files
                where task_id = any($1::uuid[]) and status <> 'pending' group by task_id""",
            [r["id"] for r in rows],
        )
    }
    out = []
    for r in rows:
        m = moves.get(r["id"])
        dates = ("due_on", "starts_on", "priority")
        out.append(
            MyTask(
                **_task(r).model_dump(),
                files=files.get(r["id"], 0),
                moved=Moved(
                    on=m["created_at"],
                    reason=m["note"],
                    before={k: v for k, v in m["data"]["before"].items() if k in dates},
                    after={k: v for k, v in m["data"]["after"].items() if k in dates},
                )
                if m
                else None,
            )
        )
    reports = [
        Report(
            id=r["id"],
            what=r["request"],
            happens_on=r["happens_on"],
            created_at=r["created_at"],
            state="decided" if r["status"] == "closed" else "with_bimad",
        )
        for r in await conn.fetch(
            """select * from work.task_proposals where kind = 'realign' and created_by = $1
                  and created_at > now() - interval '30 days'
                order by created_at desc limit 10""",
            user_id,
        )
    ]
    return MyPlan(name=name, today=today, tasks=out, reports=reports)


@my_router.get("", response_model=MyPlan)
async def my_plan(user: SignedIn, user_id: UUID | None = None) -> MyPlan:
    if user_id and user_id != user.id and not user.is_founder:
        raise ApiError(403, "forbidden", "You can only open your own plan")
    async with db.connection() as conn:
        name = await conn.fetchval(
            "select full_name from core.users where id = $1", user_id or user.id
        )
        if name is None:
            raise ApiError(404, "not_found", "No such person")
        return await _mine(conn, user_id or user.id, name)


class UrgentBody(BaseModel):
    what: str = Field(min_length=5, max_length=1000)
    happens_on: date | None = None


@my_router.post("/urgent", response_model=MyPlan, status_code=202)
async def urgent(
    body: UrgentBody, user: SignedIn, request: Request, tasks: BackgroundTasks
) -> MyPlan:
    """Staff report something urgent. Imperium prepares a realignment for Bimad; nothing
    changes until Bimad decides."""
    if user.is_founder:
        raise ApiError(409, "founder", "Use Strategic Planning, Urgent changes")
    async with db.transaction() as conn:
        await conn.execute("select 1 from core.users where id = $1 for update", user.id)
        n = await conn.fetchval(
            """select count(*) from work.task_proposals where kind = 'realign'
                  and created_by = $1 and status in ('writing', 'failed', 'pending')""",
            user.id,
        )
        if n >= URGENT_AT_ONCE:
            raise ApiError(
                409, "too_many", "Bimad still has your earlier reports. Call Bimad if it can't wait"
            )
        pid = await _start_realign(conn, user, request, body.what.strip(), user.id, body.happens_on)
        await _notify_founder(conn, pid, f"{user.full_name} reports something urgent: {body.what}")
        out = await _mine(conn, user.id, user.full_name)
    _run(tasks)
    return out


async def _notify_founder(conn: asyncpg.Connection, proposal_id: UUID, text: str) -> None:
    if await _founder_id(conn):
        await e.tell(conn, proposal_id, text)
