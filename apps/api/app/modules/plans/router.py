"""Strategic Planning: the year plan with its versions. Bimad only, on every endpoint.

A version is written as a draft, waits for Bimad, and is locked once Bimad decides.
Approving creates no task and shows nothing to staff."""

from datetime import date
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.plans import content as c
from app.modules.plans import engine

router = APIRouter(prefix="/plans", tags=["plans"])

Year = Field(ge=2020, le=2100)


# Setup --------------------------------------------------------------------------------


class FigureIn(BaseModel):
    key: Literal[
        "revenue_target",
        "profit_target",
        "last_year_revenue",
        "last_year_project_costs",
        "monthly_operating_costs",
    ]
    period: str = Field(pattern=r"^[0-9]{4}(-Q[1-4])?$")
    amount: float | None = Field(ge=0, le=1e13)  # empty: no longer set
    note: str | None = Field(default=None, max_length=500)


class SetupBody(BaseModel):
    year: int = Year
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    figures: list[FigureIn] = Field(max_length=20)
    people: list[str] = Field(max_length=30)

    @field_validator("people")
    @classmethod
    def _names(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(" ".join(n.split())[:120] for n in v if n.strip()))


class Figure(BaseModel):
    key: str
    period: str
    amount: float
    currency: str
    note: str | None


class TeamMember(BaseModel):
    user_id: UUID
    name: str
    status: str
    job_title: str | None
    missing: list[str]
    records: int  # Bimad's "Employee responsibilities" records about this person


class Setup(BaseModel):
    year: int
    figures: list[Figure]
    countries: list[str]
    divisions: list[dict[str, str]]
    people: list[str]
    without_account: list[str]
    records: int  # founder records the plan reads; sensitive ones are left out
    records_new: int  # of these, added or changed since the last plan was started
    team: list[TeamMember]


async def _setup(conn: asyncpg.Connection, year: int) -> Setup:
    settings = {
        r["key"]: r["value"]
        for r in await conn.fetch(
            "select key, value from core.settings where key in ('plan_markets', 'plan_people')"
        )
    }
    team = await engine.team(conn)
    read = await conn.fetchrow(
        """select count(*) as n, count(*) filter (where updated_at > coalesce(
                    (select max(created_at) from work.plans where year = $1), '-infinity')) as new
             from knowledge.records
            where status = 'active' and section <> 'sensitive_information'""",
        year,
    )
    names = settings.get("plan_people") or []
    markets = settings.get("plan_markets") or {}
    return Setup.model_validate(
        {
            "year": year,
            "figures": await engine.current_figures(conn, year),
            "countries": markets.get("countries", []),
            "divisions": markets.get("divisions", []),
            "people": names,
            "without_account": engine.without_account(names, team),
            "team": team,
            "records": read["n"],
            "records_new": read["new"],
        }
    )


@router.get("/setup", response_model=Setup)
async def get_setup(year: int, _: Founder) -> Setup:
    async with db.connection() as conn:
        return await _setup(conn, year)


