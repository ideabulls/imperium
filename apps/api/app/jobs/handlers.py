"""Scheduled job handlers. Each one is idempotent: running it twice for the
same day has the same effect as running it once."""

from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any

from app.core import db
from app.core.audit import SYSTEM, write_audit
from app.modules.checkins.engine import build_all
from app.modules.checkins.why import ask_unanswered

Handler = Callable[[dict[str, Any]], Awaitable[str]]


def _day(payload: dict[str, Any]) -> date:
    return date.fromisoformat(str(payload["day"]))


async def _working(d: date) -> bool:
    async with db.connection() as conn:
        return bool(await conn.fetchval("select core.is_working_day($1)", d))


async def build_checkins(payload: dict[str, Any]) -> str:
    d = _day(payload)
    if not await _working(d):
        return "not a working day"
    async with db.transaction() as conn:
        asked = await ask_unanswered(conn, d)
        n = await build_all(conn, d)
    return f"{n} check-ins built, {asked} questions added"


async def checkin_deadline(payload: dict[str, Any]) -> str:
    """10:30: L0 reminder to everyone who has not submitted. The AI analysis
    that also starts here arrives in Sprint 5."""
    d = _day(payload)
    if not await _working(d):
        return "not a working day"
    async with db.transaction() as conn:
        missing = await conn.fetch(
            """select c.id, c.user_id from work.checkins c
                where c.day = $1 and c.status = 'open'
                  and not exists (select 1 from core.notifications n
                                   where n.record_id = c.id and n.kind = 'checkin.reminder')""",
            d,
        )
        for m in missing:
            await conn.execute(
                """insert into core.notifications
                     (recipient_id, kind, record_type, record_id, title)
                   values ($1, 'checkin.reminder', 'checkin', $2,
                           'Your check-in was due at 10:30. Please submit it now.')""",
                m["user_id"],
                m["id"],
            )
    return f"{len(missing)} reminders"


async def _notify_once(conn, to, kind, record_type, record_id, title) -> bool:  # type: ignore[no-untyped-def]
    exists = await conn.fetchval(
        """select 1 from core.notifications
            where recipient_id = $1 and kind = $2 and record_id = $3
              and (created_at at time zone 'Africa/Lagos')::date
                  = (now() at time zone 'Africa/Lagos')::date""",
        to,
        kind,
        record_id,
    )
    if exists:
        return False
    await conn.execute(
        """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
           values ($1, $2, $3, $4, $5)""",
        to,
        kind,
        record_type,
        record_id,
        title,
    )
    return True


async def due_soon(payload: dict[str, Any]) -> str:
    """08:00: tasks with none of the owner's working days left before the due
    date. Runs only while task reminder emails are switched on."""
    from app.modules.email.outbox import is_on

    d = _day(payload)
    if not await _working(d):
        return "not a working day"
    n = 0
    async with db.transaction() as conn:
        if not await is_on(conn, "task_reminders"):
            return "switched off"
        for t in await conn.fetch(
            """select t.id, t.owner_id, t.number, t.title, t.due_on from work.tasks t
                 join core.users u on u.id = t.owner_id and u.status = 'active'
                where t.due_on > $1 and t.due_on <= $1::date + 60
                  and t.state in ('assigned', 'acknowledged', 'in_progress', 'blocked')
                  and core.works_on(t.owner_id, $1)
                  and not exists (
                    select 1 from generate_series($1::date + 1, t.due_on - 1, interval '1 day') g
                     where core.works_on(t.owner_id, g::date))""",
            d,
        ):
            n += await _notify_once(
                conn,
                t["owner_id"],
                "task.due_soon",
                "task",
                t["id"],
                f"Task #{t['number']} is due {t['due_on']:%d %b}: {t['title']}",
            )
    return f"{n} reminders"


