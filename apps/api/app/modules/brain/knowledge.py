"""Knowledge units (facts, procedures, policies, lessons learned), the curation
flow, keyword search across approved knowledge, and the Knowledge Gap Register.

Flow: anyone drafts -> the curator (Joy) checks and submits -> Bimad approves,
one at a time or as the Saturday batch. Only approved units are searched."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn
from app.modules.brain.common import can_curate, need_curator, notify

router = APIRouter(prefix="/knowledge", tags=["brain"])

Kind = Literal["fact", "procedure", "policy", "lesson", "contact", "faq"]


class Unit(BaseModel):
    id: UUID
    kind: str
    title: str
    body: str
    what_happened: str | None
    do_next_time: str | None
    tags: list[str]
    hat_id: UUID | None
    hat_name: str | None
    source_post_id: UUID | None
    status: str
    proposed_by_name: str | None
    curated_by_name: str | None
    approved_at: datetime | None
    reject_reason: str | None
    review_on: date | None
    updated_at: datetime


class UnitBody(BaseModel):
    kind: Kind = "fact"
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=3, max_length=8000)
    what_happened: str | None = Field(default=None, max_length=4000)
    do_next_time: str | None = Field(default=None, max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=8)
    hat_id: UUID | None = None
    source_post_id: UUID | None = None
    review_on: date | None = None
    gap_id: UUID | None = None


class UnitPatch(BaseModel):
    kind: Kind | None = None
    title: str | None = Field(default=None, min_length=3, max_length=200)
    body: str | None = Field(default=None, min_length=3, max_length=8000)
    what_happened: str | None = Field(default=None, max_length=4000)
    do_next_time: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = Field(default=None, max_length=8)
    hat_id: UUID | None = None
    review_on: date | None = None


class ActionBody(BaseModel):
    action: Literal["submit", "send_back", "approve", "reject", "retire"]
    reason: str | None = Field(default=None, max_length=1000)


class BatchBody(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=100)


class Hit(BaseModel):
    kind: Literal["knowledge", "answer", "decision", "area", "post", "record", "other"]
    id: UUID
    title: str
    snippet: str
    rank: float
    # Confirmed by Bimad, or only reported by someone? None: the kind says it.
    verified: bool | None = None


class Gap(BaseModel):
    id: UUID
    question: str
    raised_by_name: str | None
    status: str
    unit_id: UUID | None
    note: str | None
    created_at: datetime


class GapClose(BaseModel):
    status: Literal["filled", "dismissed"]
    unit_id: UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


_UNIT = """select k.*, h.name as hat_name, p.full_name as proposed_by_name,
                  c.full_name as curated_by_name
             from knowledge.units k left join core.hats h on h.id = k.hat_id
             left join core.users p on p.id = k.proposed_by
             left join core.users c on c.id = k.curated_by"""


def _unit(r: asyncpg.Record) -> Unit:
    return Unit(**{k: r[k] for k in Unit.model_fields})


async def _one(conn: asyncpg.Connection, uid: UUID) -> Unit:
    r = await conn.fetchrow(_UNIT + " where k.id = $1", uid)
    if r is None:
        raise ApiError(404, "not_found", "No such knowledge item")
    return _unit(r)


@router.get("", response_model=list[Unit])
async def list_units(
    user: SignedIn,
    status: Literal["approved", "draft", "submitted", "mine", "retired"] = "approved",
    kind: Kind | None = None,
) -> list[Unit]:
    where: list[str] = []
    args: list[Any] = []
    if status == "mine":
        args.append(user.id)
        where.append(f"k.proposed_by = ${len(args)}")
    else:
        if status in ("draft", "submitted", "retired") and not can_curate(user):
            raise ApiError(403, "forbidden", "Only the curator or Bimad sees this list")
        args.append(status)
        where.append(f"k.status = ${len(args)}")
    if kind:
        args.append(kind)
        where.append(f"k.kind = ${len(args)}")
    async with db.connection() as conn:
        rows = await conn.fetch(
            _UNIT + " where " + " and ".join(where) + " order by k.updated_at desc limit 200", *args
        )
    return [_unit(r) for r in rows]


@router.get("/search", response_model=list[Hit])
async def search_route(user: SignedIn, q: str) -> list[Hit]:
    async with db.connection() as conn:
        return await search(conn, q, private=user.is_founder)


def query_words(q: str) -> list[str]:
    return [w for w in "".join(c if c.isalnum() else " " for c in q.lower()).split() if len(w) > 2]


async def search(
    conn: asyncpg.Connection, q: str, limit: int = 10, private: bool = False
) -> list[Hit]:
    """Keyword search over approved knowledge, approved answers and decisions in force.
    Words are OR-ed so a question in plain language still finds matches.
    `private` adds answers that were given to Bimad only."""
    words = query_words(q)
    if not words:
        return []
    rows = await conn.fetch(
        """with tq as (select to_tsquery('english', $1) as q)
           select 'knowledge' as kind, k.id, k.title,
                  ts_headline('english', k.body, tq.q, 'MaxWords=30, MinWords=10') as snippet,
                  ts_rank(k.search, tq.q) as rank
             from knowledge.units k, tq where k.status = 'approved' and k.search @@ tq.q
           union all
           select 'answer', a.id, a.question, left(a.answer, 240), ts_rank(a.search, tq.q)
             from ai.approved_answers a, tq where a.status = 'active' and a.search @@ tq.q
               and ($3 or not a.founder_only)
           union all
           select 'decision', d.id, d.title, left(d.decision, 240), ts_rank(d.search, tq.q)
             from work.decisions d, tq where d.status = 'active' and d.search @@ tq.q
           order by rank desc limit $2""",
        " | ".join(words),
        limit,
        private,
    )
    return [Hit(**dict(r)) for r in rows]


@router.get("/{uid}", response_model=Unit)
async def get_unit(uid: UUID, user: SignedIn) -> Unit:
    async with db.connection() as conn:
        u = await _one(conn, uid)
        if u.status != "approved" and not can_curate(user):
            mine = await conn.fetchval(
                "select proposed_by = $2 from knowledge.units where id = $1", uid, user.id
            )
            if not mine:
                raise ApiError(404, "not_found", "No such knowledge item")
        return u


@router.post("", response_model=Unit, status_code=201)
async def create_unit(body: UnitBody, user: SignedIn, request: Request) -> Unit:
    tags = sorted({t.strip().lower() for t in body.tags if t.strip()})
    curator = can_curate(user)
    async with db.transaction() as conn:
        uid = await conn.fetchval(
            """insert into knowledge.units (kind, title, body, what_happened, do_next_time, tags,
                   hat_id, source_post_id, review_on, status, proposed_by, curated_by, curated_at)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13) returning id""",
            body.kind,
            body.title.strip(),
            body.body.strip(),
            body.what_happened,
            body.do_next_time,
            tags,
            body.hat_id,
            body.source_post_id,
            body.review_on,
            "submitted" if curator else "draft",
            user.id,
            user.id if curator else None,
            clock.now_wat() if curator else None,
        )
        if body.source_post_id:
            await conn.execute(
                "update knowledge.hub_posts set status = 'curated' where id = $1",
                body.source_post_id,
            )
        if body.gap_id:
            await conn.execute(
                "update knowledge.gaps set unit_id = $2 where id = $1 and status = 'open'",
                body.gap_id,
                uid,
            )
        await write_audit(
            conn,
            user.actor(request),
            "knowledge.drafted",
            "knowledge_unit",
            uid,
            after={"title": body.title, "kind": body.kind},
        )
        return await _one(conn, uid)


@router.patch("/{uid}", response_model=Unit)
async def edit_unit(uid: UUID, body: UnitPatch, user: SignedIn, request: Request) -> Unit:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise ApiError(422, "invalid", "Nothing to change")
    async with db.transaction() as conn:
        cur = await conn.fetchrow("select * from knowledge.units where id = $1 for update", uid)
        if cur is None:
            raise ApiError(404, "not_found", "No such knowledge item")
        if not can_curate(user) and not (
            cur["proposed_by"] == user.id and cur["status"] == "draft"
        ):
            raise ApiError(403, "forbidden", "You can only edit your own drafts")
        if cur["status"] == "approved" and not user.is_founder:
            raise ApiError(409, "approved", "Approved knowledge is changed by Bimad only")
        if "tags" in changes and changes["tags"] is not None:
            changes["tags"] = sorted({t.strip().lower() for t in changes["tags"] if t.strip()})
        cols = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(changes))
        await conn.execute(
            f"update knowledge.units set {cols} where id = $1", uid, *changes.values()
        )
        await write_audit(
            conn,
            user.actor(request),
            "knowledge.edited",
            "knowledge_unit",
            uid,
            before={k: str(cur[k]) for k in changes},
            after={k: str(v) for k, v in changes.items()},
        )
        return await _one(conn, uid)


RULES: dict[str, tuple[tuple[str, ...], str, str]] = {
    # action: (allowed from, to, who)
    "submit": (("draft", "rejected"), "submitted", "curator"),
    "send_back": (("submitted",), "draft", "curator"),
    "approve": (("submitted", "draft"), "approved", "founder"),
    "reject": (("submitted", "draft"), "rejected", "founder"),
    "retire": (("approved",), "retired", "founder"),
}


async def _act(
    conn: asyncpg.Connection, uid: UUID, action: str, reason: str | None, user: Any
) -> None:
    allowed, to, who = RULES[action]
    if who == "founder" and not user.is_founder:
        raise ApiError(403, "forbidden", "Only Bimad approves knowledge")
    if who == "curator":
        need_curator(user)
    cur = await conn.fetchrow(
        "select status, proposed_by, title from knowledge.units where id = $1 for update", uid
    )
    if cur is None:
        raise ApiError(404, "not_found", "No such knowledge item")
    if cur["status"] not in allowed:
        raise ApiError(
            409, "wrong_state", f"Can't {action.replace('_', ' ')} an item that is {cur['status']}"
        )
    if action in ("reject", "send_back") and not (reason and reason.strip()):
        raise ApiError(422, "missing", "Please give a reason")
    sets: dict[str, Any] = {
        "status": to,
        "reject_reason": reason if action in ("reject", "send_back") else None,
    }
    if action == "submit":
        sets.update(curated_by=user.id, curated_at=clock.now_wat())
    if action == "approve":
        sets.update(approved_by=user.id, approved_at=clock.now_wat())
    cols = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(sets))
    await conn.execute(f"update knowledge.units set {cols} where id = $1", uid, *sets.values())
    if action == "approve":
        await conn.execute(
            """update knowledge.gaps set status = 'filled', closed_at = now()
                where unit_id = $1 and status = 'open'""",
            uid,
        )
    if cur["proposed_by"] and cur["proposed_by"] != user.id:
        verb = {
            "submit": "was checked and sent to Bimad",
            "send_back": "was sent back",
            "approve": "was approved",
            "reject": "was not approved",
            "retire": "was retired",
        }[action]
        await notify(
            conn,
            cur["proposed_by"],
            f"knowledge.{action}",
            "knowledge_unit",
            uid,
            f"Your knowledge item '{cur['title']}' {verb}",
        )


@router.post("/{uid}/actions", response_model=Unit)
async def act(uid: UUID, body: ActionBody, user: SignedIn, request: Request) -> Unit:
    async with db.transaction() as conn:
        await _act(conn, uid, body.action, body.reason, user)
        await write_audit(
            conn,
            user.actor(request),
            f"knowledge.{body.action}",
            "knowledge_unit",
            uid,
            after={"reason": body.reason},
        )
        return await _one(conn, uid)


@router.post("/batch-approve")
async def batch_approve(body: BatchBody, user: Founder, request: Request) -> dict[str, int]:
    """The Saturday batch: approve every item the curator submitted, in one go."""
    async with db.transaction() as conn:
        n = 0
        for uid in body.ids:
            await _act(conn, uid, "approve", None, user)
            n += 1
        await write_audit(
            conn,
            user.actor(request),
            "knowledge.batch_approved",
            "knowledge_unit",
            None,
            after={"count": n},
        )
    return {"approved": n}


@router.get("/gaps/open", response_model=list[Gap])
async def gaps(user: SignedIn, show: Literal["open", "all"] = "open") -> list[Gap]:
    need_curator(user)
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select g.*, u.full_name as raised_by_name from knowledge.gaps g
                 left join core.users u on u.id = g.raised_by
                where $1 = 'all' or g.status = 'open' order by g.created_at desc limit 200""",
            show,
        )
    return [Gap(**{k: r[k] for k in Gap.model_fields}) for r in rows]


@router.post("/gaps/{gid}/close", response_model=Gap)
async def close_gap(gid: UUID, body: GapClose, user: SignedIn, request: Request) -> Gap:
    need_curator(user)
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """update knowledge.gaps set status = $2, unit_id = coalesce($3, unit_id), note = $4,
                      closed_at = now()
                where id = $1 and status = 'open' returning id""",
            gid,
            body.status,
            body.unit_id,
            body.note,
        )
        if r is None:
            raise ApiError(404, "not_found", "No such open gap")
        await write_audit(
            conn,
            user.actor(request),
            f"gap.{body.status}",
            "knowledge_gap",
            gid,
            after=body.model_dump(mode="json"),
        )
        g = await conn.fetchrow(
            """select g.*, u.full_name as raised_by_name from knowledge.gaps g
                 left join core.users u on u.id = g.raised_by where g.id = $1""",
            gid,
        )
    return Gap(**{k: g[k] for k in Gap.model_fields})