@router.put("/setup", response_model=Setup)
async def put_setup(body: SetupBody, user: Founder, request: Request) -> Setup:
    """Bimad's own figures. A changed amount keeps the old one as history."""
    slots = [(f.key, f.period) for f in body.figures]
    if len(set(slots)) != len(slots):
        raise ApiError(422, "duplicate", "The same amount is given twice")
    for f in body.figures:
        if int(f.period[:4]) != body.year or ("-" in f.period and f.key not in engine.TARGETS):
            raise ApiError(422, "bad_period", "An amount belongs to another period")
    async with db.transaction() as conn:
        await conn.execute("select pg_advisory_xact_lock(hashtext('plan_figures'), $1)", body.year)
        old = {
            (r["key"], r["period"]): r
            for r in await conn.fetch(
                "select * from work.plan_figures where year = $1 and replaced_at is null",
                body.year,
            )
        }
        changed = []
        for f in body.figures:
            was = old.get((f.key, f.period))
            note = (f.note or "").strip() or None
            if was is None and f.amount is None:
                continue
            if (
                was is not None
                and f.amount is not None
                and float(was["amount"]) == round(f.amount, 2)
                and was["currency"] == body.currency
                and was["note"] == note
            ):
                continue
            if was is not None:
                await conn.execute(
                    "update work.plan_figures set replaced_at = now() where id = $1", was["id"]
                )
            if f.amount is not None:
                await conn.execute(
                    """insert into work.plan_figures (year, key, period, amount, currency, note,
                           created_by) values ($1, $2, $3, $4::float8::numeric, $5, $6, $7)""",
                    body.year,
                    f.key,
                    f.period,
                    round(f.amount, 2),
                    body.currency,
                    note,
                    user.id,
                )
            changed.append(f"{f.key} {f.period}")
        # One currency for the whole plan: amounts are never converted or mixed.
        if (
            await conn.fetchval(
                """select count(distinct currency) from work.plan_figures
                    where year = $1 and replaced_at is null""",
                body.year,
            )
            > 1
        ):
            raise ApiError(422, "currency", "All amounts of a year must be in one currency")
        await conn.execute(
            """insert into core.settings (key, value) values ('plan_people', $1)
               on conflict (key) do update set value = excluded.value""",
            body.people,
        )
        await write_audit(
            conn,
            user.actor(request),
            "plan.setup_changed",
            "plan",
            None,
            after={"year": body.year, "changed": changed, "people": len(body.people)},
        )
        return await _setup(conn, body.year)


# Reading ------------------------------------------------------------------------------


class PlanRow(BaseModel):
    id: UUID
    year: int
    version: int | None
    status: str
    reason: str | None
    created_at: AwareDatetime
    created_by_name: str
    based_on_version: int | None
    effective_on: date | None
    decided_at: AwareDatetime | None
    decided_by_name: str | None
    decision_note: str | None
    parts_written: int
    writing: bool


class Item(BaseModel):
    id: UUID
    item_key: UUID
    parent_id: UUID | None
    kind: str
    period: str
    country: str | None
    division: str | None
    owner_id: UUID | None
    owner_name: str | None
    content: c.Content
    edited: bool
    decision: str
    rewrites: int


class Plan(PlanRow):
    updated_at: AwareDatetime
    instructions: str | None
    error: str | None
    activated_at: AwareDatetime | None
    superseded_at: AwareDatetime | None
    decision: dict[str, Any] | None
    scenarios: list[dict[str, Any]]
    questions: list[str]
    contradictions: list[dict[str, Any]]
    checks: list[str]
    sources: dict[str, dict[str, Any]]
    markets: dict[str, Any]
    currency: str
    items: list[Item]


_ROW = """
select p.*, u.full_name as created_by_name, d.full_name as decided_by_name,
       b.version as based_on_version,
       (select count(*) from work.plan_items i where i.plan_id = p.id)::int as parts_written
  from work.plans p join core.users u on u.id = p.created_by
  left join core.users d on d.id = p.decided_by
  left join work.plans b on b.id = p.based_on
"""


async def _plan(conn: asyncpg.Connection, plan_id: UUID) -> Plan:
    p = await conn.fetchrow(_ROW + " where p.id = $1", plan_id)
    if p is None:
        raise ApiError(404, "not_found", "Plan not found")
    items = [
        dict(r)
        for r in await conn.fetch(
            """select i.*, u.full_name as owner_name, jsonb_array_length(i.earlier) as rewrites
                 from work.plan_items i left join core.users u on u.id = i.owner_id
                where i.plan_id = $1 order by i.period, i.kind desc, i.country, i.division""",
            plan_id,
        )
    ]
    snap = p["snapshot"]
    used = {
        r
        for i in items
        for f in c.STATEMENTS
        for s in i["content"].get(f) or []
        for r in s["sources"]
    }
    used |= {r for x in p["contradictions"] for r in x["sources"]}
    used |= {r for s in p["scenarios"] for a in s["assumptions"] for r in a["sources"]}
    return Plan.model_validate(
        dict(p)
        | {
            "writing": await engine.busy(conn, plan_id),
            "items": items,
            "checks": c.checks(items),
            "sources": {k: v for k, v in snap.get("sources", {}).items() if k in used},
            "markets": snap.get("markets", {}),
            "currency": snap.get("currency", "USD"),
        }
    )


