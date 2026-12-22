"""Company Context (built on the Experience Sharing Hub): anyone shares
context, happenings, experiences, ideas and concerns at any time, with no
schedule. Every post reaches Bimad. The author chooses who else sees it:
the whole company, or only Bimad. Imperium reads new posts in the 10:30
analysis. The curator turns useful company-wide posts into knowledge units
that Bimad approves.

A 'profile_update' post is a correction to the author's own job profile
(a missing responsibility, a wrong detail, more about their actual work).
It is always shared with Bimad only and waits for Bimad to approve or
decline it. Approving does not change the profile by itself: Bimad edits
the profile, then marks the correction approved."""

import re
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

import asyncpg
import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser, Founder, SignedIn
from app.core.storage import get_storage
from app.modules.brain.common import curator_ids, founder_id, need_curator, notify
from app.modules.brain.knowledge import query_words

router = APIRouter(prefix="/hub", tags=["brain"])
log = structlog.get_logger()

Kind = Literal[
    "context",
    "happening",
    "experience",
    "idea",
    "concern",
    "discussion",
    "lesson",
    "question",
    "profile_update",
    "strategic_input",
]
Visibility = Literal["everyone", "bimad"]

BUCKET = "attachments"
MAX_BYTES = 25 * 1024 * 1024
MAX_FILES = 10


class Comment(BaseModel):
    id: UUID
    author_name: str
    body: str
    created_at: datetime


class PostFile(BaseModel):
    id: UUID
    file_name: str
    note: str | None
    content_type: str | None
    size_bytes: int
    status: str  # pending, stored


class Post(BaseModel):
    id: UUID
    kind: str
    title: str
    body: str
    tags: list[str]
    author_id: UUID
    author_name: str
    status: str
    visibility: str
    objective_id: UUID | None
    unit_count: int
    comments: list[Comment]
    files: list[PostFile]
    review_status: str | None  # profile updates only: pending, approved, declined
    review_note: str | None
    reviewed_at: datetime | None
    created_at: datetime


class PostBody(BaseModel):
    kind: Kind = "context"
    title: str | None = Field(default=None, max_length=200)
    body: str = Field(min_length=3, max_length=8000)
    tags: list[str] = Field(default_factory=list, max_length=8)
    visibility: Visibility = "everyone"
    objective_id: UUID | None = None


class ReviewBody(BaseModel):
    decision: Literal["approved", "declined"]
    note: str | None = Field(default=None, max_length=1000)


class CommentBody(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class StatusBody(BaseModel):
    status: Literal["open", "curated", "archived"]


class NewFile(BaseModel):
    file_name: str = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=300)
    content_type: str | None = Field(default=None, max_length=200)
    size_bytes: int = Field(ge=1)


class Upload(BaseModel):
    file: PostFile
    upload_url: str


class Link(BaseModel):
    url: str


def _title(body: PostBody) -> str:
    t = (body.title or "").strip()
    if len(t) >= 3:
        return t
    first = body.body.strip().splitlines()[0].strip()
    return first if len(first) <= 80 else first[:77].rstrip() + "…"