async def _ideas(payload: dict[str, Any], kind: str, title: str) -> str:
    """Everyone at work today who has not shared an idea since Monday. Runs only
    while the weekly ideas email is switched on."""
    from app.modules.email.outbox import is_on

    d = _day(payload)
    n = 0
    async with db.transaction() as conn:
        if not await is_on(conn, "weekly_ideas"):
            return "switched off"
        for u in await conn.fetch(
            """select u.id from core.users u
                where u.status = 'active' and u.role <> 'founder' and core.works_on(u.id, $1)
                  and not exists (
                    select 1 from knowledge.hub_posts p
                     where p.author_id = u.id and p.kind = 'idea'
                       and (p.created_at at time zone 'Africa/Lagos')::date >= $2)""",
            d,
            d - timedelta(days=d.weekday()),
        ):
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title)
                   values ($1, $2, 'ideas', $3)""",
                u["id"],
                kind,
                title,
            )
            n += 1
    return f"{n} asked"


async def ideas_ask(payload: dict[str, Any]) -> str:
    return await _ideas(payload, "ideas.ask", "Share 1 or 2 ideas to grow Afroshine this week")


async def ideas_remind(payload: dict[str, Any]) -> str:
    return await _ideas(
        payload, "ideas.reminder", "Reminder: share an idea to grow Afroshine this week"
    )


async def email_exception(payload: dict[str, Any]) -> str:
    from app.modules.email.exceptions import job

    return await job(payload)


async def midday_reminders(payload: dict[str, Any]) -> str:
    """13:00: unread Daily Instructions and late task acknowledgements (L0)."""
    d = _day(payload)
    if not await _working(d):
        return "not a working day"
    n = 0
    async with db.transaction() as conn:
        for s in await conn.fetch(
            """select id, user_id from work.instruction_sheets
                where day = $1 and status = 'released' and read_at is null""",
            d,
        ):
            n += await _notify_once(
                conn,
                s["user_id"],
                "instructions.unread",
                "instructions",
                s["id"],
                "Please read and confirm today's Daily Instructions.",
            )
        for t in await conn.fetch(
            """select id, owner_id, number, title from work.tasks
                where state = 'assigned' and ack_due_at < now()"""
        ):
            n += await _notify_once(
                conn,
                t["owner_id"],
                "task.ack_reminder",
                "task",
                t["id"],
                f"Please acknowledge or push back task #{t['number']}: {t['title']}",
            )
    return f"{n} reminders"


async def afternoon_escalations(payload: dict[str, Any]) -> str:
    """16:00: instructions still unread go to Bimad (L1)."""
    d = _day(payload)
    if not await _working(d):
        return "not a working day"
    n = 0
    async with db.transaction() as conn:
        founder = await conn.fetchval(
            "select id from core.users where role = 'founder' and status = 'active' limit 1"
        )
        if founder is None:
            return "no founder"
        for s in await conn.fetch(
            """select s.id, u.full_name from work.instruction_sheets s
                 join core.users u on u.id = s.user_id
                where s.day = $1 and s.status = 'released' and s.read_at is null""",
            d,
        ):
            n += await _notify_once(
                conn,
                founder,
                "instructions.unread_l1",
                "instructions",
                s["id"],
                f"{s['full_name']} has not read today's Daily Instructions (16:00).",
            )
    return f"{n} escalations"


async def deadline_and_analysis(payload: dict[str, Any]) -> str:
    from app.modules.brief.engine import run_analysis

    first = await checkin_deadline(payload)
    if first == "not a working day":
        return first
    day = _day(payload)
    done = await run_analysis(day)
    # The Strategic Intelligence Note is a job of its own, so it never delays the brief.
    async with db.connection() as conn:
        await conn.execute(
            """insert into ops.jobs (kind, payload, max_attempts, idempotency_key)
               values ('strategy.note', $1, 1, $2) on conflict (idempotency_key) do nothing""",
            {"day": day.isoformat()},
            f"strategy_note:{day.isoformat()}",
        )
    return f"{first}; {done}"


async def escalations(payload: dict[str, Any]) -> str:
    from app.modules.escalations.engine import evaluate

    r = await evaluate(_day(payload))
    return f"opened {r['opened']}, raised {r['raised']}, resolved {r['resolved']}"


async def day_close(payload: dict[str, Any]) -> str:
    """18:00: missing Daily Logs are marked missed, then the escalation rules run."""
    from app.modules.dailylog.engine import mark_missed

    d = _day(payload)
    missed = 0
    if await _working(d):
        async with db.transaction() as conn:
            missed = await mark_missed(conn, d)
    return f"{missed} daily logs missed; {await escalations(payload)}"


async def dailylog_remind(payload: dict[str, Any]) -> str:
    from app.modules.dailylog.engine import remind

    d = _day(payload)
    if not await _working(d):
        return "not a working day"
    async with db.transaction() as conn:
        n = await remind(conn, d)
    return f"{n} reminders"


async def archive_remind(payload: dict[str, Any]) -> str:
    from app.modules.dailylog.files import archive_reminders

    async with db.transaction() as conn:
        n = await archive_reminders(conn, _day(payload))
    return f"{n} archive reminders"


async def kpi_snapshot(payload: dict[str, Any]) -> str:
    from app.modules.kpis.engine import snapshot

    async with db.transaction() as conn:
        n = await snapshot(conn, _day(payload))
    return f"{n} values"


async def midnight(payload: dict[str, Any]) -> str:
    """Close the previous day: open check-ins become missed."""
    yesterday = _day(payload) - timedelta(days=1)
    async with db.transaction() as conn:
        r = await conn.execute(
            "update work.checkins set status = 'missed' where day <= $1 and status = 'open'",
            yesterday,
        )
    return str(r)


async def audit_verify(payload: dict[str, Any]) -> str:
    from app.core.config import get_settings

    async with db.transaction() as conn:
        await conn.execute(
            "select set_config('imperium.audit_hash_key', $1, true)",
            get_settings().audit_hash_key or "",
        )
        broken = await conn.fetchval("select audit.verify_chain()")
        last = await conn.fetchval("select max(seq) from audit.events")
        await conn.execute(
            """insert into audit.integrity_checks (from_seq, to_seq, result, first_broken_seq)
               values (1, $1, $2::audit.check_result, $3)""",
            last,
            "ok" if broken is None else "broken",
            broken,
        )
        if broken is not None:
            await write_audit(
                conn,
                SYSTEM,
                "audit.chain_broken",
                "audit",
                None,
                after={"first_broken_seq": broken},
            )
    return "ok" if broken is None else f"broken at {broken}"


async def weekly_report(payload: dict[str, Any]) -> str:
    from app.modules.reports.engine import build_weekly, week_start_of

    return await build_weekly(week_start_of(_day(payload)))


async def learning_report(payload: dict[str, Any]) -> str:
    from app.modules.learning.engine import job

    return await job(_day(payload))


async def knowledge_review(payload: dict[str, Any]) -> str:
    """Tell the curator about approved knowledge that is due for review."""
    day = _day(payload)
    async with db.transaction() as conn:
        rows = await conn.fetch(
            """select id, title from knowledge.units
                where status = 'approved' and review_on = $1""",
            day,
        )
        curators = await conn.fetch(
            """select id from core.users where status = 'active'
                and (is_knowledge_curator or role = 'founder')"""
        )
        for r in rows:
            for c in curators:
                await conn.execute(
                    """insert into core.notifications (recipient_id, kind, record_type,
                           record_id, title)
                       values ($1, 'knowledge.review', 'knowledge_unit', $2, $3)""",
                    c["id"],
                    r["id"],
                    f"Knowledge due for review: {r['title']}",
                )
    return f"{len(rows)} due for review"


async def export_note(payload: dict[str, Any]) -> str:
    """Sunday export: the export is downloaded on demand from Go-live; remind Bimad weekly."""
    async with db.transaction() as conn:
        founder = await conn.fetchval(
            "select id from core.users where role = 'founder' and status = 'active' limit 1"
        )
        if founder:
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title)
                   values ($1, 'export.reminder', 'export',
                           'Weekly backup: download the full export from Go-live')""",
                founder,
            )
    return "reminded"


