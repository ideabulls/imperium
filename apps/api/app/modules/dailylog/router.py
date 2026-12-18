"""Daily Log screens. Staff write and read their own logs; only Bimad sees
everyone's. Other staff, the coordinator and the curator included, never
see a log."""

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn
from app.modules.dailylog.engine import (
    DUE,
    can_write,
    is_nothing,
    previous_working_day,
    record_outcome,
)
from app.modules.dailylog.files import LogFile, files_for

router = APIRouter(prefix="/daily-log", tags=["daily-log"])


class Log(BaseModel):
    id: UUID
    user_id: UUID
    full_name: str
    day: date
    status: str  # on_time, late, missed
    did: str | None
    blocked: str | None
    need: str | None
    learned: str | None
    notes: str | None
    task_ids: list[UUID]
    submitted_at: datetime | None
    blocker_status: str
    outcomes: list[dict[str, Any]]
    founder_reply: str | None
    founder_reply_at: datetime | None
    sent_to_curator_at: datetime | None
    editable: bool = False
    files: list[LogFile] = []


class TaskChoice(BaseModel):
    id: UUID
    number: int
    title: str


class Slot(BaseModel):
    day: date
    needed: bool
    reason: str | None = None
    editable: bool = False
    log: Log | None = None
    files: list[LogFile] = []  # attachments, also before the log is saved


class MyToday(BaseModel):
    today: Slot
    previous: Slot | None  # the last working day, when its log is missing or still editable
    opens: str = "15:00"
    due: str = "18:00"
    tasks: list[TaskChoice]


class LogBody(BaseModel):
    did: str = Field(min_length=1, max_length=4000)
    blocked: str = Field(min_length=1, max_length=4000)
    need: str | None = Field(default=None, max_length=4000)
    learned: str = Field(min_length=1, max_length=4000)
    notes: str | None = Field(default=None, max_length=8000)
    task_ids: list[UUID] = Field(default_factory=list, max_length=30)


class ReplyBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class OverviewRow(BaseModel):
    user_id: UUID
    full_name: str
    working: bool
    log_id: UUID | None
    status: str  # on_time, late, missed, pending, not_working
    blocker_status: str | None
    week_on_time: int
    week_late: int
    week_missed: int


_SELECT = """select l.id, l.user_id, u.full_name, l.day, l.status::text as status, l.did,
                    l.blocked, l.need, l.learned, l.notes, l.task_ids, l.submitted_at,
                    l.blocker_status::text as blocker_status, l.outcomes, l.founder_reply,
                    l.founder_reply_at, l.sent_to_curator_at
               from work.daily_logs l join core.users u on u.id = l.user_id"""


def _log(r: asyncpg.Record, editable: bool = False) -> Log:
    return Log(**dict(r), editable=editable)


async def _with_files(conn: asyncpg.Connection, logs: list[Log]) -> list[Log]:
    for lg in logs:
        lg.files = await files_for(conn, lg.user_id, lg.day)
    return logs


async def _slot(conn: asyncpg.Connection, user_id: UUID, day: date, now: datetime) -> Slot:
    working = await conn.fetchval("select core.is_working_day($1, $2)", day, user_id)
    if not working:
        return Slot(day=day, needed=False, reason="Not a working day for you.")
    ok, why = await can_write(conn, user_id, day, now)
    r = await conn.fetchrow(_SELECT + " where l.user_id = $1 and l.day = $2", user_id, day)
    log = (await _with_files(conn, [_log(r, ok)]))[0] if r else None
    return Slot(
        day=day,
        needed=True,
        editable=ok,
        reason=None if ok else why,
        log=log,
        files=await files_for(conn, user_id, day, pending=True),
    )


@router.get("/today", response_model=MyToday)
async def my_today(user: SignedIn) -> MyToday:
    if user.is_founder:
        raise ApiError(404, "not_found", "Daily Logs are written by staff")
    now = clock.now_wat()
    async with db.transaction() as conn:
        today = await _slot(conn, user.id, now.date(), now)
        prev_day = await previous_working_day(conn, user.id, now.date())
        prev = None
        if prev_day is not None:
            s = await _slot(conn, user.id, prev_day, now)
            if s.editable:
                prev = s
        tasks = await conn.fetch(
            """select id, number, title from work.tasks
                where owner_id = $1 and state in ('assigned', 'acknowledged', 'in_progress',
                                                  'blocked', 'pushed_back', 'done')
                order by due_on nulls last, number""",
            user.id,
        )
    return MyToday(today=today, previous=prev, tasks=[TaskChoice(**dict(t)) for t in tasks])