@router.get("", response_model=list[PlanRow])
async def list_plans(year: int, _: Founder) -> list[PlanRow]:
    """Every version, newest first. A failed run shows only while nothing newer exists."""
    async with db.connection() as conn:
        rows = await conn.fetch(
            _ROW
            + """ where p.year = $1 and (p.status <> 'failed' or not exists
                    (select 1 from work.plans n where n.year = p.year
                        and n.created_at > p.created_at))
                  order by p.created_at desc""",
            year,
        )
        return [
            PlanRow.model_validate(
                dict(r) | {"writing": r["status"] == "draft" and await engine.busy(conn, r["id"])}
            )
            for r in rows
        ]


@router.get("/{plan_id}", response_model=Plan)
async def get_plan(plan_id: UUID, _: Founder) -> Plan:
    async with db.connection() as conn:
        return await _plan(conn, plan_id)


class Change(BaseModel):
    period: str
    country: str | None
    division: str | None
    title: str
    change: Literal["added", "removed", "changed"]
    fields: list[str]
    amount_before: float | None
    amount_after: float | None


@router.get("/{plan_id}/changes", response_model=list[Change])
async def changes(plan_id: UUID, against: UUID, _: Founder) -> list[Change]:
    """What differs in this version from another one of the same year."""
    async with db.connection() as conn:
        years = {
            r["id"]: r["year"]
            for r in await conn.fetch(
                "select id, year from work.plans where id = any($1::uuid[])", [plan_id, against]
            )
        }
        if plan_id not in years or against not in years:
            raise ApiError(404, "not_found", "Plan not found")
        if years[plan_id] != years[against]:
            raise ApiError(422, "other_year", "These versions belong to different years")
        rows = await conn.fetch(
            """select * from work.plan_items where plan_id = any($1::uuid[])
                order by period, kind desc, country, division""",
            [plan_id, against],
        )

    def used(plan: UUID) -> dict[UUID, asyncpg.Record]:
        return {
            r["item_key"]: r for r in rows if r["plan_id"] == plan and r["decision"] != "rejected"
        }

    now, then = used(plan_id), used(against)
    out = []
    for key, r in {**then, **now}.items():
        a, b = then.get(key), now.get(key)
        fields = []
        if a and b:
            fields = [
                f for f in c.Content.model_fields if a["content"].get(f) != b["content"].get(f)
            ]
            if a["owner_id"] != b["owner_id"]:
                fields.append("owner")
            if not fields:
                continue
        out.append(
            Change(
                period=r["period"],
                country=r["country"],
                division=r["division"],
                title=r["content"]["title"],
                change="changed" if a and b else "added" if b else "removed",
                fields=fields,
                amount_before=a["content"]["revenue_target"]["amount"] if a else None,
                amount_after=b["content"]["revenue_target"]["amount"] if b else None,
            )
        )
    return sorted(out, key=lambda x: (x.period, x.country or "", x.division or ""))


# Writing ------------------------------------------------------------------------------


class GenerateBody(BaseModel):
    year: int = Year
    reason: str | None = Field(default=None, max_length=1000)
    instructions: str | None = Field(default=None, max_length=4000)
    based_on: UUID | None = None


class Started(BaseModel):
    id: UUID


def _run(tasks: BackgroundTasks) -> None:
    from app.jobs.runner import run_jobs

    tasks.add_task(run_jobs, 300)


async def _locked(conn: asyncpg.Connection, plan_id: UUID) -> asyncpg.Record:
    p = await conn.fetchrow("select * from work.plans where id = $1 for update", plan_id)
    if p is None:
        raise ApiError(404, "not_found", "Plan not found")
    return p


async def _open(conn: asyncpg.Connection, plan_id: UUID) -> asyncpg.Record:
    """The version, only while it waits for Bimad and nothing is rewriting it."""
    p = await _locked(conn, plan_id)
    if p["status"] != "pending_approval":
        raise ApiError(409, "locked", "This version is decided and cannot be changed")
    if await engine.busy(conn, plan_id):
        raise ApiError(409, "running", "Imperium is still rewriting a part of this version")
    return p


