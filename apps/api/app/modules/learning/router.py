"""What Imperium learned this week: read it, prepare it, see the trend. Founder
only, because it draws on private Daily Logs."""

from datetime import date, datetime, timedelta
from typing import Any

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.learning.engine import build, last_full_week, week_start_of

router = APIRouter(prefix="/reports/learning", tags=["reports"])

BASELINE_DAYS = 30
MEASURES = {
    "growth": ("Knowledge Growth", "items"),
    "coverage": ("Knowledge Coverage", "%"),
    "accuracy": ("Memory Accuracy", "%"),
    "advice": ("Advice Usefulness", "%"),
    "corrections": ("Correction Learning", "%"),
    "decisions": ("Decision Quality", "%"),
    "impact": ("Business Impact", "strategies"),
}

# A report from before a measure existed.
NOT_YET: dict[str, Any] = {
    "status": "insufficient",
    "value": "Insufficient Evidence",
    "number": None,
    "need": "Not measured in this week",
    "detail": "",
    "records": [],
}


class Line(BaseModel):
    text: str
    detail: str | None = None
    href: str | None = None
    asked_of: str | None = None


class Section(BaseModel):
    key: str
    title: str
    items: list[Line]


class Point(BaseModel):
    week_start: date
    number: float | None


class Measure(BaseModel):
    key: str
    title: str
    unit: str
    status: str
    value: str
    need: str | None
    detail: str
    records: list[Line]
    baseline: float | None
    trend: list[Point]


class Report(BaseModel):
    generated_at: datetime
    partial: bool
    sections: list[Section]
    measures: list[Measure]
    agreement: dict[str, int]


class LearningPage(BaseModel):
    week_start: date
    current_week: date
    weeks: list[date]
    baseline_from: date
    baseline_to: date
    baseline_done: bool
    demo_data: bool
    report: Report | None


def _baseline(key: str, numbers: list[float | None]) -> float | None:
    """Growth is a weekly count, so its baseline is the average week. The others
    already cover a longer period, so theirs is the last baseline value."""
    known = [n for n in numbers if n is not None]
    if not known:
        return None
    return round(sum(known) / len(known), 1) if key == "growth" else known[-1]


async def _page(conn: asyncpg.Connection, start: date) -> LearningPage:
    today = clock.now_wat().date()
    day_one = date.fromisoformat(
        str(await conn.fetchval("select value from core.settings where key = 'learning_day_one'"))
    )
    last_day = day_one + timedelta(days=BASELINE_DAYS - 1)
    # Whole weeks that hold any baseline day.
    base_from, base_to = week_start_of(day_one), week_start_of(last_day) + timedelta(days=6)
    r = await conn.fetchrow("select * from work.learning_reports where week_start = $1", start)
    history = await conn.fetch(
        """select week_start, measures from work.learning_reports
            where not partial and (week_start <= $1 or week_start <= $2) order by week_start""",
        start,
        base_to,
    )
    weeks = await conn.fetch(
        "select week_start from work.learning_reports order by week_start desc limit 26"
    )
    done = today > base_to
    report = None
    if r:
        asked = {
            f["question"]: f["full_name"]
            for f in await conn.fetch(
                """select f.question, u.full_name from work.followups f
                     join core.users u on u.id = f.user_id
                    where f.created_at >= $1 and f.status <> 'cancelled' order by f.created_at""",
                r["generated_at"],
            )
        }
        sections = [Section(**s) for s in r["sections"]]
        for s in sections:
            if s.key == "ask":
                for i in s.items:
                    i.asked_of = asked.get(i.text)
        measures = []
        for key, (title, unit) in MEASURES.items():
            m: dict[str, Any] = r["measures"].get(key) or NOT_YET
            base = [
                h["measures"].get(key, NOT_YET)["number"]
                for h in history
                if base_from <= h["week_start"] <= base_to
            ]
            measures.append(
                Measure(
                    key=key,
                    title=title,
                    unit=unit,
                    **{k: v for k, v in m.items() if k != "number"},
                    baseline=_baseline(key, base) if done else None,
                    trend=[
                        Point(
                            week_start=h["week_start"],
                            number=h["measures"].get(key, NOT_YET)["number"],
                        )
                        for h in history
                        if h["week_start"] <= start
                    ][-13:],
                )
            )
        report = Report(
            generated_at=r["generated_at"],
            partial=r["partial"],
            sections=sections,
            measures=measures,
            agreement=r["agreement"],
        )
    return LearningPage(
        week_start=start,
        current_week=week_start_of(today),
        weeks=[w["week_start"] for w in weeks],
        baseline_from=day_one,
        baseline_to=base_to,
        baseline_done=done,
        demo_data=bool(await conn.fetchval("select exists (select 1 from ops.demo_records)")),
        report=report,
    )


def _start(week: date | None) -> date:
    return week_start_of(week) if week else last_full_week(clock.now_wat().date())


@router.get("", response_model=LearningPage)
async def get_learning(_: Founder, week: date | None = None) -> LearningPage:
    async with db.connection() as conn:
        return await _page(conn, _start(week))


@router.post("/run", response_model=LearningPage)
async def run(user: Founder, request: Request, week: date | None = None) -> LearningPage:
    """Prepare a week now. The running week is allowed and marked "so far"."""
    start = _start(week)
    if start > clock.now_wat().date():
        raise ApiError(422, "invalid", "That week has not started")
    async with db.transaction() as conn:
        await build(conn, start)
        await write_audit(
            conn,
            user.actor(request),
            "report.learning_run",
            "learning_report",
            None,
            after={"week": start.isoformat()},
        )
        return await _page(conn, start)
