"""Scorecards. Staff see only their own; Bimad sees everyone's."""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.core import clock, db
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn
from app.modules.kpis.engine import LABELS, scorecard

router = APIRouter(prefix="/kpis", tags=["kpis"])


class Metric(BaseModel):
    key: str
    label: str
    value: float | None
    target: float | None
    detail: str
    trend: list[float | None]


class Scorecard(BaseModel):
    user_id: UUID
    full_name: str
    start: date
    end: date
    working_days: int
    metrics: list[Metric]
    open_tasks: int
    overdue_now: int
    blocked_now: int


async def _card(conn: Any, uid: UUID, name: str, days: int) -> Scorecard:
    end = clock.now_wat().date()
    start = end - timedelta(days=days - 1)
    sc = await scorecard(conn, uid, start, end)
    targets = await conn.fetchval("select value from core.settings where key = 'kpi_targets'") or {}
    trend_rows = await conn.fetch(
        """select key, day, value from work.kpi_snapshots
            where user_id = $1 and day >= $2 order by day""",
        uid,
        end - timedelta(days=42),
    )
    trends: dict[str, list[float | None]] = {}
    for r in trend_rows:
        if r["day"].weekday() == 4:  # one point per week (Friday)
            trends.setdefault(r["key"], []).append(
                float(r["value"]) if r["value"] is not None else None
            )
    return Scorecard(
        user_id=uid,
        full_name=name,
        start=start,
        end=end,
        working_days=sc["working_days"],
        metrics=[
            Metric(
                key=k,
                label=LABELS[k],
                value=v[0],
                target=targets.get(k),
                detail=v[1],
                trend=trends.get(k, []),
            )
            for k, v in sc["values"].items()
        ],
        open_tasks=sc["open_tasks"],
        overdue_now=sc["overdue_now"],
        blocked_now=sc["blocked_now"],
    )


@router.get("/me", response_model=Scorecard)
async def mine(user: SignedIn, days: int = Query(default=14, ge=5, le=90)) -> Scorecard:
    if user.is_founder:
        raise ApiError(404, "not_found", "Scorecards are for staff")
    async with db.connection() as conn:
        return await _card(conn, user.id, user.full_name, days)


@router.get("/team", response_model=list[Scorecard])
async def team(_: Founder, days: int = Query(default=14, ge=5, le=90)) -> list[Scorecard]:
    async with db.connection() as conn:
        users = await conn.fetch(
            """select id, full_name from core.users
                where status = 'active' and role <> 'founder' order by full_name"""
        )
        return [await _card(conn, u["id"], u["full_name"], days) for u in users]
