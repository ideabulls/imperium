"""Training demo data. Bimad loads it with one click and removes it with one click.
Demo rows use the real staff accounts, start with "[Demo]", and are listed in
ops.demo_records so removal touches nothing else."""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder

router = APIRouter(prefix="/demo", tags=["golive"])

D = "[Demo] "


class Demo:
    def __init__(self, conn: asyncpg.Connection, by: UUID) -> None:
        self.conn = conn
        self.by = by
        self.n = 0

    async def track(self, table: str, rid: UUID) -> UUID:
        await self.conn.execute(
            "insert into ops.demo_records (table_name, record_id) values ($1, $2)", table, rid
        )
        self.n += 1
        return rid

    async def add(self, table: str, sql: str, *args: Any) -> UUID:
        rid: UUID = await self.conn.fetchval(sql, *args)
        return await self.track(table, rid)


def _workday(d: date, back: int) -> date:
    while back > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            back -= 1
    return d


async def load_demo(conn: asyncpg.Connection, by: UUID) -> int:
    staff = await conn.fetch(
        """select id, full_name, is_coordinator, is_knowledge_curator from core.users
            where status = 'active' and role <> 'founder' order by full_name"""
    )
    if not staff:
        raise ApiError(409, "no_staff", "Create staff accounts first")

    # pick people for the roles in the story; fall back round-robin
    def who(pred: str, i: int) -> asyncpg.Record:
        for s in staff:
            if pred and pred in s["full_name"].lower():
                return s
        return staff[i % len(staff)]

    queen, abdul, joy = who("queen", 0), who("abdul", 1), who("joy", 2)
    yusuf, hussain = who("yusuf", 3), who("hussain", 4)
    today = clock.now_wat().date()
    q = f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    dm = Demo(conn, by)

    async def objective(title: str, owner: asyncpg.Record, krs: list[tuple[Any, ...]]) -> UUID:
        oid = await dm.add(
            "work.objectives",
            """insert into work.objectives (quarter, title, description, owner_id, sort_order,
                   created_by) values ($1, $2, $3, $4, 90, $5) returning id""",
            q,
            D + title,
            "Training example. Remove from Go-live before launch.",
            owner["id"],
            by,
        )
        for i, (t, s, tgt, cur, unit, st) in enumerate(krs):
            await dm.add(
                "work.key_results",
                """insert into work.key_results (objective_id, title, start_value, target_value,
                       current_value, unit, status, sort_order, updated_by)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9) returning id""",
                oid,
                t,
                s,
                tgt,
                cur,
                unit,
                st,
                i,
                by,
            )
        return oid

    gov = await objective(
        "Win 3 new government clients",
        abdul,
        [
            ("Signed contracts", 0, 3, 1, "deals", "at_risk"),
            ("Ministry meetings held", 0, 12, 7, "meetings", "on_track"),
        ],
    )
    cash = await objective(
        "Collect all invoices older than 60 days",
        queen,
        [
            ("Overdue amount collected", 0, 100, 45, "%", "on_track"),
        ],
    )
    await objective(
        "Launch the client portal",
        hussain,
        [
            ("Portal features live", 0, 5, 2, "features", "off_track"),
        ],
    )

    async def task(
        title: str,
        owner: asyncpg.Record,
        state: str,
        due: date | None,
        obj: UUID | None = None,
        size: str = "medium",
        priority: str = "normal",
        extra: dict[str, Any] | None = None,
        meeting: UUID | None = None,
    ) -> UUID:
        e = extra or {}
        tid = await dm.add(
            "work.tasks",
            """insert into work.tasks (title, description, definition_of_done, owner_id, priority,
                   effort_size, due_on, original_due_on, state, assigned_at, ack_due_at,
                   acknowledged_at, blocked_reason, pushback_reason, done_at, proof, slip_count,
                   source, objective_id, meeting_id, created_by)
               values ($1, 'Training example.', $2, $3, $4::work.task_priority,
                       $5::work.effort_size, $6, $7, $8::work.task_state,
                       case when $8 = 'suggested' then null else now() - interval '2 days' end,
                       now() + interval '2 hours',
                       case when $8 in ('acknowledged','in_progress','blocked','done')
                            then now() - interval '1 day' end,
                       $9, $10, case when $8 = 'done' then now() - interval '3 hours' end,
                       $11, $12, $13, $14, $15, $16) returning id""",
            D + title,
            e.get("dod"),
            owner["id"],
            priority,
            size,
            due,
            e.get("original", due),
            state,
            e.get("blocked"),
            e.get("pushback"),
            e.get("proof"),
            e.get("slips", 0),
            "meeting" if meeting else "founder",
            obj,
            meeting,
            by,
        )
        await conn.execute(
            """insert into work.task_events (task_id, actor_id, kind, to_state, note)
               values ($1, $2, 'created', $3::work.task_state, 'Demo data')""",
            tid,
            by,
            state,
        )
        return tid

    await task(
        "Send Lagos State ICT pilot proposal",
        abdul,
        "in_progress",
        today + timedelta(days=2),
        gov,
        "large",
        "high",
        {"dod": "Proposal PDF sent"},
    )
    await task(
        "Book meeting with Ministry of Health procurement",
        abdul,
        "assigned",
        today + timedelta(days=5),
        gov,
        "small",
    )
    await task(
        "Follow up Kano State on unsigned contract",
        abdul,
        "acknowledged",
        _workday(today, 3),
        gov,
        "small",
        "high",
        {"original": _workday(today, 8), "slips": 2},
    )
    await task(
        "Chase Zenith Logistics invoice INV-1042",
        queen,
        "in_progress",
        _workday(today, 2),
        cash,
        "small",
        "urgent",
    )
    await task(
        "Reconcile December vendor payments",
        queen,
        "blocked",
        today + timedelta(days=3),
        cash,
        "medium",
        "normal",
        {"blocked": "Waiting for the bank statement from Access Bank"},
    )
    await task(
        "Renew immigration papers for the visiting engineer",
        queen,
        "pushed_back",
        today + timedelta(days=1),
        None,
        "medium",
        "high",
        {"pushback": "Need the passport copy first; can we move this to next week?"},
    )
    await task(
        "Write the Q1 events calendar",
        joy,
        "done",
        today,
        None,
        "medium",
        "normal",
        {
            "dod": "Calendar shared with the team",
            "proof": "Shared in the Hub with dates for 6 events",
        },
    )
    await task(
        "Update the staff handbook leave section",
        joy,
        "assigned",
        today + timedelta(days=7),
        None,
        "small",
    )
    await task(
        "Prepare portal demo for Lagos State",
        hussain,
        "in_progress",
        today + timedelta(days=4),
        gov,
        "large",
        "high",
    )
    await task(
        "Fix login timeout on the client portal",
        hussain,
        "done",
        _workday(today, 1),
        None,
        "small",
        "high",
        {"proof": "Deployed; tested on three phones"},
    )
    await task(
        "Delivery plan for the Abuja installation",
        yusuf,
        "acknowledged",
        today + timedelta(days=6),
        None,
        "large",
    )
    await task(
        "Weekly status report to Kano State", yusuf, "assigned", _workday(today, 1), gov, "small"
    )

    meet = await dm.add(
        "work.meetings",
        """insert into work.meetings (title, held_on, kind, counterpart, attendee_ids, summary,
               objective_id, created_by)
           values ($1, $2, 'client', 'Lagos State ICT Agency', $3, $4, $5, $6) returning id""",
        D + "Client visit: Lagos State ICT Agency",
        _workday(today, 1),
        [abdul["id"], hussain["id"]],
        "They like the portal. They want a 2-week pilot in February and a price for 20 offices.",
        gov,
        abdul["id"],
    )
    await task(
        "Send price for 20 offices",
        abdul,
        "suggested",
        today + timedelta(days=3),
        gov,
        "small",
        meeting=meet,
    )
    await task(
        "Set up pilot environment for Lagos State",
        hussain,
        "suggested",
        today + timedelta(days=10),
        gov,
        "large",
        meeting=meet,
    )
    await dm.add(
        "work.decisions",
        """insert into work.decisions (title, decision, reason, decided_on, status, meeting_id,
               objective_id, created_by)
           values ($1, 'Offer Lagos State a free 2-week pilot', 'Gets us in the door before the
           budget cycle', $2, 'proposed', $3, $4, $5) returning id""",
        D + "Free pilot for Lagos State",
        _workday(today, 1),
        meet,
        gov,
        abdul["id"],
    )
    await dm.add(
        "work.decisions",
        """insert into work.decisions (title, decision, reason, decided_on, status, created_by,
               confirmed_by, confirmed_at)
           values ($1, 'No discount above 10% without Bimad', 'Protect margins', $2, 'active',
                   $3, $3, now()) returning id""",
        D + "Discount limit",
        _workday(today, 5),
        by,
    )

    post = await dm.add(
        "knowledge.hub_posts",
        """insert into knowledge.hub_posts (author_id, kind, title, body, tags)
           values ($1, 'lesson', $2, $3, '{government,visits}') returning id""",
        abdul["id"],
        D + "Ministry gate asked for an introduction letter",
        "At the Ministry of Health they did not let me in without a signed introduction letter on "
        "our letterhead. Lost half a day. Always carry one.",
    )
    await conn.execute(
        "insert into knowledge.hub_comments (post_id, author_id, body) values ($1, $2, $3)",
        post,
        queen["id"],
        "I keep signed copies in the admin file. Ask me before any visit.",
    )
    await dm.add(
        "knowledge.hub_posts",
        """insert into knowledge.hub_posts (author_id, kind, title, body, tags)
           values ($1, 'happening', $2, $3, '{events}') returning id""",
        joy["id"],
        D + "Tech Expo Lagos dates confirmed",
        "Tech Expo Lagos is on 18-19 March. Booth booking closes 15 February.",
    )
    for kind, title, body, status in [
        (
            "procedure",
            "Invoice approval steps",
            "Queen checks the invoice against the contract, Bimad signs, then Queen sends it to "
            "the client and logs it in the Invoicing system.",
            "approved",
        ),
        (
            "policy",
            "Discount limit",
            "No discount above 10% without Bimad's written approval.",
            "approved",
        ),
        (
            "lesson",
            "Bring an introduction letter to ministries",
            "Carry a signed introduction letter on letterhead to every government office.",
            "submitted",
        ),
        (
            "fact",
            "Office generator schedule",
            "The generator runs 08:00-18:00 on working days. Diesel is ordered every Monday.",
            "submitted",
        ),
    ]:
        await dm.add(
            "knowledge.units",
            """insert into knowledge.units (kind, title, body, status, proposed_by, curated_by,
                   curated_at, approved_by, approved_at)
               values ($1, $2, $3, $4, $5, $5, now(),
                       case when $4 = 'approved' then $6::uuid end,
                       case when $4 = 'approved' then now() end) returning id""",
            kind,
            D + title,
            body,
            status,
            joy["id"],
            by,
        )
    await dm.add(
        "knowledge.gaps",
        """insert into knowledge.gaps (question, raised_by) values ($1, $2) returning id""",
        D + "What is our company VAT number?",
        queen["id"],
    )

    for user, text, cap in [
        (
            abdul,
            "Call Lagos State today to confirm the pilot dates before sending the price.",
            "instruction.item",
        ),
        (queen, "What did Access Bank say about the December statement?", "followup.question"),
    ]:
        dbody: dict[str, str] = (
            {
                "user_id": str(user["id"]),
                "day": today.isoformat(),
                "kind": "focus",
                "text": D + text,
            }
            if cap == "instruction.item"
            else {"user_id": str(user["id"]), "question": D + text}
        )
        await dm.add(
            "ai.drafts",
            """insert into ai.drafts (capability_key, subject_user_id, risk, review_window, title,
                   body, rationale)
               values ($1, $2, 'low', 1, $3, $4, 'Demo item for training') returning id""",
            cap,
            user["id"],
            "Daily Instructions line" if cap == "instruction.item" else "Follow-up question",
            dbody,
        )

    monday = today - timedelta(days=today.weekday())
    for user, outcome, obj in [
        (abdul, "Lagos State pilot proposal sent and discussed", gov),
        (queen, "Zenith and two other overdue invoices paid", cash),
    ]:
        exists = await conn.fetchval(
            "select 1 from work.weekly_commitments where user_id = $1 and week_start = $2 "
            "and rank = 1",
            user["id"],
            monday,
        )
        if not exists:
            await dm.add(
                "work.weekly_commitments",
                """insert into work.weekly_commitments (user_id, week_start, rank, outcome,
                       objective_id) values ($1, $2, 1, $3, $4) returning id""",
                user["id"],
                monday,
                D + outcome,
                obj,
            )
    return dm.n