@router.post("/generate", response_model=Started, status_code=202)
async def generate(
    body: GenerateBody, user: Founder, request: Request, tasks: BackgroundTasks
) -> Started:
    async with db.transaction() as conn:
        if body.based_on and body.year != await conn.fetchval(
            "select year from work.plans where id = $1", body.based_on
        ):
            raise ApiError(422, "other_year", "That version belongs to another year")
        try:
            async with conn.transaction():
                pid = await conn.fetchval(
                    """insert into work.plans (year, based_on, reason, instructions, created_by)
                       values ($1, $2, $3, $4, $5) returning id""",
                    body.year,
                    body.based_on,
                    (body.reason or "").strip() or None,
                    (body.instructions or "").strip() or None,
                    user.id,
                )
        except asyncpg.UniqueViolationError as e:
            raise ApiError(409, "running", "A plan for this year is already being written") from e
        await engine.queue_step(conn, pid)
        await write_audit(
            conn, user.actor(request), "plan.requested", "plan", pid, after={"year": body.year}
        )
    _run(tasks)
    return Started(id=pid)


@router.post("/{plan_id}/continue", response_model=Started, status_code=202)
async def go_on(plan_id: UUID, user: Founder, request: Request, tasks: BackgroundTasks) -> Started:
    """Carry on after a step failed; the finished steps are kept."""
    async with db.transaction() as conn:
        p = await _locked(conn, plan_id)
        if p["status"] not in ("failed", "draft") or await engine.busy(conn, plan_id):
            raise ApiError(409, "not_stopped", "This plan is not waiting to be continued")
        try:
            async with conn.transaction():
                await conn.execute(
                    "update work.plans set status = 'draft', error = null where id = $1", plan_id
                )
        except asyncpg.UniqueViolationError as e:
            raise ApiError(409, "running", "A plan for this year is already being written") from e
        await engine.queue_step(conn, plan_id)
        await write_audit(conn, user.actor(request), "plan.continued", "plan", plan_id)
    _run(tasks)
    return Started(id=plan_id)


