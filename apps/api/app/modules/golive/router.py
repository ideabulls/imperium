"""Go-live: readiness check and a full data export for Bimad."""

import json
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.ai import gateway
from app.core import clock, db
from app.core.audit import write_audit
from app.core.security import Founder

router = APIRouter(tags=["golive"])


class Check(BaseModel):
    key: str
    label: str
    ok: bool
    detail: str
    must: bool


class Readiness(BaseModel):
    ready: bool
    checks: list[Check]
    go_live: date


EXPORT_TABLES = [
    "core.users",
    "core.hats",
    "core.hat_assignments",
    "core.holidays",
    "core.leave_entries",
    "core.settings",
    "work.checkins",
    "work.checkin_items",
    "work.daily_logs",
    "work.daily_log_files",
    "work.file_archives",
    "work.tasks",
    "work.task_events",
    "work.instruction_sheets",
    "work.instruction_items",
    "work.special_instructions",
    "work.followups",
    "work.weekly_commitments",
    "work.briefs",
    "work.escalations",
    "work.kpi_snapshots",
    "work.objectives",
    "work.key_results",
    "work.meetings",
    "work.decisions",
    "work.hypotheses",
    "work.initiative_reviews",
    "work.plan_figures",
    "work.plans",
    "work.plan_items",
    "work.task_proposals",
    "work.task_proposal_items",
    "work.weekly_reports",
    "work.learning_reports",
    "knowledge.hub_posts",
    "knowledge.hub_comments",
    "knowledge.hub_files",
    "knowledge.units",
    "knowledge.questions",
    "knowledge.gaps",
    "knowledge.records",
    "knowledge.record_access",
    "knowledge.test_questions",
    "knowledge.test_results",
    "ai.drafts",
    "ai.approved_answers",
    "ai.runs",
    "sales.companies",
    "sales.evidence",
    "sales.contacts",
    "sales.research_runs",
    "sales.do_not_contact",
    "sales.crm_pushes",
    # never ops.email_connection, which holds the Zoho tokens
    "ops.email_messages",
    "ops.email_attempts",
    "ops.email_switches",
]


