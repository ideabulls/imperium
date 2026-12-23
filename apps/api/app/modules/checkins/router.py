from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn
from app.modules.checkins.engine import build_for_user

router = APIRouter(prefix="/checkins", tags=["checkins"])

DEADLINE = time(10, 30)


class Item(BaseModel):
    id: UUID
    kind: str
    hat_name: str | None
    prompt: str
    answer_type: str
    choices: list[str] | None
    prefill: Any | None
    answer: Any | None


class Pulse(BaseModel):
    moved: str | None
    blocked: str | None


class Today(BaseModel):
    day: date
    status: str  # open, submitted, missed, none
    reason: str | None = None  # why there is no check-in: weekend, holiday, leave, day_off, founder
    late: bool = False
    deadline: str = "10:30"
    submitted_at: datetime | None = None
    items: list[Item] = []
    pulse: Pulse | None = None
    founder_away_until: date | None = None


class AnswerBody(BaseModel):
    answer: str | float | bool | None = Field(default=None)


class SubmitBody(BaseModel):
    # Asked for after 10:30.
    late_reason: str | None = Field(default=None, max_length=1000)


class PulseBody(BaseModel):
    moved: str | None = Field(default=None, max_length=2000)
    blocked: str | None = Field(default=None, max_length=2000)


_ITEMS = """select i.id, i.kind::text as kind, h.name as hat_name, i.prompt,
                   i.answer_type::text as answer_type, i.choices, i.prefill, i.answer
              from work.checkin_items i left join core.hats h on h.id = i.hat_id
             where i.checkin_id = $1 order by i.sort_order"""


async def _today(user_id: UUID, is_founder: bool) -> Today:
    day = clock.now_wat().date()
    async with db.transaction() as conn:
        away = await conn.fetchval(
            """select ends_on from core.founder_leave where status = 'active'
                and $1 between starts_on and ends_on order by ends_on desc limit 1""",
            day,
        )
        if is_founder:
            return Today(day=day, status="none", reason="founder")
        cid = await build_for_user(conn, user_id, day)
        if cid is None:
            if day.weekday() >= 5:
                reason = "weekend"
            elif await conn.fetchval("select 1 from core.holidays where day = $1", day):
                reason = "holiday"
            elif await conn.fetchval(
                "select core.is_working_day($2, $1) and not core.works_on($1, $2)", user_id, day
            ):
                reason = "day_off"
            else:
                reason = "leave"
            return Today(day=day, status="none", reason=reason, founder_away_until=away)
        c = await conn.fetchrow("select * from work.checkins where id = $1", cid)
        items = await conn.fetch(_ITEMS, cid)
        p = await conn.fetchrow(
            "select moved, blocked from work.pulses where user_id = $1 and day = $2", user_id, day
        )
    return Today(
        day=day,
        status=c["status"],
        late=c["late"],
        submitted_at=c["submitted_at"],
        items=[Item(**dict(i)) for i in items],
        pulse=Pulse(**dict(p)) if p else None,
        founder_away_until=away,
    )


@router.get("/today", response_model=Today)
async def today(user: SignedIn) -> Today:
    return await _today(user.id, user.is_founder)


@router.put("/today/items/{item_id}", response_model=Item)
async def answer(item_id: UUID, body: AnswerBody, user: SignedIn) -> Item:
    day = clock.now_wat().date()
    async with db.transaction() as conn:
        ok = await conn.fetchval(
            """select 1 from work.checkin_items i join work.checkins c on c.id = i.checkin_id
                where i.id = $1 and c.user_id = $2 and c.day = $3
                  and c.status in ('open', 'submitted')""",
            item_id,
            user.id,
            day,
        )
        if not ok:
            raise ApiError(404, "not_found", "That question is not in today's check-in")
        value = body.answer
        if isinstance(value, str):
            value = value.strip() or None
        await conn.execute(
            "update work.checkin_items set answer = $2, answered_at = now() where id = $1",
            item_id,
            {"value": value} if value is not None else None,
        )
        f = await conn.fetchrow(
            """select f.id, f.question, f.status from work.followups f
                 join work.checkin_items i on i.ref_type = 'followup' and i.ref_id = f.id
                where i.id = $1""",
            item_id,
        )
        if f is not None:
            await conn.execute(
                """update work.followups set answer = $2, answered_at = now(),
                          status = case when $2::jsonb is null then 'asked' else 'answered' end
                    where id = $1""",
                f["id"],
                {"value": value} if value is not None else None,
            )
        if f is not None and value is not None and f["status"] == "asked":
            founder = await conn.fetchval(
                "select id from core.users where role = 'founder' and status = 'active' limit 1"
            )
            if founder:
                await conn.execute(
                    """insert into core.notifications
                         (recipient_id, kind, record_type, record_id, title)
                       values ($1, 'followup.answered', 'followup', $2, $3)""",
                    founder,
                    f["id"],
                    f"{user.full_name} answered: {f['question'][:80]}",
                )
        row = await conn.fetchrow(
            _ITEMS.replace("where i.checkin_id = $1", "where i.id = $1"), item_id
        )
    return Item(**dict(row))


