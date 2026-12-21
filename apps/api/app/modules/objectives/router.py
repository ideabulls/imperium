"""Quarterly objectives and key results. Everyone reads them; Bimad sets them;
an objective's owner (or Bimad) updates its key results."""

from datetime import date, datetime
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn

router = APIRouter(prefix="/objectives", tags=["objectives"])


def quarter_of(d: date) -> str:
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


class KeyResult(BaseModel):
    id: UUID
    title: str
    start_value: float
    target_value: float | None
    current_value: float | None
    unit: str | None
    status: str
    note: str | None
    progress: float | None
    updated_at: datetime


class Objective(BaseModel):
    id: UUID
    quarter: str
    title: str
    description: str | None
    owner_id: UUID | None
    owner_name: str | None
    status: str
    key_results: list[KeyResult]
    tasks_open: int
    tasks_done: int
    commitments: int
    decisions: int


class ObjectiveBody(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    owner_id: UUID | None = None
    quarter: str | None = Field(default=None, pattern=r"^[0-9]{4}-Q[1-4]$")


class ObjectivePatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    owner_id: UUID | None = None
    status: str | None = Field(default=None, pattern="^(active|done|dropped)$")


class KRBody(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    start_value: float = 0
    target_value: float | None = None
    unit: str | None = Field(default=None, max_length=20)


class KRUpdate(BaseModel):
    current_value: float | None = None
    status: str | None = Field(default=None, pattern="^(on_track|at_risk|off_track|done)$")
    note: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, min_length=3, max_length=200)
    target_value: float | None = None


def _progress(k: asyncpg.Record) -> float | None:
    if k["target_value"] is None or k["current_value"] is None:
        return None
    span = float(k["target_value"]) - float(k["start_value"])
    if span == 0:
        return 100.0
    return round(
        max(0.0, min(100.0, 100 * (float(k["current_value"]) - float(k["start_value"])) / span)), 1
    )


async def _load(conn: asyncpg.Connection, where: str, *args: object) -> list[Objective]:
    rows = await conn.fetch(
        f"""select o.*, u.full_name as owner_name,
                   (select count(*) from work.tasks t where t.objective_id = o.id
                     and t.state not in ('done', 'verified', 'cancelled', 'suggested'))
                     as tasks_open,
                   (select count(*) from work.tasks t where t.objective_id = o.id
                     and t.state in ('done', 'verified')) as tasks_done,
                   (select count(*) from work.weekly_commitments c
                     where c.objective_id = o.id) as commitments,
                   (select count(*) from work.decisions d where d.objective_id = o.id
                     and d.status = 'active') as decisions
              from work.objectives o left join core.users u on u.id = o.owner_id
             where {where} order by o.sort_order, o.created_at""",
        *args,
    )
    out = []
    for o in rows:
        krs = await conn.fetch(
            "select * from work.key_results where objective_id = $1 order by sort_order, title",
            o["id"],
        )
        out.append(
            Objective(
                id=o["id"],
                quarter=o["quarter"],
                title=o["title"],
                description=o["description"],
                owner_id=o["owner_id"],
                owner_name=o["owner_name"],
                status=o["status"],
                key_results=[
                    KeyResult(
                        id=k["id"],
                        title=k["title"],
                        start_value=float(k["start_value"]),
                        target_value=float(k["target_value"])
                        if k["target_value"] is not None
                        else None,
                        current_value=float(k["current_value"])
                        if k["current_value"] is not None
                        else None,
                        unit=k["unit"],
                        status=k["status"],
                        note=k["note"],
                        progress=_progress(k),
                        updated_at=k["updated_at"],
                    )
                    for k in krs
                ],
                tasks_open=o["tasks_open"],
                tasks_done=o["tasks_done"],
                commitments=o["commitments"],
                decisions=o["decisions"],
            )
        )
    return out


@router.get("", response_model=list[Objective])
async def list_objectives(_: SignedIn, quarter: str | None = None) -> list[Objective]:
    q = quarter or quarter_of(clock.now_wat().date())
    async with db.connection() as conn:
        return await _load(conn, "o.quarter = $1 and o.status <> 'dropped'", q)


@router.post("", response_model=Objective, status_code=201)
async def create(body: ObjectiveBody, user: Founder, request: Request) -> Objective:
    q = body.quarter or quarter_of(clock.now_wat().date())
    async with db.transaction() as conn:
        n = await conn.fetchval(
            "select count(*) from work.objectives where quarter = $1 and status = 'active'", q
        )
        if n >= 5:
            raise ApiError(409, "too_many", "Keep to 5 objectives a quarter")
        oid = await conn.fetchval(
            """insert into work.objectives (quarter, title, description, owner_id, sort_order,
                   created_by) values ($1, $2, $3, $4, $5, $6) returning id""",
            q,
            body.title.strip(),
            body.description,
            body.owner_id,
            n + 1,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "objective.created",
            "objective",
            oid,
            after=body.model_dump(mode="json"),
        )
        return (await _load(conn, "o.id = $1", oid))[0]


@router.patch("/{oid}", response_model=Objective)
async def edit(oid: UUID, body: ObjectivePatch, user: Founder, request: Request) -> Objective:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise ApiError(422, "invalid", "Nothing to change")
    async with db.transaction() as conn:
        cols = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(changes))
        r = await conn.execute(
            f"update work.objectives set {cols} where id = $1", oid, *changes.values()
        )
        if r.endswith(" 0"):
            raise ApiError(404, "not_found", "No such objective")
        await write_audit(
            conn,
            user.actor(request),
            "objective.edited",
            "objective",
            oid,
            after={k: str(v) for k, v in changes.items()},
        )
        return (await _load(conn, "o.id = $1", oid))[0]