@router.put("/{day}", response_model=Log)
async def write_log(day: date, body: LogBody, user: SignedIn, request: Request) -> Log:
    if user.is_founder:
        raise ApiError(403, "forbidden", "Daily Logs are written by staff")
    now = clock.now_wat()
    async with db.transaction() as conn:
        ok, why = await can_write(conn, user.id, day, now)
        if not ok:
            raise ApiError(409, "closed", why)
        if body.task_ids:
            mine = await conn.fetchval(
                "select count(*) from work.tasks where id = any($1) and owner_id = $2",
                body.task_ids,
                user.id,
            )
            if mine != len(set(body.task_ids)):
                raise ApiError(422, "invalid_task", "You can only link your own tasks")
        on_time = day == now.date() and now.time() <= DUE
        status = "on_time" if on_time else "late"
        has_blocker = not is_nothing(body.blocked)
        old = await conn.fetchrow(
            "select id, status::text as status, blocker_status::text as b from work.daily_logs "
            "where user_id = $1 and day = $2 for update",
            user.id,
            day,
        )
        if old is not None and old["status"] in ("on_time", "late"):
            status = old["status"]  # an edit keeps the time it was first written
        blocker = "open" if has_blocker else "none"
        if old is not None and has_blocker and old["b"] in ("picked_up", "cleared"):
            blocker = old["b"]
        clean = {
            k: (v.strip() or None) if isinstance(v, str) else v
            for k, v in body.model_dump().items()
        }
        r = await conn.fetchrow(
            """insert into work.daily_logs (user_id, day, status, did, blocked, need, learned,
                   notes, task_ids, submitted_at, blocker_status)
               values ($1, $2, $3::work.daily_log_status, $4, $5, $6, $7, $8, $9, now(),
                       $10::work.blocker_status)
               on conflict (user_id, day) do update set
                 status = excluded.status, did = excluded.did, blocked = excluded.blocked,
                 need = excluded.need, learned = excluded.learned, notes = excluded.notes,
                 task_ids = excluded.task_ids, blocker_status = excluded.blocker_status,
                 submitted_at = coalesce(work.daily_logs.submitted_at, now())
               returning id""",
            user.id,
            day,
            status,
            clean["did"],
            clean["blocked"],
            clean["need"],
            clean["learned"],
            clean["notes"],
            body.task_ids,
            blocker,
        )
        if old is None or old["status"] == "missed":
            await write_audit(
                conn,
                user.actor(request),
                "dailylog.submitted",
                "daily_log",
                r["id"],
                after={"day": day.isoformat(), "status": status},
            )
        row = await conn.fetchrow(_SELECT + " where l.id = $1", r["id"])
        out = (await _with_files(conn, [_log(row, True)]))[0]
    return out


@router.get("/mine", response_model=list[Log])
async def mine(user: SignedIn, limit: int = Query(default=30, ge=1, le=200)) -> list[Log]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            _SELECT + " where l.user_id = $1 order by l.day desc limit $2", user.id, limit
        )
        return await _with_files(conn, [_log(r) for r in rows])


async def _load_for(conn: asyncpg.Connection, log_id: UUID, user: Any) -> asyncpg.Record:
    r = await conn.fetchrow(_SELECT + " where l.id = $1", log_id)
    if r is None or not (user.is_founder or r["user_id"] == user.id):
        raise ApiError(404, "not_found", "No such Daily Log")
    return r


@router.post("/{log_id}/clear", response_model=Log)
async def clear_blocker(log_id: UUID, user: SignedIn) -> Log:
    """The author (or Bimad) says the blocker is no longer a problem."""
    async with db.transaction() as conn:
        r = await _load_for(conn, log_id, user)
        if r["blocker_status"] not in ("open", "picked_up"):
            raise ApiError(409, "no_blocker", "There is no open blocker on this log")
        await conn.execute(
            "update work.daily_logs set blocker_status = 'cleared' where id = $1", log_id
        )
        await record_outcome(
            conn, log_id, "cleared", f"Blocker cleared by {user.full_name}", picked_up=False
        )
        row = await conn.fetchrow(_SELECT + " where l.id = $1", log_id)
        return (await _with_files(conn, [_log(row)]))[0]


# Bimad ---------------------------------------------------------------------


