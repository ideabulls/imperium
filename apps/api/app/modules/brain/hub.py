"""Experience Sharing Hub: staff share experiences, happenings, discussions and
lessons. Posts are visible to all staff at once; the curator turns the useful
ones into knowledge units that Bimad approves."""

from datetime import datetime
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import SignedIn
from app.modules.brain.common import curator_ids, need_curator, notify

router = APIRouter(prefix="/hub", tags=["brain"])

Kind = Literal["experience", "happening", "discussion", "lesson", "question"]


class Comment(BaseModel):
    id: UUID
    author_name: str
    body: str
    created_at: datetime


class Post(BaseModel):
    id: UUID
    kind: str
    title: str
    body: str
    tags: list[str]
    author_id: UUID
    author_name: str
    status: str
    objective_id: UUID | None
    unit_count: int
    comments: list[Comment]
    created_at: datetime


class PostBody(BaseModel):
    kind: Kind = "experience"
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=3, max_length=8000)
    tags: list[str] = Field(default_factory=list, max_length=8)
    objective_id: UUID | None = None


class CommentBody(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class StatusBody(BaseModel):
    status: Literal["open", "curated", "archived"]


async def _posts(conn: asyncpg.Connection, where: str, *args: object) -> list[Post]:
    rows = await conn.fetch(
        f"""select p.*, u.full_name as author_name,
                   (select count(*) from knowledge.units k where k.source_post_id = p.id)
                     as unit_count
              from knowledge.hub_posts p join core.users u on u.id = p.author_id
             where {where} order by p.created_at desc limit 100""",
        *args,
    )
    out = []
    for p in rows:
        cs = await conn.fetch(
            """select c.id, u.full_name as author_name, c.body, c.created_at
                 from knowledge.hub_comments c join core.users u on u.id = c.author_id
                where c.post_id = $1 order by c.created_at""",
            p["id"],
        )
        out.append(
            Post(
                **{k: p[k] for k in Post.model_fields if k != "comments"},
                comments=[Comment(**dict(c)) for c in cs],
            )
        )
    return out


@router.get("", response_model=list[Post])
async def list_posts(
    _: SignedIn, kind: Kind | None = None, q: str | None = None, show: str = "open"
) -> list[Post]:
    where: list[str] = []
    args: list[str] = []
    if show != "all":
        where.append("p.status <> 'archived'")
    if kind:
        args.append(kind)
        where.append(f"p.kind = ${len(args)}")
    if q:
        args.append(f"%{q}%")
        where.append(f"(p.title ilike ${len(args)} or p.body ilike ${len(args)})")
    async with db.connection() as conn:
        return await _posts(conn, " and ".join(where) or "true", *args)


@router.post("", response_model=Post, status_code=201)
async def create_post(body: PostBody, user: SignedIn, request: Request) -> Post:
    tags = sorted({t.strip().lower() for t in body.tags if t.strip()})
    async with db.transaction() as conn:
        pid = await conn.fetchval(
            """insert into knowledge.hub_posts (author_id, kind, title, body, tags, objective_id)
               values ($1, $2, $3, $4, $5, $6) returning id""",
            user.id,
            body.kind,
            body.title.strip(),
            body.body.strip(),
            tags,
            body.objective_id,
        )
        for c in await curator_ids(conn):
            if c != user.id:
                await notify(
                    conn, c, "hub.post", "hub_post", pid, f"{user.full_name} shared: {body.title}"
                )
        await write_audit(
            conn, user.actor(request), "hub.posted", "hub_post", pid, after={"title": body.title}
        )
        return (await _posts(conn, "p.id = $1", pid))[0]


@router.post("/{pid}/comments", response_model=Post, status_code=201)
async def comment(pid: UUID, body: CommentBody, user: SignedIn) -> Post:
    async with db.transaction() as conn:
        author = await conn.fetchval("select author_id from knowledge.hub_posts where id = $1", pid)
        if author is None:
            raise ApiError(404, "not_found", "No such post")
        await conn.execute(
            "insert into knowledge.hub_comments (post_id, author_id, body) values ($1, $2, $3)",
            pid,
            user.id,
            body.body.strip(),
        )
        if author != user.id:
            await notify(
                conn,
                author,
                "hub.comment",
                "hub_post",
                pid,
                f"{user.full_name} replied to your post",
            )
        return (await _posts(conn, "p.id = $1", pid))[0]


@router.post("/{pid}/status", response_model=Post)
async def set_status(pid: UUID, body: StatusBody, user: SignedIn, request: Request) -> Post:
    async with db.transaction() as conn:
        author = await conn.fetchval("select author_id from knowledge.hub_posts where id = $1", pid)
        if author is None:
            raise ApiError(404, "not_found", "No such post")
        if author != user.id:
            need_curator(user)
        await conn.execute(
            "update knowledge.hub_posts set status = $2 where id = $1", pid, body.status
        )
        await write_audit(
            conn, user.actor(request), f"hub.{body.status}", "hub_post", pid, after=None
        )
        return (await _posts(conn, "p.id = $1", pid))[0]