@router.post("/{oid}/key-results", response_model=Objective, status_code=201)
async def add_kr(oid: UUID, body: KRBody, user: Founder, request: Request) -> Objective:
    async with db.transaction() as conn:
        if not await conn.fetchval("select 1 from work.objectives where id = $1", oid):
            raise ApiError(404, "not_found", "No such objective")
        kid = await conn.fetchval(
            """insert into work.key_results (objective_id, title, start_value, target_value, unit,
                   current_value, sort_order, updated_by)
               values ($1, $2, $3, $4, $5, $3,
                       (select count(*) from work.key_results where objective_id = $1), $6)
               returning id""",
            oid,
            body.title.strip(),
            body.start_value,
            body.target_value,
            body.unit,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "key_result.created",
            "key_result",
            kid,
            after=body.model_dump(mode="json"),
        )
        return (await _load(conn, "o.id = $1", oid))[0]


@router.patch("/key-results/{kid}", response_model=Objective)
async def update_kr(kid: UUID, body: KRUpdate, user: SignedIn, request: Request) -> Objective:
    changes = body.model_dump(exclude_unset=True)
    async with db.transaction() as conn:
        k = await conn.fetchrow(
            """select k.objective_id, o.owner_id, i.lead_id from work.key_results k
                 join work.objectives o on o.id = k.objective_id
                 left join work.initiatives i on i.id = k.initiative_id where k.id = $1""",
            kid,
        )
        if k is None:
            raise ApiError(404, "not_found", "No such key result")
        # A strategy's success measures are kept by the initiative's lead.
        if not (user.is_founder or user.id in (k["owner_id"], k["lead_id"])):
            raise ApiError(403, "forbidden", "Only the objective's owner or Bimad can update it")
        if not user.is_founder and ({"title", "target_value"} & set(changes)):
            raise ApiError(403, "forbidden", "Only Bimad changes the key result itself")
        if changes:
            cols = ", ".join(f"{c} = ${i + 2}" for i, c in enumerate(changes))
            await conn.execute(
                f"update work.key_results set {cols}, updated_at = now(),"
                f" updated_by = ${len(changes) + 2} where id = $1",
                kid,
                *changes.values(),
                user.id,
            )
        await write_audit(
            conn,
            user.actor(request),
            "key_result.updated",
            "key_result",
            kid,
            after={c: str(v) for c, v in changes.items()},
        )
        return (await _load(conn, "o.id = $1", k["objective_id"]))[0]
