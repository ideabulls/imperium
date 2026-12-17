"""Weekly Executive Report: read, re-run, mark reviewed."""

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.reports.engine import build_weekly, week_start_of

router = APIRouter(prefix="/reports/weekly", tags=["reports"])


class Report(BaseModel):
    week_start: date
    status: str
    mode: str
    headline: str | None
    sections: list[dict[str, Any]]
    rules_sections: list[dict[str, Any]]
    ai_note: str | None
    cost_usd: float
    generated_at: datetime | None
    reviewed_at: datetime | None


class ReportPage(BaseModel):
    week_start: date
    report: Report | None
    weeks: list[date]


@router.get("", response_model=ReportPage)
async def get_report(_: Founder, week: date | None = None) -> ReportPage:
    start = week_start_of(week or clock.now_wat().date())
    async with db.connection() as conn:
        r = await conn.fetchrow("select * from work.weekly_reports where week_start = $1", start)
        weeks = await conn.fetch(
            "select week_start from work.weekly_reports order by week_start desc limit 12"
        )
    rep = None
    if r:
        rep = Report(
            week_start=r["week_start"],
            status=r["status"],
            mode=r["mode"],
            headline=r["headline"],
            sections=r["sections"] or [],
            rules_sections=(r["facts"] or {}).get("rules_sections", []),
            ai_note=r["ai_note"],
            cost_usd=r["cost_usd_micros"] / 1_000_000,
            generated_at=r["generated_at"],
            reviewed_at=r["reviewed_at"],
        )
    return ReportPage(week_start=start, report=rep, weeks=[w["week_start"] for w in weeks])


@router.post("/run", status_code=202)
async def run(
    user: Founder, request: Request, bg: BackgroundTasks, week: date | None = None
) -> dict[str, str]:
    start = week_start_of(week or clock.now_wat().date())
    async with db.transaction() as conn:
        busy = await conn.fetchval(
            "select status = 'running' from work.weekly_reports where week_start = $1", start
        )
        if busy:
            raise ApiError(409, "running", "The report is already being built")
        await write_audit(
            conn,
            user.actor(request),
            "report.weekly_run",
            "weekly_report",
            None,
            after={"week": start.isoformat()},
        )
    bg.add_task(build_weekly, start)
    return {"status": "started"}


@router.post("/reviewed", response_model=ReportPage)
async def reviewed(user: Founder, request: Request, week: date | None = None) -> ReportPage:
    start = week_start_of(week or clock.now_wat().date())
    async with db.transaction() as conn:
        r = await conn.execute(
            "update work.weekly_reports set reviewed_at = now() where week_start = $1", start
        )
        if r.endswith(" 0"):
            raise ApiError(404, "not_found", "No report for that week")
        await write_audit(
            conn,
            user.actor(request),
            "report.weekly_reviewed",
            "weekly_report",
            None,
            after={"week": start.isoformat()},
        )
    return await get_report(user, start)
