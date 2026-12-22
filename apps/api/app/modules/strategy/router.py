"""Strategy screen API: initiatives created from approved strategies.

Bimad sees every initiative with all fields. A lead or contributor sees the
initiatives they are part of, without the founder-only fields (risks,
assumptions, challenges, evidence), because evidence can quote Daily Logs."""

from typing import Any
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser, Founder, SignedIn
from app.modules.strategy.schemas import (
    Category,
    Initiative,
    InitiativeDetail,
    InitiativeMetric,
    InitiativeReview,
    InitiativeTask,
    StatusBody,
)

router = APIRouter(prefix="/strategy", tags=["strategy"])

_SELECT = """
select i.*, o.title as objective_title, l.full_name as lead_name,
       coalesce((select array_agg(u.full_name order by u.full_name) from core.users u
                  where u.id = any(i.contributor_ids)), '{}') as contributor_names,
       (select count(*) from work.tasks t where t.initiative_id = i.id
          and t.state not in ('done', 'verified', 'cancelled'))::int as open_tasks,
       (select count(*) from work.tasks t where t.initiative_id = i.id and t.due_on < $1
          and t.state not in ('done', 'verified', 'cancelled'))::int as overdue_tasks
  from work.initiatives i
  join work.objectives o on o.id = i.objective_id
  join core.users l on l.id = i.lead_id
"""

_FOUNDER_ONLY = (
    "risks",
    "assumptions",
    "challenges",
    "evidence",
    "decision_id",
    "source_draft_id",
    "actual_benefit_amount",
    "actual_benefit_currency",
    "actual_benefit_evidence",
    "imperium_share",
)


def _visible(user: CurrentUser) -> str:
    if user.is_founder:
        return "$2::uuid is not null"
    return "(i.lead_id = $2 or $2 = any(i.contributor_ids))"


def _out(r: asyncpg.Record, founder: bool) -> dict[str, Any]:
    d = {k: r[k] for k in Initiative.model_fields if k in r.keys()}
    if not founder:
        for k in _FOUNDER_ONLY:
            d.pop(k, None)
    return d


@router.get("/initiatives", response_model=list[Initiative])
async def list_initiatives(user: SignedIn, status: str = "open") -> list[Initiative]:
    where = [_visible(user)]
    if status == "open":
        where.append("i.status in ('active', 'paused')")
    elif status != "all":
        where.append("i.status = $3")
    async with db.connection() as conn:
        args: list[Any] = [clock.now_wat().date(), user.id]
        if status not in ("open", "all"):
            args.append(status)
        rows = await conn.fetch(
            _SELECT + " where " + " and ".join(where) + " order by o.sort_order, o.title, i.number",
            *args,
        )
    return [Initiative(**_out(r, user.is_founder)) for r in rows]


async def _detail(conn: asyncpg.Connection, iid: UUID, user: CurrentUser) -> InitiativeDetail:
    today = clock.now_wat().date()
    r = await conn.fetchrow(_SELECT + f" where i.id = $3 and {_visible(user)}", today, user.id, iid)
    if r is None:
        raise ApiError(404, "not_found", "No such initiative")
    tasks = await conn.fetch(
        """select t.id, t.number, t.title, u.full_name as owner_name, t.state::text as state,
                  t.due_on, (t.due_on < $2 and t.state not in ('done', 'verified', 'cancelled'))
                    is true as overdue
             from work.tasks t left join core.users u on u.id = t.owner_id
            where t.initiative_id = $1 order by t.due_on nulls last, t.number""",
        iid,
        today,
    )
    metrics = await conn.fetch(
        """select id, title, unit, start_value::float8 as start_value,
                  current_value::float8 as current_value, target_value::float8 as target_value,
                  status from work.key_results where initiative_id = $1 order by sort_order""",
        iid,
    )
    reviews = (
        await conn.fetch(
            """select day, health, reasons, summary, advice, assumptions, sources
                 from work.initiative_reviews where initiative_id = $1 order by day desc limit 6""",
            iid,
        )
        if user.is_founder
        else []
    )
    return InitiativeDetail(
        **_out(r, user.is_founder),
        tasks=[InitiativeTask(**dict(t)) for t in tasks],
        metrics=[InitiativeMetric(**dict(m)) for m in metrics],
        reviews=[InitiativeReview(**dict(x)) for x in reviews],
    )


@router.get("/initiatives/{iid}", response_model=InitiativeDetail)
async def get_initiative(iid: UUID, user: SignedIn) -> InitiativeDetail:
    async with db.connection() as conn:
        return await _detail(conn, iid, user)


