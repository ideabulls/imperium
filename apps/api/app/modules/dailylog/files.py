"""Daily Log attachments and the monthly archive to Google Drive.

The browser uploads straight to private storage with a signed link (the web
app's proxy can't carry 25 MB), then confirms. Attachments are seen by the
author, Bimad and the archivers (the coordinator and the knowledge curator),
who see the file and its note but never the log text. Each month, between
the 1st and the 10th, an archiver downloads last month's files, puts them in
Google Drive, pastes the folder link here, and Imperium deletes its copy."""

import re
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import structlog
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser, SignedIn
from app.core.storage import get_storage
from app.modules.dailylog.engine import can_write

router = APIRouter(prefix="/daily-log", tags=["daily-log"])

BUCKET = "attachments"
MAX_BYTES = 25 * 1024 * 1024
MAX_FILES = 10
log = structlog.get_logger()


class LogFile(BaseModel):
    id: UUID
    user_id: UUID
    full_name: str
    day: date
    file_name: str
    note: str
    content_type: str | None
    size_bytes: int
    status: str  # pending, stored, archived
    uploaded_at: datetime | None
    archived_at: datetime | None
    drive_link: str | None
    task_id: UUID | None = None


class NewFile(BaseModel):
    file_name: str = Field(min_length=1, max_length=200)
    note: str = Field(min_length=3, max_length=300)
    content_type: str | None = Field(default=None, max_length=200)
    size_bytes: int = Field(ge=1)
    task_id: UUID | None = None  # evidence for this task of the author


class Upload(BaseModel):
    file: LogFile
    upload_url: str


class Link(BaseModel):
    url: str
    archived: bool = False


class ArchiveMonth(BaseModel):
    month: str  # YYYY-MM
    archived: bool
    drive_link: str | None
    archived_at: datetime | None
    archived_by: str | None
    files: list[LogFile]
    total_bytes: int


class ArchiveLink(BaseModel):
    id: UUID
    zip_path: str
    url: str