@router.get("/readiness", response_model=Readiness)
async def readiness(_: Founder) -> Readiness:
    today = clock.now_wat().date()
    q = f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    async with db.connection() as conn:
        staff = await conn.fetch(
            """select full_name, must_change_password, is_coordinator, is_knowledge_curator,
                      last_active_at
                 from core.users where status = 'active' and role <> 'founder'"""
        )
        hats = await conn.fetchval("select count(*) from core.hats where status = 'active'")
        no_owner = await conn.fetch(
            """select h.name from core.hats h where h.status = 'active' and not exists
                 (select 1 from core.hat_assignments a where a.hat_id = h.id
                   and a.ends_on is null)"""
        )
        no_q = await conn.fetch(
            """select h.name from core.hats h where h.status = 'active' and not exists
                 (select 1 from work.question_bank q where q.hat_id = h.id and q.active)"""
        )
        holidays = await conn.fetchval(
            "select count(*) from core.holidays where day >= $1 and day < $1 + 365", today
        )
        objectives = await conn.fetchval(
            "select count(*) from work.objectives where quarter = $1 and status = 'active'", q
        )
        krs = await conn.fetchval(
            """select count(*) from work.key_results k join work.objectives o
                 on o.id = k.objective_id where o.quarter = $1 and o.status = 'active'""",
            q,
        )
        knowledge = await conn.fetchval(
            "select count(*) from knowledge.units where status = 'approved'"
        )
        waiting = await conn.fetchval(
            "select count(*) from knowledge.units where status = 'submitted'"
        )
        open_tasks = await conn.fetchval(
            """select count(*) from work.tasks
                where state not in ('verified', 'cancelled', 'suggested')"""
        )
        last_tick = await conn.fetchval(
            "select value #>> '{}' from core.settings where key = 'last_tick_at'"
        )
        demo = await conn.fetchval("select count(*) from ops.demo_records")
        founder_2fa = await conn.fetchval(
            "select two_factor_enabled from core.users where role = 'founder' and status = 'active'"
        )
    tick_ok = False
    if last_tick:
        try:
            tick_ok = (clock.now_wat() - datetime.fromisoformat(last_tick)).total_seconds() < 7200
        except ValueError:
            tick_ok = False
    pending_pw = [s["full_name"] for s in staff if s["must_change_password"]]
    checks = [
        Check(
            key="founder_2fa",
            label="Your two-step sign-in",
            ok=bool(founder_2fa),
            detail="On" if founder_2fa else "Turn on the authenticator",
            must=True,
        ),
        Check(
            key="staff",
            label="Staff accounts",
            ok=len(staff) >= 5,
            detail=f"{len(staff)} active: " + ", ".join(s["full_name"] for s in staff)
            if staff
            else "None yet",
            must=True,
        ),
        Check(
            key="passwords",
            label="Everyone has set their own password",
            ok=not pending_pw,
            detail="All done"
            if not pending_pw
            else "Still on a temporary password: " + ", ".join(pending_pw),
            must=True,
        ),
        Check(
            key="coordinator",
            label="Coordinator named",
            ok=any(s["is_coordinator"] for s in staff),
            detail="Queen sees the team board and loads leave",
            must=True,
        ),
        Check(
            key="curator",
            label="Knowledge curator named",
            ok=any(s["is_knowledge_curator"] for s in staff),
            detail="Joy checks knowledge before you approve it",
            must=True,
        ),
        Check(
            key="areas",
            label="Every area has an owner",
            ok=hats > 0 and not no_owner,
            detail=f"{hats} areas"
            + (": no owner for " + ", ".join(r["name"] for r in no_owner) if no_owner else ""),
            must=True,
        ),
        Check(
            key="questions",
            label="Every area has check-in questions",
            ok=hats > 0 and not no_q,
            detail="All set" if not no_q else "Missing for " + ", ".join(r["name"] for r in no_q),
            must=True,
        ),
        Check(
            key="holidays",
            label="Public holidays for the next 12 months",
            ok=holidays >= 8,
            detail=f"{holidays} loaded",
            must=True,
        ),
        Check(
            key="scheduler",
            label="Scheduler ticking",
            ok=tick_ok,
            detail=f"Last tick {last_tick or 'never'}",
            must=True,
        ),
        Check(
            key="objectives",
            label=f"Objectives for {q}",
            ok=objectives > 0 and krs > 0,
            detail=f"{objectives} objectives, {krs} key results",
            must=False,
        ),
        Check(
            key="tasks",
            label="Open work loaded",
            ok=open_tasks > 0,
            detail=f"{open_tasks} open tasks",
            must=False,
        ),
        Check(
            key="knowledge",
            label="Starting knowledge approved",
            ok=knowledge >= 10,
            detail=f"{knowledge} approved, {waiting} waiting for you",
            must=False,
        ),
        Check(
            key="demo",
            label="Training demo data removed",
            ok=demo == 0,
            detail="None loaded" if demo == 0 else f"{demo} demo records still loaded",
            must=True,
        ),
        Check(
            key="ai",
            label="AI switched on",
            ok=gateway.live(),
            detail="Key found" if gateway.live() else "No Anthropic key on the server",
            must=False,
        ),
    ]
    return Readiness(
        ready=all(c.ok for c in checks if c.must), checks=checks, go_live=date(2027, 3, 5)
    )


def _jsonable(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


@router.get("/export")
async def export(user: Founder, request: Request) -> Response:
    """Everything Imperium holds, as one JSON file, for Bimad's own backup."""
    out: dict[str, Any] = {"exported_at": clock.now_wat().isoformat(), "tables": {}}
    async with db.transaction() as conn:
        for t in EXPORT_TABLES:
            exists = await conn.fetchval("select to_regclass($1) is not null", t)
            if not exists:
                continue
            rows = await conn.fetch(f"select * from {t}")  # names from the fixed list above
            out["tables"][t] = [
                {k: _jsonable(r[k]) for k in r.keys() if k not in ("search",)} for r in rows
            ]
        await write_audit(
            conn,
            user.actor(request),
            "export.full",
            "export",
            None,
            after={"tables": len(out["tables"])},
        )
    name = f"imperium-export-{clock.now_wat().date().isoformat()}.json"
    return Response(
        content=json.dumps(out, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