async def sales_research(payload: dict[str, Any]) -> str:
    from app.modules.sales.engine import run_daily_research

    return await run_daily_research(_day(payload))


async def sales_research_one(payload: dict[str, Any]) -> str:
    from app.modules.sales.engine import research_one_job

    return await research_one_job(payload)


async def sales_discover(payload: dict[str, Any]) -> str:
    from app.modules.sales.engine import weekly_discover

    return await weekly_discover(_day(payload))


async def sales_collect(payload: dict[str, Any]) -> str:
    from app.modules.sales.engine import collect_and_push

    return await collect_and_push(_day(payload))


async def sales_push(payload: dict[str, Any]) -> str:
    from app.modules.sales.engine import push_approved

    return await push_approved()


async def strategy_propose(payload: dict[str, Any]) -> str:
    from app.modules.strategy.engine import job

    return await job(payload)


async def memory_schedule(payload: dict[str, Any]) -> str:
    from app.modules.learning.memory import schedule_job

    return await schedule_job(_day(payload))


async def memory_run(payload: dict[str, Any]) -> str:
    from app.modules.learning.memory import run_job

    return await run_job(payload)


async def strategy_review(payload: dict[str, Any]) -> str:
    from app.modules.strategy.review import job as run_job

    return await run_job(payload)