@router.get("/overview", response_model=list[OverviewRow])
async def overview(_: Founder, day: date | None = None) -> list[OverviewRow]:
    d = day or clock.now_wat().date()
    start = d - timedelta(days=d.weekday())
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select u.id as user_id, u.full_name, core.is_working_day($1, u.id) as working,
                      l.id as log_id, l.status::text as status,
                      l.blocker_status::text as blocker_status,
                      (select count(*) from work.daily_logs w where w.user_id = u.id
                        and w.day between $2 and $1 and w.status = 'on_time')::int as week_on_time,
                      (select count(*) from work.daily_logs w where w.user_id = u.id
                        and w.day between $2 and $1 and w.status = 'late')::int as week_late,
                      (select count(*) from work.daily_logs w where w.user_id = u.id
                        and w.day between $2 and $1 and w.status = 'missed')::int as week_missed
                 from core.users u
                 left join work.daily_logs l on l.user_id = u.id and l.day = $1
                where u.status = 'active' and u.role <> 'founder'
                order by u.full_name""",
            d,
            start,
        )
    out = []
    for r in rows:
        x = dict(r)
        if x["status"] is None:
            x["status"] = "pending" if x["working"] else "not_working"
        out.append(OverviewRow(**x))
    return out


@router.get("", response_model=list[Log])
async def list_logs(
    _: Founder,
    user_id: UUID | None = None,
    from_day: date | None = None,
    to_day: date | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[Log]:
    to = to_day or clock.now_wat().date()
    frm = from_day or to - timedelta(days=13)
    async with db.connection() as conn:
        rows = await conn.fetch(
            _SELECT
            + """ where ($1::uuid is null or l.user_id = $1) and l.day between $2 and $3
                  order by l.day desc, u.full_name limit $4""",
            user_id,
            frm,
            to,
            limit,
        )
        return await _with_files(conn, [_log(r) for r in rows])


@router.get("/{log_id}", response_model=Log)
async def get_log(log_id: UUID, user: SignedIn) -> Log:
    async with db.connection() as conn:
        r = await _load_for(conn, log_id, user)
        return (await _with_files(conn, [_log(r)]))[0]


@router.put("/{log_id}/reply", response_model=Log)
async def reply(log_id: UUID, body: ReplyBody, user: Founder, request: Request) -> Log:
    async with db.transaction() as conn:
        r = await _load_for(conn, log_id, user)
        if r["status"] == "missed":
            raise ApiError(409, "missed", "There is nothing to reply to on a missed log")
        await conn.execute(
            """update work.daily_logs set founder_reply = $2, founder_reply_at = now()
                where id = $1""",
            log_id,
            body.text.strip(),
        )
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
               values ($1, 'dailylog.reply', 'daily_log', $2, $3)""",
            r["user_id"],
            log_id,
            f"Bimad replied to your Daily Log of {r['day']:%a %d %b}: {body.text.strip()[:80]}",
        )
        await write_audit(
            conn,
            user.actor(request),
            "dailylog.replied",
            "daily_log",
            log_id,
            after={"reply": body.text},
        )
        row = await conn.fetchrow(_SELECT + " where l.id = $1", log_id)
        return (await _with_files(conn, [_log(row)]))[0]


@router.post("/{log_id}/send-to-curator", response_model=Log)
async def send_to_curator(log_id: UUID, user: Founder, request: Request) -> Log:
    """Bimad passes the "what I learned" line (only that line) to the
    knowledge curator as a knowledge draft."""
    async with db.transaction() as conn:
        r = await _load_for(conn, log_id, user)
        if is_nothing(r["learned"]):
            raise ApiError(409, "nothing", "This log has no learning to pass on")
        if r["sent_to_curator_at"] is not None:
            raise ApiError(409, "already_sent", "Already sent to the curator")
        text = str(r["learned"]).strip()
        title = text if len(text) <= 120 else text[:117].rstrip() + "..."
        if len(title) < 3:
            title = f"Learning from {r['full_name']}"
        uid = await conn.fetchval(
            """insert into knowledge.units (kind, title, body, status, proposed_by)
               values ('lesson', $1, $2, 'draft', $3) returning id""",
            title,
            text if len(text) >= 3 else title,
            r["user_id"],
        )
        await conn.execute(
            "update work.daily_logs set sent_to_curator_at = now() where id = $1", log_id
        )
        await record_outcome(
            conn, log_id, "knowledge", "Your learning was passed on as knowledge", uid, False
        )
        for c in await conn.fetch(
            """select id from core.users where status = 'active' and is_knowledge_curator
                and role <> 'founder'"""
        ):
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, record_id,
                       title)
                   values ($1, 'knowledge.draft', 'knowledge_unit', $2, $3)""",
                c["id"],
                uid,
                f"New knowledge draft to curate: {title[:80]}",
            )
        await write_audit(
            conn,
            user.actor(request),
            "dailylog.sent_to_curator",
            "daily_log",
            log_id,
            after={"knowledge_unit_id": str(uid)},
        )
        row = await conn.fetchrow(_SELECT + " where l.id = $1", log_id)
        return (await _with_files(conn, [_log(row)]))[0]
