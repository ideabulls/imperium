"""Responsibility areas ("hats"): one owner and one backup each."""

import re
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.clock import now_wat
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn

router = APIRouter(prefix="/hats", tags=["hats"])


class Hat(BaseModel):
    id: UUID
    key: str
    name: str
    owner_id: UUID | None
    owner_name: str | None
    backup_id: UUID | None
    backup_name: str | None
    since: date | None
    weight: str | None  # primary or secondary area for the owner


class AssignmentBody(BaseModel):
    owner_id: UUID
    backup_id: UUID | None = None
    weight: Literal["primary", "secondary"] = "primary"


class HatCreate(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    questions: list[str] = Field(min_length=1, max_length=4)


class HatPatch(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=80)
    archived: bool | None = None


class QuestionsBody(BaseModel):
    questions: list[str] = Field(min_length=1, max_length=4)


def _clean(qs: list[str]) -> list[str]:
    out = [q.strip() for q in qs if q.strip()]
    if not out or any(len(q) < 5 or len(q) > 300 for q in out):
        raise ApiError(422, "invalid", "Each question needs 5 to 300 characters")
    return out


async def _set_questions(conn, hat_id: UUID, qs: list[str], by: UUID) -> None:  # type: ignore[no-untyped-def]
    await conn.execute(
        "update work.question_bank set active = false where hat_id = $1 and kind = 'core'", hat_id
    )
    for i, q in enumerate(qs, start=1):
        await conn.execute(
            """insert into work.question_bank (hat_id, kind, prompt, sort_order, created_by)
               values ($1, 'core', $2, $3, $4)""",
            hat_id,
            q,
            i,
            by,
        )


_SELECT = """
  select h.id, h.key, h.name, a.owner_id, o.full_name as owner_name,
         a.backup_id, b.full_name as backup_name, a.starts_on as since, a.weight
    from core.hats h
    left join core.hat_assignments a on a.hat_id = h.id and a.ends_on is null
    left join core.users o on o.id = a.owner_id
    left join core.users b on b.id = a.backup_id
   where h.status = 'active'
"""


@router.get("", response_model=list[Hat])
async def list_hats(_: SignedIn) -> list[Hat]:
    async with db.connection() as conn:
        rows = await conn.fetch(_SELECT + " order by h.sort_order")
    return [Hat(**dict(r)) for r in rows]


@router.put("/{hat_id}/assignment", response_model=Hat)
async def assign(hat_id: UUID, body: AssignmentBody, user: Founder, request: Request) -> Hat:
    if body.backup_id == body.owner_id:
        raise ApiError(422, "invalid", "The backup must be a different person from the owner")
    today = now_wat().date()
    async with db.transaction() as conn:
        if not await conn.fetchval("select 1 from core.hats where id = $1", hat_id):
            raise ApiError(404, "not_found", "No such responsibility area")
        ids = [i for i in (body.owner_id, body.backup_id) if i]
        active = await conn.fetchval(
            "select count(*) from core.users where id = any($1::uuid[]) and status = 'active'", ids
        )
        if active != len(ids):
            raise ApiError(422, "invalid", "Owner and backup must be active accounts")
        cur = await conn.fetchrow(
            "select * from core.hat_assignments where hat_id = $1 and ends_on is null for update",
            hat_id,
        )
        before = (
            {
                "owner_id": str(cur["owner_id"]),
                "backup_id": str(cur["backup_id"] or ""),
                "weight": cur["weight"],
            }
            if cur
            else None
        )
        if cur and cur["starts_on"] >= today:
            await conn.execute(
                """update core.hat_assignments set owner_id = $2, backup_id = $3, weight = $4
                    where id = $1""",
                cur["id"],
                body.owner_id,
                body.backup_id,
                body.weight,
            )
        else:
            if cur:
                await conn.execute(
                    "update core.hat_assignments set ends_on = $2 where id = $1",
                    cur["id"],
                    today.fromordinal(today.toordinal() - 1),
                )
            await conn.execute(
                """insert into core.hat_assignments (hat_id, owner_id, backup_id, starts_on,
                     created_by, weight) values ($1, $2, $3, $4, $5, $6)""",
                hat_id,
                body.owner_id,
                body.backup_id,
                today,
                user.id,
                body.weight,
            )
        await write_audit(
            conn,
            user.actor(request),
            "hat.assigned",
            "hat",
            hat_id,
            before=before,
            after={
                "owner_id": str(body.owner_id),
                "backup_id": str(body.backup_id or ""),
                "weight": body.weight,
            },
        )
        row = await conn.fetchrow(_SELECT + " and h.id = $1", hat_id)
    return Hat(**dict(row))


@router.post("", response_model=Hat, status_code=201)
async def create_hat(body: HatCreate, user: Founder, request: Request) -> Hat:
    qs = _clean(body.questions)
    name = body.name.strip()
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "area"
    async with db.transaction() as conn:
        if await conn.fetchval(
            "select 1 from core.hats where lower(name) = lower($1) and status = 'active'", name
        ):
            raise ApiError(409, "duplicate", "An area with that name already exists")
        base, n = key, 2
        while await conn.fetchval("select 1 from core.hats where key = $1", key):
            key, n = f"{base}_{n}", n + 1
        hat_id = await conn.fetchval(
            """insert into core.hats (key, name, description, sort_order, created_by)
               values ($1, $2, $3, (select coalesce(max(sort_order), 0) + 1 from core.hats), $4)
               returning id""",
            key,
            name,
            body.description,
            user.id,
        )
        await _set_questions(conn, hat_id, qs, user.id)
        await write_audit(
            conn,
            user.actor(request),
            "hat.created",
            "hat",
            hat_id,
            after={"name": name, "questions": qs},
        )
        row = await conn.fetchrow(_SELECT + " and h.id = $1", hat_id)
    return Hat(**dict(row))


@router.patch("/{hat_id}", response_model=Hat | None)
async def edit_hat(hat_id: UUID, body: HatPatch, user: Founder, request: Request) -> Hat | None:
    async with db.transaction() as conn:
        cur = await conn.fetchrow("select name, status from core.hats where id = $1", hat_id)
        if cur is None:
            raise ApiError(404, "not_found", "No such responsibility area")
        if body.name:
            await conn.execute(
                "update core.hats set name = $2 where id = $1", hat_id, body.name.strip()
            )
        if body.archived:
            open_tasks = await conn.fetchval(
                """select count(*) from work.tasks where hat_id = $1
                    and state not in ('done', 'verified', 'cancelled')""",
                hat_id,
            )
            if open_tasks:
                raise ApiError(
                    409, "open_tasks", f"Move or finish its {open_tasks} open task(s) first"
                )
            await conn.execute("update core.hats set status = 'archived' where id = $1", hat_id)
            await conn.execute(
                """update core.hat_assignments set ends_on = $2
                    where hat_id = $1 and ends_on is null""",
                hat_id,
                now_wat().date(),
            )
        await write_audit(
            conn,
            user.actor(request),
            "hat.archived" if body.archived else "hat.renamed",
            "hat",
            hat_id,
            before={"name": cur["name"]},
            after=body.model_dump(exclude_none=True),
        )
        row = await conn.fetchrow(_SELECT + " and h.id = $1", hat_id)
    return Hat(**dict(row)) if row else None


@router.get("/{hat_id}/questions", response_model=list[str])
async def questions(hat_id: UUID, _: Founder) -> list[str]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select prompt from work.question_bank
                where hat_id = $1 and kind = 'core' and active order by sort_order""",
            hat_id,
        )
    return [r["prompt"] for r in rows]


@router.put("/{hat_id}/questions", response_model=list[str])
async def set_questions(
    hat_id: UUID, body: QuestionsBody, user: Founder, request: Request
) -> list[str]:
    qs = _clean(body.questions)
    async with db.transaction() as conn:
        if not await conn.fetchval("select 1 from core.hats where id = $1", hat_id):
            raise ApiError(404, "not_found", "No such responsibility area")
        await _set_questions(conn, hat_id, qs, user.id)
        await write_audit(
            conn, user.actor(request), "hat.questions_set", "hat", hat_id, after={"questions": qs}
        )
    return qs
