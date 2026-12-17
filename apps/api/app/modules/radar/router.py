"""Company Radar: Bimad's home. Live numbers for today; panels without data
are hidden by the screen."""

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.ai import gateway
from app.core import clock, db
from app.core.config import get_settings
from app.core.security import Founder

router = APIRouter(prefix="/radar", tags=["radar"])


class Radar(BaseModel):
    day: date
    working_day: bool
    checkins: dict[str, int]
    instructions: dict[str, int]
    tasks: dict[str, int]
    escalations: dict[str, int]
    top_escalations: list[dict[str, Any]]
    queue_pending: int
    brief_status: str | None
    brief_headline: str | None
    commitments: dict[str, int]
    ai: dict[str, float]
    away_today: list[str]


@router.get("", response_model=Radar)
async def radar(_: Founder) -> Radar:
    d = clock.now_wat().date()
    async with db.connection() as conn:
        working = await conn.fetchval("select core.is_working_day($1)", d)
        c = await conn.fetchrow(
            """select count(*) filter (where status = 'submitted') as submitted,
                      count(*) filter (where status = 'submitted' and late) as late,
                      count(*) as expected
                 from work.checkins where day = $1""",
            d,
        )
        i = await conn.fetchrow(
            """select count(*) filter (where status = 'released') as released,
                      count(*) filter (where read_at is not null) as read,
                      count(*) filter (where status = 'draft') as drafts
                 from work.instruction_sheets where day = $1""",
            d,
        )
        t = await conn.fetchrow(
            """select count(*) filter (where state in ('assigned', 'acknowledged', 'in_progress',
                        'blocked', 'pushed_back')) as open,
                      count(*) filter (where due_on < $1 and state in ('assigned', 'acknowledged',
                        'in_progress', 'blocked', 'pushed_back')) as overdue,
                      count(*) filter (where state = 'blocked') as blocked,
                      count(*) filter (where state = 'pushed_back') as pushed_back,
                      count(*) filter (where state = 'done') as to_verify,
                      count(*) filter (where state = 'verified'
                        and verified_at >= now() - interval '7 days') as verified_7d
                 from work.tasks""",
            d,
        )
        e = await conn.fetch(
            "select level, count(*) n from work.escalations where status = 'open' group by level"
        )
        top = await conn.fetch(
            """select e.id, e.level, e.title, u.full_name as person, e.record_type, e.record_id
                 from work.escalations e left join core.users u on u.id = e.subject_user_id
                where e.status = 'open' and e.level >= 2
                order by e.level desc, e.raised_at limit 5"""
        )
        q = await conn.fetchval("select count(*) from ai.drafts where status = 'draft'")
        b = await conn.fetchrow("select status, headline from work.briefs where day = $1", d)
        w = await conn.fetchrow(
            """select count(*) filter (where status = 'done') as done,
                      count(*) filter (where status = 'open') as open,
                      count(*) as total, count(distinct user_id) as people
                 from work.weekly_commitments where week_start = $1""",
            d - timedelta(days=d.weekday()),
        )
        away = await conn.fetch(
            """select u.full_name from core.leave_entries l join core.users u on u.id = l.user_id
                where l.status = 'active' and $1 between l.starts_on and l.ends_on
                order by u.full_name""",
            d,
        )
    cap = get_settings().ai_monthly_cap_usd
    left = await gateway.budget_left_usd()
    return Radar(
        day=d,
        working_day=working,
        checkins=dict(c),
        instructions=dict(i),
        tasks=dict(t),
        escalations={f"L{r['level']}": r["n"] for r in e},
        top_escalations=[
            {
                **dict(r),
                "id": str(r["id"]),
                "record_id": str(r["record_id"]) if r["record_id"] else None,
            }
            for r in top
        ],
        queue_pending=q,
        brief_status=b["status"] if b else None,
        brief_headline=b["headline"] if b else None,
        commitments=dict(w),
        ai={"spent": round(cap - left, 2), "cap": cap},
        away_today=[r["full_name"] for r in away],
    )