@router.post("/today/submit", response_model=Today)
async def submit(user: SignedIn, request: Request, body: SubmitBody | None = None) -> Today:
    now = clock.now_wat()
    async with db.transaction() as conn:
        c = await conn.fetchrow(
            "select id, status from work.checkins where user_id = $1 and day = $2 for update",
            user.id,
            now.date(),
        )
        if c is None:
            raise ApiError(404, "not_found", "There is no check-in for you today")
        if c["status"] == "submitted":
            raise ApiError(409, "already_submitted", "Already submitted today")
        if c["status"] != "open":
            raise ApiError(409, "closed", "Today's check-in is closed")
        late = now.time() > DEADLINE
        why = ((body.late_reason if body else None) or "").strip() or None
        await conn.execute(
            """update work.checkins set status = 'submitted', submitted_at = now(), late = $2,
                      late_reason = $3
                where id = $1""",
            c["id"],
            late,
            why if late else None,
        )
        await write_audit(
            conn, user.actor(request), "checkin.submitted", "checkin", c["id"], after={"late": late}
        )
    return await _today(user.id, user.is_founder)


@router.put("/pulse", response_model=Pulse)
async def pulse(body: PulseBody, user: SignedIn) -> Pulse:
    day = clock.now_wat().date()
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """insert into work.pulses (user_id, day, moved, blocked) values ($1, $2, $3, $4)
               on conflict (user_id, day) do update set moved = excluded.moved,
                 blocked = excluded.blocked
               returning moved, blocked""",
            user.id,
            day,
            body.moved,
            body.blocked,
        )
    return Pulse(**dict(r))


# Founder views --------------------------------------------------------------


class OverviewRow(BaseModel):
    user_id: UUID
    full_name: str
    checkin_id: UUID | None
    status: str  # open, submitted, missed, none
    late: bool
    submitted_at: datetime | None
    answered: int
    questions: int


class CheckinDetail(BaseModel):
    id: UUID
    full_name: str
    day: date
    status: str
    late: bool
    late_reason: str | None
    submitted_at: datetime | None
    items: list[Item]
    pulse: Pulse | None


@router.get("/overview", response_model=list[OverviewRow])
async def overview(_: Founder, day: date | None = None) -> list[OverviewRow]:
    d = day or clock.now_wat().date()
    async with db.connection() as conn:
        rows = await conn.fetch(
            """select u.id as user_id, u.full_name, c.id as checkin_id,
                      coalesce(c.status::text, 'none') as status, coalesce(c.late, false) as late,
                      c.submitted_at,
                      (select count(*) from work.checkin_items i
                        where i.checkin_id = c.id and i.answer is not null)::int as answered,
                      (select count(*) from work.checkin_items i
                        where i.checkin_id = c.id)::int as questions
                 from core.users u
                 left join work.checkins c on c.user_id = u.id and c.day = $1
                where u.status = 'active' and u.role <> 'founder'
                order by u.full_name""",
            d,
        )
    return [OverviewRow(**dict(r)) for r in rows]


@router.get("/{checkin_id}", response_model=CheckinDetail)
async def detail(checkin_id: UUID, _: Founder) -> CheckinDetail:
    async with db.connection() as conn:
        c = await conn.fetchrow(
            """select c.id, u.full_name, c.day, c.status::text as status, c.late, c.late_reason,
                      c.submitted_at, c.user_id
                 from work.checkins c join core.users u on u.id = c.user_id where c.id = $1""",
            checkin_id,
        )
        if c is None:
            raise ApiError(404, "not_found", "No such check-in")
        items = await conn.fetch(_ITEMS, checkin_id)
        p = await conn.fetchrow(
            "select moved, blocked from work.pulses where user_id = $1 and day = $2",
            c["user_id"],
            c["day"],
        )
    return CheckinDetail(
        id=c["id"],
        full_name=c["full_name"],
        day=c["day"],
        status=c["status"],
        late=c["late"],
        late_reason=c["late_reason"],
        submitted_at=c["submitted_at"],
        items=[Item(**dict(i)) for i in items],
        pulse=Pulse(**dict(p)) if p else None,
    )