_NEXT = {
    "pause": ({"active"}, "paused"),
    "resume": ({"paused"}, "active"),
    "stop": ({"active", "paused"}, "stopped"),
    "succeed": ({"active", "paused"}, "succeeded"),
    "fail": ({"active", "paused"}, "failed"),
}


@router.post("/initiatives/{iid}/status", response_model=InitiativeDetail)
async def set_status(
    iid: UUID, body: StatusBody, user: Founder, request: Request
) -> InitiativeDetail:
    """Pause, resume, or close (stop, succeeded, failed) with an outcome note.
    Closing does not cancel the initiative's open tasks; Bimad decides those
    on the task board."""
    allowed, to = _NEXT[body.action]
    note = (body.note or "").strip() or None
    closing = to in ("stopped", "succeeded", "failed")
    if closing and not note:
        raise ApiError(422, "missing", "Write the outcome: what happened and what was learned")
    proof = (body.actual_benefit_evidence or "").strip() or None
    if closing and body.imperium_share is None:
        raise ApiError(422, "missing", "Say how much of the result came from Imperium's advice")
    if closing and body.actual_benefit_amount is not None:
        if not body.actual_benefit_currency:
            raise ApiError(422, "missing", "Give the currency of the actual benefit")
        if not proof:
            raise ApiError(422, "missing", "Say what shows the actual benefit")
    actual = (
        (
            body.actual_benefit_amount,
            body.actual_benefit_currency if body.actual_benefit_amount is not None else None,
            proof,
            body.imperium_share,
        )
        if closing
        else (None, None, None, None)
    )
    async with db.transaction() as conn:
        cur = await conn.fetchrow(
            "select status from work.initiatives where id = $1 for update", iid
        )
        if cur is None:
            raise ApiError(404, "not_found", "No such initiative")
        if cur["status"] not in allowed:
            raise ApiError(
                409, "invalid_state", f"A {cur['status']} initiative cannot {body.action}"
            )
        await conn.execute(
            """update work.initiatives set status = $2,
                      outcome_note = coalesce($3, outcome_note),
                      closed_at = case when $4 then now() end,
                      closed_by = case when $4 then $5::uuid end,
                      actual_benefit_amount = $6, actual_benefit_currency = $7,
                      actual_benefit_evidence = $8, imperium_share = $9
                where id = $1""",
            iid,
            to,
            note,
            closing,
            user.id,
            *actual,
        )
        await write_audit(
            conn,
            user.actor(request),
            f"initiative.{to}",
            "initiative",
            iid,
            before={"status": cur["status"]},
            after={
                "status": to,
                "note": note,
                "actual_benefit": f"{actual[1]} {actual[0]}" if actual[0] is not None else None,
                "actual_benefit_evidence": actual[2],
                "imperium_share": actual[3],
            },
        )
        return await _detail(conn, iid, user)


# Asking Imperium -----------------------------------------------------------------


class AskBody(BaseModel):
    objective_id: UUID | None = None
    category: Category | None = None


class IdeaBody(BaseModel):
    idea: str = Field(min_length=10, max_length=4000)


class Requested(BaseModel):
    status: str
    message: str


async def enqueue(
    payload: dict[str, Any], user: CurrentUser, request: Request, tasks: BackgroundTasks
) -> Requested:
    from app.jobs.runner import run_jobs

    async with db.transaction() as conn:
        busy = await conn.fetchval(
            """select 1 from ops.jobs where kind = 'strategy.propose'
                and status in ('queued', 'running')
                and created_at > now() - interval '30 minutes'"""
        )
        if busy:
            raise ApiError(409, "running", "A strategy review is already running")
        jid = await conn.fetchval(
            """insert into ops.jobs (kind, payload, max_attempts)
               values ('strategy.propose', $1, 1) returning id""",
            payload,
        )
        await write_audit(
            conn, user.actor(request), "strategy.requested", "job", jid, after=payload
        )
    tasks.add_task(run_jobs, 300)
    return Requested(
        status="started",
        message="Imperium is reviewing the evidence. Proposals arrive in your queue in a few "
        "minutes, and you will get a notification.",
    )


@router.post("/ask", response_model=Requested, status_code=202)
async def ask(body: AskBody, user: Founder, request: Request, tasks: BackgroundTasks) -> Requested:
    """Ask for strategies now, optionally focused on one objective or category."""
    payload = {k: str(v) for k, v in body.model_dump().items() if v is not None}
    return await enqueue(payload, user, request, tasks)


@router.post("/test-idea", response_model=Requested, status_code=202)
async def test_idea(
    body: IdeaBody, user: Founder, request: Request, tasks: BackgroundTasks
) -> Requested:
    """Bimad's idea or assumption: built into a strategy, or challenged with evidence."""
    return await enqueue({"idea": body.idea.strip()}, user, request, tasks)