async def strategy_test(payload: dict[str, Any]) -> str:
    from app.modules.strategy.cases import job as run_job

    return await run_job(payload)


async def strategy_note(payload: dict[str, Any]) -> str:
    from app.modules.strategy.note import job as run_job

    return await run_job(payload)


async def plan_generate(payload: dict[str, Any]) -> str:
    from app.modules.plans.engine import generate_job

    return await generate_job(payload)


async def plan_item(payload: dict[str, Any]) -> str:
    from app.modules.plans.engine import item_job

    return await item_job(payload)


async def tasks_person(payload: dict[str, Any]) -> str:
    from app.modules.plans.tasks import person_job

    return await person_job(payload)


async def tasks_again(payload: dict[str, Any]) -> str:
    from app.modules.plans.tasks import again_job

    return await again_job(payload)


async def tasks_realign(payload: dict[str, Any]) -> str:
    from app.modules.plans.tasks import realign_job

    return await realign_job(payload)


async def plan_activate(payload: dict[str, Any]) -> str:
    from app.modules.plans.engine import activate_job

    return await activate_job(payload)


HANDLERS: dict[str, Handler] = {
    "strategy.note": strategy_note,
    "strategy.test": strategy_test,
    "strategy.review": strategy_review,
    "plan.generate": plan_generate,
    "plan.item": plan_item,
    "plan.activate": plan_activate,
    "tasks.person": tasks_person,
    "tasks.again": tasks_again,
    "tasks.realign": tasks_realign,
    "memory.schedule": memory_schedule,
    "memory.run": memory_run,
    "strategy.propose": strategy_propose,
    "sales.research": sales_research,
    "sales.research_one": sales_research_one,
    "sales.discover": sales_discover,
    "sales.collect": sales_collect,
    "sales.push": sales_push,
    "export.full": export_note,
    "report.weekly": weekly_report,
    "learning.weekly": learning_report,
    "brain.review_dates": knowledge_review,
    "checkin.build": build_checkins,
    "analysis.start": deadline_and_analysis,
    "day.midnight": midnight,
    "escalation.date_rules": escalations,
    "day.close": day_close,
    "dailylog.remind": dailylog_remind,
    "dailylog.archive_remind": archive_remind,
    "kpi.snapshot": kpi_snapshot,
    "reminders.due_soon": due_soon,
    "ideas.ask": ideas_ask,
    "ideas.remind": ideas_remind,
    "email.exception": email_exception,
    "reminders.midday": midday_reminders,
    "reminders.afternoon": afternoon_escalations,
    "audit.verify": audit_verify,
}