def _safe(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file"
    return base[-120:]


def _seen_by(user: CurrentUser) -> str:
    """Who sees a post: everyone for company-wide posts; the author and Bimad
    for posts shared only with Bimad. $1 is always the viewer's id."""
    if user.is_founder:
        return "$1::uuid is not null"
    return "(p.visibility = 'everyone' or p.author_id = $1)"


async def _posts(
    conn: asyncpg.Connection, user: CurrentUser, where: str, *args: object
) -> list[Post]:
    """Posts the user may see; `where` may use $2 onwards for args."""
    rows = await conn.fetch(
        f"""select p.*, u.full_name as author_name,
                   (select count(*) from knowledge.units k where k.source_post_id = p.id)
                     as unit_count
              from knowledge.hub_posts p join core.users u on u.id = p.author_id
             where {_seen_by(user)} and {where} order by p.created_at desc limit 100""",
        user.id,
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
        fs = await conn.fetch(
            """select id, file_name, note, content_type, size_bytes, status
                 from knowledge.hub_files where post_id = $1
                  and (status = 'stored' or author_id = $2) order by created_at""",
            p["id"],
            user.id,
        )
        out.append(
            Post(
                **{k: p[k] for k in Post.model_fields if k not in ("comments", "files")},
                comments=[Comment(**dict(c)) for c in cs],
                files=[PostFile(**dict(f)) for f in fs],
            )
        )
    return out


async def find_posts(
    conn: asyncpg.Connection, question: str, private: bool, limit: int = 8
) -> list[asyncpg.Record]:
    """Shared posts whose own words or replies match, however old. Posts shared only
    with Bimad come back only if `private`; profile corrections never do."""
    words = query_words(question)
    if not words:
        return []
    rows: list[asyncpg.Record] = await conn.fetch(
        """with tq as (select to_tsquery('english', $1) as q),
                m as (select p.*, c.replies, c.last_reply,
                             p.search || to_tsvector('english', coalesce(c.replies, '')) as doc
                        from knowledge.hub_posts p
                        left join lateral (
                          select string_agg(x.full_name || ': ' || h.body, E'\n'
                                            order by h.created_at) as replies,
                                 max(h.created_at) as last_reply
                            from knowledge.hub_comments h join core.users x on x.id = h.author_id
                           where h.post_id = p.id) c on true
                       where p.status <> 'archived' and p.kind <> 'profile_update'
                         and ($2 or p.visibility = 'everyone'))
           select m.id, m.kind, m.title, left(m.body, 4000) as body,
                  left(m.replies, 2000) as replies,
                  m.visibility = 'bimad' as only_bimad, m.created_at, u.full_name as person,
                  greatest(m.updated_at, m.last_reply) as changed_at,
                  (select string_agg(f.file_name || coalesce(': ' || f.note, ''), '; ')
                     from knowledge.hub_files f
                    where f.post_id = m.id and f.status = 'stored') as files
             from m join core.users u on u.id = m.author_id, tq
            where m.doc @@ tq.q order by ts_rank(m.doc, tq.q) desc, m.created_at desc limit $3""",
        " | ".join(words),
        private,
        limit,
    )
    return rows


async def _one(conn: asyncpg.Connection, pid: UUID, user: CurrentUser) -> Post:
    rows = await _posts(conn, user, "p.id = $2", pid)
    if not rows:
        raise ApiError(404, "not_found", "No such post")
    return rows[0]


@router.get("", response_model=list[Post])
async def list_posts(
    user: SignedIn,
    kind: Kind | None = None,
    q: str | None = None,
    show: str = "open",
    visibility: Visibility | None = None,
) -> list[Post]:
    where: list[str] = ["true"]
    args: list[object] = []
    if show != "all":
        where.append("p.status <> 'archived'")
    if kind:
        args.append(kind)
        where.append(f"p.kind = ${len(args) + 1}")
    if visibility:
        args.append(visibility)
        where.append(f"p.visibility = ${len(args) + 1}")
    if q:
        args.append(f"%{q}%")
        n = len(args) + 1
        where.append(f"(p.title ilike ${n} or p.body ilike ${n})")
    async with db.connection() as conn:
        return await _posts(conn, user, " and ".join(where), *args)


@router.get("/{pid}", response_model=Post)
async def get_post(pid: UUID, user: SignedIn) -> Post:
    async with db.connection() as conn:
        return await _one(conn, pid, user)


@router.post("", response_model=Post, status_code=201)
async def create_post(body: PostBody, user: SignedIn, request: Request) -> Post:
    tags = sorted({t.strip().lower().lstrip("#") for t in body.tags if t.strip()})
    title = _title(body)
    profile_update = body.kind == "profile_update"
    if profile_update and user.is_founder:
        raise ApiError(422, "invalid", "Bimad edits profiles directly on the People screen")
    if body.kind == "strategic_input" and not user.is_founder:
        raise ApiError(422, "invalid", "Strategic inputs are Bimad's own notes")
    visibility = (
        "bimad"
        if profile_update or body.kind == "strategic_input"
        else "everyone"
        if user.is_founder
        else body.visibility
    )
    private = visibility == "bimad"
    async with db.transaction() as conn:
        pid = await conn.fetchval(
            """insert into knowledge.hub_posts
                   (author_id, kind, title, body, tags, objective_id, visibility, review_status)
               values ($1, $2, $3, $4, $5, $6, $7, $8) returning id""",
            user.id,
            body.kind,
            title,
            body.body.strip(),
            tags,
            body.objective_id,
            visibility,
            "pending" if profile_update else None,
        )
        founder = await founder_id(conn)
        if founder and founder != user.id:
            await notify(
                conn,
                founder,
                "hub.post",
                "hub_post",
                pid,
                f"{user.full_name} sent a profile correction for your approval: {title}"
                if profile_update
                else f"{user.full_name} shared "
                f"{'with you only' if private else 'with everyone'}: {title}",
            )
        if not private:
            for c in await curator_ids(conn):
                if c != user.id:
                    await notify(
                        conn, c, "hub.post", "hub_post", pid, f"{user.full_name} shared: {title}"
                    )
        await write_audit(
            conn,
            user.actor(request),
            "hub.posted",
            "hub_post",
            pid,
            after={"title": title, "visibility": visibility},
        )
        return await _one(conn, pid, user)


@router.post("/{pid}/comments", response_model=Post, status_code=201)
async def comment(pid: UUID, body: CommentBody, user: SignedIn) -> Post:
    async with db.transaction() as conn:
        post = await _one(conn, pid, user)
        await conn.execute(
            "insert into knowledge.hub_comments (post_id, author_id, body) values ($1, $2, $3)",
            pid,
            user.id,
            body.body.strip(),
        )
        if post.author_id != user.id:
            await notify(
                conn,
                post.author_id,
                "hub.comment",
                "hub_post",
                pid,
                f"{user.full_name} replied to your post",
            )
        elif post.visibility == "bimad":
            await notify(
                conn,
                await founder_id(conn),
                "hub.comment",
                "hub_post",
                pid,
                f"{user.full_name} added to a post shared with you",
            )
        return await _one(conn, pid, user)


@router.post("/{pid}/status", response_model=Post)
async def set_status(pid: UUID, body: StatusBody, user: SignedIn, request: Request) -> Post:
    async with db.transaction() as conn:
        post = await _one(conn, pid, user)
        if post.author_id != user.id:
            need_curator(user)
        await conn.execute(
            "update knowledge.hub_posts set status = $2 where id = $1", pid, body.status
        )
        await write_audit(
            conn, user.actor(request), f"hub.{body.status}", "hub_post", pid, after=None
        )
        return await _one(conn, pid, user)


@router.post("/{pid}/review", response_model=Post)
async def review(pid: UUID, body: ReviewBody, user: Founder, request: Request) -> Post:
    """Bimad approves or declines a profile correction; the author is told."""
    async with db.transaction() as conn:
        post = await _one(conn, pid, user)
        if post.kind != "profile_update":
            raise ApiError(409, "not_reviewable", "Only profile corrections are reviewed")
        if post.review_status != "pending":
            raise ApiError(409, "already_reviewed", "This correction was already reviewed")
        note = (body.note or "").strip() or None
        await conn.execute(
            """update knowledge.hub_posts set review_status = $2, review_note = $3,
                      reviewed_by = $4, reviewed_at = now() where id = $1""",
            pid,
            body.decision,
            note,
            user.id,
        )
        await notify(
            conn,
            post.author_id,
            "hub.review",
            "hub_post",
            pid,
            f"Bimad {body.decision} your profile correction: {post.title}",
        )
        await write_audit(
            conn,
            user.actor(request),
            f"profile_update.{body.decision}",
            "hub_post",
            pid,
            before={"review_status": "pending"},
            after={"review_status": body.decision, "note": note},
        )
        return await _one(conn, pid, user)


# Files -----------------------------------------------------------------------


@router.post("/{pid}/files", response_model=Upload, status_code=201)
async def start_upload(pid: UUID, body: NewFile, user: SignedIn) -> Upload:
    if body.size_bytes > MAX_BYTES:
        raise ApiError(
            413, "too_large", "Files can be up to 25 MB. Share bigger files as a Drive link."
        )
    async with db.transaction() as conn:
        author = await conn.fetchval("select author_id from knowledge.hub_posts where id = $1", pid)
        if author != user.id:
            raise ApiError(404, "not_found", "Only the author can add files to a post")
        await conn.execute(
            """delete from knowledge.hub_files where author_id = $1 and status = 'pending'
                  and created_at < now() - interval '1 day'""",
            user.id,
        )
        n = await conn.fetchval("select count(*) from knowledge.hub_files where post_id = $1", pid)
        if n >= MAX_FILES:
            raise ApiError(409, "too_many", f"Up to {MAX_FILES} files per post")
        fid = uuid4()
        path = f"context/{pid}/{fid}/{_safe(body.file_name)}"
        await conn.execute(
            """insert into knowledge.hub_files (id, post_id, author_id, file_name, note,
                   content_type, size_bytes, storage_path)
               values ($1, $2, $3, $4, $5, $6, $7, $8)""",
            fid,
            pid,
            user.id,
            body.file_name.strip(),
            (body.note or "").strip() or None,
            body.content_type,
            body.size_bytes,
            path,
        )
        url = await get_storage().upload_url(BUCKET, path)
        r = await conn.fetchrow(
            """select id, file_name, note, content_type, size_bytes, status
                 from knowledge.hub_files where id = $1""",
            fid,
        )
    return Upload(file=PostFile(**dict(r)), upload_url=url)


@router.post("/files/{file_id}/confirm", response_model=PostFile)
async def confirm_upload(file_id: UUID, user: SignedIn) -> PostFile:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            "select * from knowledge.hub_files where id = $1 for update", file_id
        )
        if r is None or r["author_id"] != user.id:
            raise ApiError(404, "not_found", "No such file")
        if r["status"] == "pending":
            size = await get_storage().size(BUCKET, r["storage_path"])
            if size is None:
                log.warning("hub.confirm_missing", file_id=str(file_id))
                raise ApiError(
                    409,
                    "not_uploaded",
                    "Imperium could not find the uploaded file yet. Press Retry in a moment, "
                    "or remove it and upload again.",
                )
            if size > MAX_BYTES:
                await get_storage().delete(BUCKET, [r["storage_path"]])
                await conn.execute("delete from knowledge.hub_files where id = $1", file_id)
                raise ApiError(413, "too_large", "Files can be up to 25 MB")
            await conn.execute(
                """update knowledge.hub_files set status = 'stored', uploaded_at = now(),
                          size_bytes = greatest($2, 1) where id = $1""",
                file_id,
                size,
            )
        row = await conn.fetchrow(
            """select id, file_name, note, content_type, size_bytes, status
                 from knowledge.hub_files where id = $1""",
            file_id,
        )
    return PostFile(**dict(row))


@router.delete("/files/{file_id}", status_code=204)
async def remove_file(file_id: UUID, user: SignedIn) -> None:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            "select * from knowledge.hub_files where id = $1 for update", file_id
        )
        if r is None or r["author_id"] != user.id:
            raise ApiError(404, "not_found", "No such file")
        await get_storage().delete(BUCKET, [r["storage_path"]])
        await conn.execute("delete from knowledge.hub_files where id = $1", file_id)


@router.get("/files/{file_id}/download", response_model=Link)
async def download(file_id: UUID, user: SignedIn) -> Link:
    async with db.connection() as conn:
        r = await conn.fetchrow(
            """select post_id, storage_path, file_name, status
                 from knowledge.hub_files where id = $1""",
            file_id,
        )
        if r is None:
            raise ApiError(404, "not_found", "No such file")
        await _one(conn, r["post_id"], user)  # same people who see the post
    if r["status"] != "stored":
        raise ApiError(409, "not_uploaded", "This file has not finished uploading")
    return Link(url=await get_storage().download_url(BUCKET, r["storage_path"], r["file_name"]))