class RevisionBody(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/{plan_id}/revise", response_model=Started, status_code=201)
async def revise(plan_id: UUID, body: RevisionBody, user: Founder, request: Request) -> Started:
    """A new version with the same text, to edit by hand. The old one stays as it is."""
    async with db.transaction() as conn:
        p = await _locked(conn, plan_id)
        if p["status"] in ("draft", "failed", "pending_approval"):
            raise ApiError(409, "still_open", "This version can still be edited itself")
        version = await engine.give_number(conn, p["year"])
        nid = await conn.fetchval(
            """insert into work.plans (year, version, status, based_on, reason, snapshot,
                   source_pack, scenarios, questions, contradictions, created_by)
               select year, $2, 'pending_approval', id, $3, snapshot, source_pack, scenarios,
                      questions, contradictions, $4 from work.plans where id = $1 returning id""",
            plan_id,
            version,
            body.reason.strip(),
            user.id,
        )
        await conn.execute(
            """insert into work.plan_items (plan_id, item_key, kind, period, country, division,
                   owner_id, original_owner_id, content, original)
               select $2, item_key, kind, period, country, division, owner_id, owner_id, content,
                      content from work.plan_items where plan_id = $1""",
            plan_id,
            nid,
        )
        await conn.execute(
            """update work.plan_items n set parent_id = np.id
                 from work.plan_items o join work.plan_items op on op.id = o.parent_id
                 join work.plan_items np on np.item_key = op.item_key and np.plan_id = $2
                where n.plan_id = $2 and o.plan_id = $1 and o.item_key = n.item_key""",
            plan_id,
            nid,
        )
        await write_audit(
            conn,
            user.actor(request),
            "plan.revised",
            "plan",
            nid,
            after={"year": p["year"], "version": version, "from_version": p["version"]},
        )
    return Started(id=nid)


class ItemBody(BaseModel):
    """Only the fields sent are changed. Statements are plain lines of text."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    revenue_amount: float | None = Field(default=None, ge=0, le=1e13)
    owner_id: UUID | None = None
    statements: dict[str, list[str]] = {}
    kpis: list[c.Kpi] | None = Field(default=None, max_length=12)
    deadlines: list[c.Deadline] | None = Field(default=None, max_length=15)
    risks: list[c.Risk] | None = Field(default=None, max_length=10)

    @field_validator("statements")
    @classmethod
    def _known(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        if set(v) - set(c.STATEMENTS):
            raise ValueError("unknown field")
        if any(len(lines) > 15 or any(len(x) > 1500 for x in lines) for lines in v.values()):
            raise ValueError("too long")
        return v


async def _item(conn: asyncpg.Connection, plan_id: UUID, item_id: UUID) -> asyncpg.Record:
    i = await conn.fetchrow(
        "select * from work.plan_items where id = $1 and plan_id = $2", item_id, plan_id
    )
    if i is None:
        raise ApiError(404, "not_found", "This part is not in the plan")
    return i


@router.patch("/{plan_id}/items/{item_id}", response_model=Plan)
async def edit_item(
    plan_id: UUID, item_id: UUID, body: ItemBody, user: Founder, request: Request
) -> Plan:
    async with db.transaction() as conn:
        await _open(conn, plan_id)
        i = await _item(conn, plan_id, item_id)
        old = c.Content.model_validate(i["content"])
        new = old.model_copy(deep=True)
        if body.title is not None:
            new.title = body.title.strip() or old.title
        if body.summary is not None:
            new.summary = body.summary.strip()
        if body.revenue_amount is not None:
            amount = round(body.revenue_amount, 2)
            if amount != old.revenue_target.amount:
                new.revenue_target = c.Target(
                    amount=amount, currency=old.revenue_target.currency, label="founder"
                )
        for field, lines in body.statements.items():
            same = {s.text: s for s in getattr(old, field)}
            texts = [" ".join(x.split()) for x in lines if x.strip()]
            # A line Bimad rewrote is Bimad's own and loses its label and sources.
            setattr(
                new, field, [same.get(t) or c.Statement(text=t, label="founder") for t in texts]
            )
        for field in ("kpis", "deadlines", "risks"):
            if (v := getattr(body, field)) is not None:
                setattr(new, field, v)
        owner = i["owner_id"]
        if "owner_id" in body.model_fields_set and body.owner_id != owner:
            owner = body.owner_id
            if owner and not await conn.fetchval(
                """select 1 from core.users where id = $1 and status = 'active'
                    and role <> 'founder'""",
                owner,
            ):
                raise ApiError(422, "bad_owner", "Choose an active staff account")
            new.unmatched_owner = None
        after = c.Content.model_validate(new.model_dump()).model_dump(mode="json")
        changed = [f for f in c.Content.model_fields if after[f] != i["content"].get(f)]
        if owner != i["owner_id"]:
            changed.append("owner")
        if changed:
            await conn.execute(
                """update work.plan_items set content = $2, owner_id = $3, edited = true,
                          earlier = earlier || $4::jsonb where id = $1""",
                item_id,
                after,
                owner,
                [
                    {
                        "content": i["content"],
                        "until": clock.now_wat().isoformat(),
                        "by": "founder",
                    }
                ],
            )
            await conn.execute("update work.plans set updated_at = now() where id = $1", plan_id)
            await write_audit(
                conn,
                user.actor(request),
                "plan.item_edited",
                "plan_item",
                item_id,
                after={"plan": str(plan_id), "fields": changed},
            )
        return await _plan(conn, plan_id)


class RewriteBody(BaseModel):
    instructions: str = Field(min_length=3, max_length=2000)


@router.post("/{plan_id}/items/{item_id}/regenerate", response_model=Started, status_code=202)
async def regenerate_item(
    plan_id: UUID,
    item_id: UUID,
    body: RewriteBody,
    user: Founder,
    request: Request,
    tasks: BackgroundTasks,
) -> Started:
    async with db.transaction() as conn:
        await _open(conn, plan_id)
        await _item(conn, plan_id, item_id)
        await conn.execute(
            "insert into ops.jobs (kind, payload, max_attempts) values ('plan.item', $1, 1)",
            {
                "plan_id": str(plan_id),
                "item_id": str(item_id),
                "instructions": body.instructions.strip(),
            },
        )
        await write_audit(
            conn, user.actor(request), "plan.item_rewrite_requested", "plan_item", item_id
        )
    _run(tasks)
    return Started(id=plan_id)


# Deciding -----------------------------------------------------------------------------


class DecideBody(BaseModel):
    decision: Literal["approve", "reject"]
    # The version as Bimad saw it; a change since then stops the decision.
    seen: AwareDatetime
    item_ids: list[UUID] | None = Field(default=None, max_length=200)  # empty: every part
    effective_on: date | None = None
    comments: str | None = Field(default=None, max_length=2000)


def _chosen(items: list[asyncpg.Record], wanted: list[UUID] | None) -> set[UUID]:
    by_id = {i["id"]: i for i in items}
    chosen = set(by_id) if wanted is None else set(wanted)
    if not chosen:
        raise ApiError(422, "nothing_chosen", "Choose at least one part to approve")
    if chosen - set(by_id):
        raise ApiError(422, "unknown_item", "A chosen part is not in this version")
    for i in chosen:
        above = by_id[i]["parent_id"]
        if above and above not in chosen:
            title = by_id[above]["content"]["title"]
            raise ApiError(
                422,
                "parent_missing",
                f"“{by_id[i]['content']['title']}” belongs to “{title}”. Approve that one as well.",
            )
    return chosen


@router.post("/{plan_id}/decide", response_model=Plan)
async def decide(plan_id: UUID, body: DecideBody, user: Founder, request: Request) -> Plan:
    """All in one transaction: the decision, the lock, and the version it replaces."""
    today = clock.now_wat().date()
    comments = (body.comments or "").strip() or None
    async with db.transaction() as conn:
        p = await _locked(conn, plan_id)
        settled = {"approve": ("approved", "active", "superseded"), "reject": ("rejected",)}
        if p["status"] in settled[body.decision]:
            return await _plan(conn, plan_id)  # the same decision sent twice
        await _open(conn, plan_id)
        if p["updated_at"] != body.seen:
            raise ApiError(
                409, "changed", "This version changed since you opened it. Look at it again."
            )
        items = await conn.fetch("select * from work.plan_items where plan_id = $1", plan_id)
        edited = [str(i["id"]) for i in items if i["edited"]]
        if body.decision == "reject":
            if comments is None:
                raise ApiError(422, "comment_needed", "Say why, so the next version can improve")
            chosen: set[UUID] = set()
            effective = None
        else:
            chosen = _chosen(items, body.item_ids)
            effective = body.effective_on or max(today, date(p["year"], 1, 1))
            if effective < today or effective > date(p["year"], 12, 31):
                raise ApiError(422, "bad_date", "Choose a date from today to the end of the year")
        await conn.execute(
            """update work.plan_items set decision =
                      case when id = any($2::uuid[]) then 'approved' else 'rejected' end
                where plan_id = $1""",
            plan_id,
            list(chosen),
        )
        if body.decision == "approve":
            # A version that was approved but not yet in force gives way to this one.
            await conn.execute(
                """update work.plans set status = 'superseded', superseded_at = now()
                    where year = $1 and status = 'approved'""",
                p["year"],
            )
        await conn.execute(
            """update work.plans set status = $2, decided_by = $3, decided_at = now(),
                      decision_note = $4, effective_on = $5, decision = $6 where id = $1""",
            plan_id,
            "approved" if body.decision == "approve" else "rejected",
            user.id,
            comments,
            effective,
            {
                "approved": sorted(str(i) for i in chosen),
                "left_out": sorted(str(i["id"]) for i in items if i["id"] not in chosen),
                "edited": sorted(edited),
            },
        )
        if effective and effective <= today:
            await engine.activate(conn, plan_id)
        await write_audit(
            conn,
            user.actor(request),
            f"plan.{'approved' if body.decision == 'approve' else 'rejected'}",
            "plan",
            plan_id,
            after={
                "year": p["year"],
                "version": p["version"],
                "approved_parts": len(chosen),
                "left_out": len(items) - len(chosen),
                "effective_on": effective.isoformat() if effective else None,
            },
        )
        return await _plan(conn, plan_id)