class ArchiveBody(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    drive_link: str = Field(min_length=12, max_length=1000)


_SELECT = """select f.id, f.user_id, u.full_name, f.day, f.file_name, f.note, f.content_type,
                    f.size_bytes, f.status, f.uploaded_at, f.archived_at, f.task_id,
                    a.drive_link
               from work.daily_log_files f join core.users u on u.id = f.user_id
               left join work.file_archives a on a.id = f.archive_id"""


def is_archiver(user: CurrentUser) -> bool:
    return user.is_founder or user.is_coordinator or user.is_knowledge_curator


def _safe(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file"
    return base[-120:]


def _month(s: str) -> date:
    try:
        d = date.fromisoformat(s + "-01")
    except ValueError as e:
        raise ApiError(422, "invalid_month", "Month must look like 2027-01") from e
    return d


def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def last_month(today: date) -> date:
    return (today.replace(day=1) - timedelta(days=1)).replace(day=1)


async def files_for(
    conn: asyncpg.Connection, user_id: UUID, day: date, pending: bool = False
) -> list[LogFile]:
    """A log's files; with pending, also uploads not yet confirmed (shown to
    the author so a failed upload can be retried or removed)."""
    rows = await conn.fetch(
        _SELECT + " where f.user_id = $1 and f.day = $2 and ($3 or f.status <> 'pending')"
        " order by f.created_at",
        user_id,
        day,
        pending,
    )
    return [LogFile(**dict(r)) for r in rows]


@router.get("/task/{task_id}/files", response_model=list[LogFile])
async def task_files(task_id: UUID, user: SignedIn) -> list[LogFile]:
    """Evidence for one task, for Bimad and the people who added it."""
    async with db.connection() as conn:
        rows = await conn.fetch(
            _SELECT
            + """ where f.task_id = $1 and (f.user_id = $2 or ($3 and f.status <> 'pending'))
                order by f.created_at""",
            task_id,
            user.id,
            user.is_founder,
        )
    return [LogFile(**dict(r)) for r in rows]


@router.get("/{day}/files", response_model=list[LogFile])
async def list_files(day: date, user: SignedIn, user_id: UUID | None = None) -> list[LogFile]:
    who = user_id or user.id
    if who != user.id and not user.is_founder:
        raise ApiError(404, "not_found", "No such log")
    async with db.connection() as conn:
        return await files_for(conn, who, day)


@router.post("/{day}/files", response_model=Upload, status_code=201)
async def start_upload(day: date, body: NewFile, user: SignedIn) -> Upload:
    if user.is_founder:
        raise ApiError(403, "forbidden", "Daily Logs are written by staff")
    if body.size_bytes > MAX_BYTES:
        raise ApiError(
            413, "too_large", "Files can be up to 25 MB. Share bigger files as a Drive link."
        )
    now = clock.now_wat()
    async with db.transaction() as conn:
        if body.task_id:  # evidence can be added on any day, whether or not a log is due
            if day != now.date():
                raise ApiError(422, "not_today", "Evidence for a task is added with today's date")
            if not await conn.fetchval(
                "select 1 from work.tasks where id = $1 and owner_id = $2", body.task_id, user.id
            ):
                raise ApiError(404, "not_found", "No such task")
        else:
            ok, why = await can_write(conn, user.id, day, now)
            if not ok:
                raise ApiError(409, "closed", why)
        await conn.execute(
            """delete from work.daily_log_files
                where user_id = $1 and status = 'pending'
                  and created_at < now() - interval '1 day'""",
            user.id,
        )
        n = await conn.fetchval(
            "select count(*) from work.daily_log_files where user_id = $1 and day = $2",
            user.id,
            day,
        )
        if n >= MAX_FILES:
            raise ApiError(409, "too_many", f"Up to {MAX_FILES} files per Daily Log")
        fid = uuid4()
        path = f"daily-logs/{day:%Y-%m}/{user.id}/{fid}/{_safe(body.file_name)}"
        await conn.execute(
            """insert into work.daily_log_files (id, user_id, day, file_name, note, content_type,
                   size_bytes, storage_path, task_id)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
            fid,
            user.id,
            day,
            body.file_name.strip(),
            body.note.strip(),
            body.content_type,
            body.size_bytes,
            path,
            body.task_id,
        )
        url = await get_storage().upload_url(BUCKET, path)
        r = await conn.fetchrow(_SELECT + " where f.id = $1", fid)
    return Upload(file=LogFile(**dict(r)), upload_url=url)


@router.post("/files/{file_id}/confirm", response_model=LogFile)
async def confirm_upload(file_id: UUID, user: SignedIn) -> LogFile:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            "select * from work.daily_log_files where id = $1 for update", file_id
        )
        if r is None or r["user_id"] != user.id:
            raise ApiError(404, "not_found", "No such file")
        if r["status"] != "pending":
            raise ApiError(409, "done", "This file is already uploaded")
        size = await get_storage().size(BUCKET, r["storage_path"])
        if size is None:
            log.warning("dailylog.confirm_missing", file_id=str(file_id))
            raise ApiError(
                409,
                "not_uploaded",
                "Imperium could not find the uploaded file in storage yet. "
                "Press Retry in a moment, or remove it and upload again.",
            )
        if size > MAX_BYTES:
            await get_storage().delete(BUCKET, [r["storage_path"]])
            await conn.execute("delete from work.daily_log_files where id = $1", file_id)
            raise ApiError(413, "too_large", "Files can be up to 25 MB")
        await conn.execute(
            """update work.daily_log_files set status = 'stored', uploaded_at = now(),
                      size_bytes = greatest($2, 1) where id = $1""",
            file_id,
            size,
        )
        row = await conn.fetchrow(_SELECT + " where f.id = $1", file_id)
    return LogFile(**dict(row))


@router.delete("/files/{file_id}", status_code=204)
async def remove_file(file_id: UUID, user: SignedIn) -> None:
    now = clock.now_wat()
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            "select * from work.daily_log_files where id = $1 for update", file_id
        )
        if r is None or r["user_id"] != user.id:
            raise ApiError(404, "not_found", "No such file")
        if r["status"] == "archived":
            raise ApiError(409, "archived", "Archived files stay in Google Drive")
        ok, why = await can_write(conn, user.id, r["day"], now)
        if not ok and not (r["task_id"] and r["day"] == now.date()):
            raise ApiError(409, "closed", why)
        await get_storage().delete(BUCKET, [r["storage_path"]])
        await conn.execute("delete from work.daily_log_files where id = $1", file_id)


@router.get("/files/{file_id}/download", response_model=Link)
async def download(file_id: UUID, user: SignedIn) -> Link:
    async with db.connection() as conn:
        r = await conn.fetchrow(
            _SELECT.replace("select f.id,", "select f.storage_path, f.id,") + " where f.id = $1",
            file_id,
        )
    if r is None or not (r["user_id"] == user.id or is_archiver(user)):
        raise ApiError(404, "not_found", "No such file")
    if r["status"] == "archived":
        return Link(url=r["drive_link"], archived=True)
    if r["status"] != "stored":
        raise ApiError(409, "not_uploaded", "This file has not finished uploading")
    return Link(url=await get_storage().download_url(BUCKET, r["storage_path"], r["file_name"]))


# Monthly archive -------------------------------------------------------------


def _archiver(user: CurrentUser) -> None:
    if not is_archiver(user):
        raise ApiError(
            403, "forbidden", "Only Bimad, the coordinator and the curator archive files"
        )


@router.get("/archive/month", response_model=ArchiveMonth)
async def archive_month(user: SignedIn, month: str | None = Query(default=None)) -> ArchiveMonth:
    _archiver(user)
    start = _month(month) if month else last_month(clock.now_wat().date())
    end = _next_month(start)
    async with db.connection() as conn:
        a = await conn.fetchrow(
            """select a.drive_link, a.archived_at, u.full_name from work.file_archives a
                 join core.users u on u.id = a.archived_by where a.month = $1""",
            start,
        )
        rows = await conn.fetch(
            _SELECT
            + """ where f.day >= $1 and f.day < $2 and f.status in ('stored', 'archived')
                          order by f.day, u.full_name, f.created_at""",
            start,
            end,
        )
    files = [LogFile(**dict(r)) for r in rows]
    return ArchiveMonth(
        month=f"{start:%Y-%m}",
        archived=a is not None,
        drive_link=a["drive_link"] if a else None,
        archived_at=a["archived_at"] if a else None,
        archived_by=a["full_name"] if a else None,
        files=files,
        total_bytes=sum(f.size_bytes for f in files if f.status == "stored"),
    )


@router.post("/archive/links", response_model=list[ArchiveLink])
async def archive_links(body: dict[str, Any], user: SignedIn) -> list[ArchiveLink]:
    """Signed download links for every stored file of the month, with the path
    each file takes inside the zip (person/date/file)."""
    _archiver(user)
    start = _month(str(body.get("month", "")))
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select f.id, f.storage_path, f.file_name, f.day, u.full_name
                 from work.daily_log_files f join core.users u on u.id = f.user_id
                where f.day >= $1 and f.day < $2 and f.status = 'stored'
                order by u.full_name, f.day, f.created_at""",
            start,
            _next_month(start),
        )
    out: list[ArchiveLink] = []
    seen: set[str] = set()
    for r in rows:
        zp = f"{_safe(r['full_name'])}/{r['day']:%Y-%m-%d}/{_safe(r['file_name'])}"
        if zp in seen:
            zp = zp.rsplit("/", 1)[0] + f"/{str(r['id'])[:8]}_{_safe(r['file_name'])}"
        seen.add(zp)
        out.append(
            ArchiveLink(
                id=r["id"],
                zip_path=zp,
                url=await get_storage().download_url(BUCKET, r["storage_path"], r["file_name"]),
            )
        )
    return out


@router.post("/archive", response_model=ArchiveMonth)
async def archive(body: ArchiveBody, user: SignedIn, request: Request) -> ArchiveMonth:
    """The archiver confirms last month's files are in Google Drive. Imperium
    keeps each file's name, note and the Drive link, and deletes its copy.
    Deleting cannot be undone."""
    _archiver(user)
    link = body.drive_link.strip()
    if not link.startswith("https://drive.google.com/"):
        raise ApiError(422, "invalid_link", "Paste the Google Drive folder link (drive.google.com)")
    start = _month(body.month)
    if start >= clock.now_wat().date().replace(day=1):
        raise ApiError(409, "too_soon", "Only past months can be archived")
    async with db.transaction() as conn:
        if await conn.fetchval("select 1 from work.file_archives where month = $1", start):
            raise ApiError(409, "already_archived", "That month is already archived")
        rows = await conn.fetch(
            """select id, storage_path, size_bytes from work.daily_log_files
                where day >= $1 and day < $2 and status = 'stored' for update""",
            start,
            _next_month(start),
        )
        aid = await conn.fetchval(
            """insert into work.file_archives (month, drive_link, files, bytes, archived_by)
               values ($1, $2, $3, $4, $5) returning id""",
            start,
            link,
            len(rows),
            sum(r["size_bytes"] for r in rows),
            user.id,
        )
        await conn.execute(
            """update work.daily_log_files set status = 'archived', archive_id = $2,
                      archived_at = now() where id = any($1)""",
            [r["id"] for r in rows],
            aid,
        )
        await conn.execute(
            """delete from work.daily_log_files
                where day >= $1 and day < $2 and status = 'pending'""",
            start,
            _next_month(start),
        )
        await get_storage().delete(BUCKET, [r["storage_path"] for r in rows])
        await write_audit(
            conn,
            user.actor(request),
            "files.archived",
            "file_archive",
            aid,
            after={"month": body.month, "files": len(rows), "drive_link": link},
        )
        if not user.is_founder:
            founder = await conn.fetchval(
                "select id from core.users where role = 'founder' and status = 'active' limit 1"
            )
            if founder:
                await conn.execute(
                    """insert into core.notifications (recipient_id, kind, record_type, record_id,
                           title)
                       values ($1, 'files.archived', 'file_archive', $2, $3)""",
                    founder,
                    aid,
                    f"{user.full_name} archived {len(rows)} Daily Log files for {start:%B %Y}",
                )
    return await archive_month(user, body.month)


async def archive_reminders(conn: asyncpg.Connection, today: date) -> int:
    """1st to 10th of the month: Bimad from the 1st, the coordinator from the
    5th, the curator from the 8th, until last month is archived."""
    if today.day > 10:
        return 0
    month = last_month(today)
    if await conn.fetchval("select 1 from work.file_archives where month = $1", month):
        return 0
    stored = await conn.fetchval(
        """select count(*) from work.daily_log_files
            where day >= $1 and day < $2 and status = 'stored'""",
        month,
        _next_month(month),
    )
    if not stored:
        return 0
    who = await conn.fetch(
        """select id from core.users where status = 'active' and (
             role = 'founder'
             or ($1 >= 5 and is_coordinator)
             or ($1 >= 8 and is_knowledge_curator))""",
        today.day,
    )
    n = 0
    for w in who:
        done = await conn.fetchval(
            """select 1 from core.notifications where recipient_id = $1
                and kind = 'files.archive_reminder'
                and (created_at at time zone 'Africa/Lagos')::date = $2""",
            w["id"],
            today,
        )
        if done:
            continue
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, title)
               values ($1, 'files.archive_reminder', 'file_archive', $2)""",
            w["id"],
            f"Please archive {stored} Daily Log file{'s' if stored != 1 else ''} from "
            f"{month:%B %Y} to Google Drive by the 10th (Daily Logs > Archive).",
        )
        n += 1
    return n
