"""Daily Instructions. After the 10:30 check-in, Bimad writes each person's
sheet (focus, tasks, guidance, questions) on one screen and releases all
sheets with one action, by 11:30. Staff confirm reading; unread at 13:00 gets
a reminder and at 16:00 Bimad is told."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn

router = APIRouter(prefix="/instructions", tags=["instructions"])

Kind = Literal["focus", "task", "guidance", "question"]


class InstructionItem(BaseModel):
    id: UUID
    kind: str
    text: str
    task_id: UUID | None
    task_number: int | None
    initiative_number: int | None = None
    source: str
    added_after_release: bool
    created_at: datetime


class Sheet(BaseModel):
    id: UUID
    day: date
    status: str
    released_at: datetime | None
    read_at: datetime | None
    items: list[InstructionItem]


class OpenTask(BaseModel):
    id: UUID
    number: int
    title: str
    state: str
    due_on: date | None
    overdue: bool


class BoardRow(BaseModel):
    user_id: UUID
    full_name: str
    working: bool
    checkin_id: UUID | None
    checkin_status: str
    sheet: Sheet | None
    open_tasks: list[OpenTask]


class Board(BaseModel):
    day: date
    released: bool
    rows: list[BoardRow]


class ItemBody(BaseModel):
    user_id: UUID
    kind: Kind = "guidance"
    text: str = Field(min_length=1, max_length=2000)
    task_id: UUID | None = None
    day: date | None = None


class ItemPatch(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ReleaseResult(BaseModel):
    released: int
    skipped_empty: int


async def _sheet(conn: asyncpg.Connection, sheet_id: UUID) -> Sheet:
    s = await conn.fetchrow("select * from work.instruction_sheets where id = $1", sheet_id)
    items = await conn.fetch(
        """select i.id, i.kind, i.text, i.task_id, t.number as task_number,
                  ini.number as initiative_number, i.source, i.added_after_release, i.created_at
             from work.instruction_items i left join work.tasks t on t.id = i.task_id
             left join work.initiatives ini on ini.id = t.initiative_id
            where i.sheet_id = $1 order by i.sort_order, i.created_at""",
        sheet_id,
    )
    return Sheet(
        id=s["id"],
        day=s["day"],
        status=s["status"],
        released_at=s["released_at"],
        read_at=s["read_at"],
        items=[InstructionItem(**dict(i)) for i in items],
    )


async def add_item(
    conn: asyncpg.Connection,
    user_id: UUID,
    day: date,
    kind: str,
    text: str,
    created_by: UUID | None,
    task_id: UUID | None = None,
    source: str = "founder",
    draft_id: UUID | None = None,
) -> UUID:
    """Get-or-create the person's sheet for the day and append an item. Used
    by Bimad directly and by approved AI drafts."""
    ok = await conn.fetchval(
        "select 1 from core.users where id = $1 and status = 'active' and role <> 'founder'",
        user_id,
    )
    if not ok:
        raise ApiError(422, "invalid_user", "Instructions go to an active staff member")
    sheet = await conn.fetchrow(
        """insert into work.instruction_sheets (user_id, day) values ($1, $2)
           on conflict (user_id, day) do update set updated_at = now()
           returning id, status""",
        user_id,
        day,
    )
    after = sheet["status"] == "released"
    item: UUID = await conn.fetchval(
        """insert into work.instruction_items
             (sheet_id, kind, text, task_id, source, draft_id, sort_order,
              added_after_release, created_by)
           values ($1, $2, $3, $4, $5, $6,
                   (select coalesce(max(sort_order), 0) + 1 from work.instruction_items
                     where sheet_id = $1),
                   $7, $8)
           returning id""",
        sheet["id"],
        kind,
        text.strip(),
        task_id,
        source,
        draft_id,
        after,
        created_by,
    )
    if after:
        await conn.execute(
            "update work.instruction_sheets set read_at = null where id = $1", sheet["id"]
        )
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
               values ($1, 'instructions.added', 'instructions', $2,
                       'Bimad added to today''s instructions')""",
            user_id,
            sheet["id"],
        )
    return item


@router.get("/board", response_model=Board)
async def board(_: Founder, day: date | None = None) -> Board:
    d = day or clock.now_wat().date()
    async with db.connection() as conn:
        users = await conn.fetch(
            """select u.id, u.full_name, core.works_on(u.id, $1) as working,
                      c.id as checkin_id, coalesce(c.status::text, 'none') as checkin_status,
                      s.id as sheet_id
                 from core.users u
                 left join work.checkins c on c.user_id = u.id and c.day = $1
                 left join work.instruction_sheets s on s.user_id = u.id and s.day = $1
                where u.status = 'active' and u.role <> 'founder'
                order by u.full_name""",
            d,
        )
        rows: list[BoardRow] = []
        for u in users:
            tasks = await conn.fetch(
                """select id, number, title, state::text as state, due_on,
                          (due_on is not null and due_on < $2) as overdue
                     from work.tasks
                    where owner_id = $1
                      and state in ('assigned', 'acknowledged', 'in_progress', 'blocked',
                                    'pushed_back')
                    order by due_on nulls last, number""",
                u["id"],
                d,
            )
            rows.append(
                BoardRow(
                    user_id=u["id"],
                    full_name=u["full_name"],
                    working=u["working"],
                    checkin_id=u["checkin_id"],
                    checkin_status=u["checkin_status"],
                    sheet=await _sheet(conn, u["sheet_id"]) if u["sheet_id"] else None,
                    open_tasks=[OpenTask(**dict(t)) for t in tasks],
                )
            )
    released = any(r.sheet and r.sheet.status == "released" for r in rows)
    return Board(day=d, released=released, rows=rows)


