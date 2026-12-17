"""Chairman Brief: read today's brief, re-run the analysis, mark it reviewed,
and see AI spend against the monthly cap."""

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel

from app.ai import gateway
from app.core import clock, db
from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.brief.engine import run_analysis

router = APIRouter(prefix="/brief", tags=["brief"])


class Brief(BaseModel):
    id: Any
    day: date
    status: str
    mode: str
    headline: str | None
    sections: list[dict[str, Any]]
    rules_sections: list[dict[str, Any]]
    ai_note: str | None
    runs: int
    cost_usd: float
    generated_at: datetime | None
    reviewed_at: datetime | None


class BriefPage(BaseModel):
    day: date
    brief: Brief | None
    pending_proposals: int
    ai_available: bool
    month_spent_usd: float
    month_cap_usd: float
    sales: dict[str, Any] | None = None


async def _page(day: date) -> BriefPage:
    async with db.connection() as conn:
        b = await conn.fetchrow("select * from work.briefs where day = $1", day)
        pending = await conn.fetchval("select count(*) from ai.drafts where status = 'draft'")
        from app.modules.sales.engine import summary as sales_summary

        sales = await sales_summary(conn)
    left = await gateway.budget_left_usd()
    cap = float(get_settings().ai_monthly_cap_usd)
    brief = None
    if b:
        facts = b["facts"] or {}
        brief = Brief(
            id=b["id"],
            day=b["day"],
            status=b["status"],
            mode=b["mode"],
            headline=b["headline"],
            sections=b["sections"] or [],
            rules_sections=facts.get("rules_sections", []),
            ai_note=b["ai_note"],
            runs=b["runs"],
            cost_usd=b["cost_usd_micros"] / 1_000_000,
            generated_at=b["generated_at"],
            reviewed_at=b["reviewed_at"],
        )
    return BriefPage(
        day=day,
        brief=brief,
        pending_proposals=pending,
        ai_available=gateway.live(),
        month_spent_usd=round(cap - left, 2),
        month_cap_usd=cap,
        sales=sales if sales["enabled"] or sum(sales["by_status"].values()) else None,
    )


@router.get("", response_model=BriefPage)
async def get_brief(_: Founder, day: date | None = None) -> BriefPage:
    return await _page(day or clock.now_wat().date())


@router.post("/run", response_model=BriefPage, status_code=202)
async def rerun(user: Founder, request: Request, tasks: BackgroundTasks) -> BriefPage:
    day = clock.now_wat().date()
    async with db.transaction() as conn:
        b = await conn.fetchrow("select status, runs from work.briefs where day = $1", day)
        limit = await conn.fetchval(
            "select (value #>> '{}')::int from core.settings where key = 'brief_reruns_per_day'"
        )
        if b and b["status"] == "running":
            raise ApiError(409, "running", "The analysis is already running")
        if b and b["runs"] >= 1 + (limit or 3):
            raise ApiError(429, "limit", "Daily re-run limit reached")
        await conn.execute(
            """insert into work.briefs (day, status) values ($1, 'running')
               on conflict (day) do update set status = 'running'""",
            day,
        )
        await write_audit(
            conn, user.actor(request), "brief.rerun", "brief", None, after={"day": str(day)}
        )
    tasks.add_task(run_analysis, day)
    return await _page(day)


@router.post("/reviewed", response_model=BriefPage)
async def reviewed(user: Founder, request: Request) -> BriefPage:
    day = clock.now_wat().date()
    async with db.transaction() as conn:
        r = await conn.execute(
            """update work.briefs set status = 'reviewed', reviewed_at = now(), reviewed_by = $2
                where day = $1 and status = 'ready'""",
            day,
            user.id,
        )
        if r.endswith(" 0"):
            raise ApiError(409, "not_ready", "There is no ready brief for today")
        await write_audit(
            conn, user.actor(request), "brief.reviewed", "brief", None, after={"day": str(day)}
        )
    return await _page(day)