DELETE_ORDER = [
    "ai.drafts",
    "knowledge.gaps",
    "knowledge.units",
    "knowledge.hub_posts",
    "work.decisions",
    "work.tasks",
    "work.meetings",
    "work.weekly_commitments",
    "work.key_results",
    "work.objectives",
]


async def clear_demo(conn: asyncpg.Connection) -> int:
    ids: dict[str, list[UUID]] = {t: [] for t in DELETE_ORDER}
    for r in await conn.fetch("select table_name, record_id from ops.demo_records"):
        ids.setdefault(r["table_name"], []).append(r["record_id"])
    every = [i for v in ids.values() for i in v]
    if not every:
        return 0
    x = conn.execute
    # let go of links from real records to demo records
    await x(
        "update ai.approved_answers set source_draft_id = null where source_draft_id = any($1)",
        ids["ai.drafts"],
    )
    await x(
        "update knowledge.questions set draft_id = null where draft_id = any($1)", ids["ai.drafts"]
    )
    for t in ("work.instruction_items", "work.followups"):
        await x(f"update {t} set draft_id = null where draft_id = any($1)", ids["ai.drafts"])
        await x(f"update {t} set task_id = null where task_id = any($1)", ids["work.tasks"])
    await x(
        "update knowledge.gaps set unit_id = null where unit_id = any($1)", ids["knowledge.units"]
    )
    await x(
        "update knowledge.units set source_post_id = null where source_post_id = any($1)",
        ids["knowledge.hub_posts"],
    )
    for t in ("work.tasks", "work.decisions"):
        await x(
            f"update {t} set meeting_id = null where meeting_id = any($1)", ids["work.meetings"]
        )
    for t in (
        "work.tasks",
        "work.weekly_commitments",
        "work.decisions",
        "work.meetings",
        "knowledge.hub_posts",
    ):
        await x(
            f"update {t} set objective_id = null where objective_id = any($1)",
            ids["work.objectives"],
        )
    await x("delete from work.escalations where record_id = any($1)", every)
    await x("delete from core.notifications where record_id = any($1)", every)
    for t in DELETE_ORDER:
        if ids[t]:
            await x(f"delete from {t} where id = any($1)", ids[t])  # names from fixed list
    await x("delete from ops.demo_records")
    return len(every)


@router.get("")
async def status(_: Founder) -> dict[str, int]:
    async with db.connection() as conn:
        return {"records": await conn.fetchval("select count(*) from ops.demo_records")}


@router.post("/load")
async def load(user: Founder, request: Request) -> dict[str, int]:
    async with db.transaction() as conn:
        if await conn.fetchval("select count(*) from ops.demo_records"):
            raise ApiError(409, "loaded", "Demo data is already loaded. Remove it first.")
        n = await load_demo(conn, user.id)
        await write_audit(
            conn, user.actor(request), "demo.loaded", "demo", None, after={"records": n}
        )
    return {"records": n}


@router.post("/clear")
async def clear(user: Founder, request: Request) -> dict[str, int]:
    async with db.transaction() as conn:
        n = await clear_demo(conn)
        await write_audit(
            conn, user.actor(request), "demo.removed", "demo", None, after={"records": n}
        )
    return {"removed": n}