@router.post("/items", response_model=Sheet, status_code=201)
async def create_item(body: ItemBody, user: Founder, request: Request) -> Sheet:
    d = body.day or clock.now_wat().date()
    async with db.transaction() as conn:
        if body.task_id:
            owner = await conn.fetchval(
                "select owner_id from work.tasks where id = $1", body.task_id
            )
            if owner != body.user_id:
                raise ApiError(422, "invalid_task", "That task belongs to someone else")
        item = await add_item(
            conn, body.user_id, d, body.kind, body.text, user.id, task_id=body.task_id
        )
        sheet_id = await conn.fetchval(
            "select sheet_id from work.instruction_items where id = $1", item
        )
        await write_audit(
            conn,
            user.actor(request),
            "instruction.item_added",
            "instruction_item",
            item,
            after={"user_id": str(body.user_id), "day": str(d), "kind": body.kind},
        )
        return await _sheet(conn, sheet_id)


@router.patch("/items/{item_id}", response_model=Sheet)
async def edit_item(item_id: UUID, body: ItemPatch, user: Founder, request: Request) -> Sheet:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """update work.instruction_items set text = $2 where id = $1
               returning sheet_id""",
            item_id,
            body.text.strip(),
        )
        if r is None:
            raise ApiError(404, "not_found", "No such item")
        await write_audit(
            conn, user.actor(request), "instruction.item_edited", "instruction_item", item_id
        )
        return await _sheet(conn, r["sheet_id"])


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(item_id: UUID, user: Founder, request: Request) -> None:
    async with db.transaction() as conn:
        status = await conn.fetchval(
            """select s.status from work.instruction_items i
                 join work.instruction_sheets s on s.id = i.sheet_id where i.id = $1""",
            item_id,
        )
        if status is None:
            raise ApiError(404, "not_found", "No such item")
        if status == "released":
            raise ApiError(
                409, "released", "Released instructions can't be removed; add a correction"
            )
        await conn.execute("delete from work.instruction_items where id = $1", item_id)
        await write_audit(
            conn, user.actor(request), "instruction.item_removed", "instruction_item", item_id
        )


@router.post("/release", response_model=ReleaseResult)
async def release(user: Founder, request: Request, day: date | None = None) -> ReleaseResult:
    d = day or clock.now_wat().date()
    async with db.transaction() as conn:
        sheets = await conn.fetch(
            """select s.id, s.user_id,
                      (select count(*) from work.instruction_items i where i.sheet_id = s.id) as n
                 from work.instruction_sheets s
                where s.day = $1 and s.status = 'draft' for update""",
            d,
        )
        released = 0
        for s in sheets:
            if s["n"] == 0:
                continue
            await conn.execute(
                """update work.instruction_sheets
                      set status = 'released', released_at = now(), released_by = $2
                    where id = $1""",
                s["id"],
                user.id,
            )
            await conn.execute(
                """insert into core.notifications
                     (recipient_id, kind, record_type, record_id, title)
                   values ($1, 'instructions.released', 'instructions', $2,
                           'Your Daily Instructions are ready. Please read and confirm.')""",
                s["user_id"],
                s["id"],
            )
            released += 1
        if released == 0:
            raise ApiError(409, "nothing_to_release", "No unreleased sheet has any items")
        await write_audit(
            conn,
            user.actor(request),
            "instructions.released",
            "instructions",
            None,
            after={"day": str(d), "sheets": released},
        )
    return ReleaseResult(released=released, skipped_empty=len(sheets) - released)


class MySheet(BaseModel):
    day: date
    sheet: Sheet | None


@router.get("/today", response_model=MySheet)
async def mine(user: SignedIn, day: date | None = None) -> MySheet:
    d = day or clock.now_wat().date()
    async with db.connection() as conn:
        sid = await conn.fetchval(
            """select id from work.instruction_sheets
                where user_id = $1 and day = $2 and status = 'released'""",
            user.id,
            d,
        )
        return MySheet(day=d, sheet=await _sheet(conn, sid) if sid else None)


@router.post("/today/read", response_model=MySheet)
async def confirm_read(user: SignedIn, request: Request, day: date | None = None) -> MySheet:
    d = day or clock.now_wat().date()
    async with db.transaction() as conn:
        sid = await conn.fetchval(
            """update work.instruction_sheets set read_at = coalesce(read_at, now())
                where user_id = $1 and day = $2 and status = 'released' returning id""",
            user.id,
            d,
        )
        if sid is None:
            raise ApiError(404, "not_found", "No instructions released for you on that day")
        await write_audit(conn, user.actor(request), "instructions.read", "instructions", sid)
        return MySheet(day=d, sheet=await _sheet(conn, sid))
