"""Automatic emails. After each scheduler run, the in-app notifications of the
switched-on categories become emails, and waiting emails are sent. The
workflows that write those notifications know nothing about email.

Nothing here writes text or calls Claude: the words are fixed templates, or
what Bimad released or approved."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from app.core import clock, db
from app.core.audit import SYSTEM, Actor, write_audit
from app.modules.email import service, templates
from app.modules.email.service import Item
from app.modules.email.templates import Mail

log = structlog.get_logger()

AUTOMATIC = "automatic"
# The notifications that can become an email, and the switch they belong to.
# An escalation belongs to one by its rule and by who receives it.
CATEGORY = {
    "instructions.released": "daily_instructions",
    "instructions.added": "daily_instructions",
    "instruction.special": "special_instructions",
    "task.assigned": "new_tasks",
    "task.approve": "new_tasks",
    "task.ack_reminder": "task_reminders",
    "task.due_soon": "task_reminders",
    "checkin.reminder": "missed_checkins",
    "brief.ready": "chairman_brief",
    "report.weekly": "weekly_report",
    "ideas.ask": "weekly_ideas",
    "ideas.reminder": "weekly_ideas",
    "escalation": "",
}
OWN_RULES = {
    "task_overdue": "overdue_tasks",
    "task_ack_late": "task_reminders",
    "task_blocked": "task_reminders",
    "checkin_missed": "missed_checkins",
    "daily_log_missed": "missed_checkins",
}
# For Bimad only: each is emailed once, however often it is prepared again, and at
# any hour, because the weekly report is ready on Friday evening for Saturday.
REPORTS = ("chairman_brief", "weekly_report")
# Never joined with others.
PER_RECORD = ("daily_instructions", "special_instructions", *REPORTS)
FOR_BIMAD = ("escalations", *REPORTS)
WORKING = ("assigned", "acknowledged", "in_progress", "blocked")
OPENS, CLOSES = 8, 18  # people are emailed in working hours only (WAT)
EXPIRE_DAYS = 5  # long enough for a weekend with public holidays
PER_RUN = 20  # Zoho allows 30 requests a minute
STUCK_MINUTES = 5
HELD_MINUTES = 30  # how long an exception waits for Claude before the template goes

# An event with the live state of what it is about.
_EVENTS = """
select n.id, n.kind, n.record_type, n.record_id, n.source_id, n.title, n.created_at,
       n.recipient_id, u.full_name, u.work_email, u.role::text as role,
       e.rule_key, e.level, e.status as esc_status, e.title as esc_title, e.detail,
       e.subject_user_id, su.full_name as subject_name,
       t.id as task_id, t.number, t.title as task_title, t.state::text as state, t.owner_id,
       t.due_on, t.original_due_on, t.slip_count, t.definition_of_done,
       c.status::text as checkin_status, c.day as checkin_day,
       b.day as brief_day, b.status as brief_status, w.week_start, w.reviewed_at as week_reviewed,
       n.kind like 'ideas.%'
         and n.created_at > now() - case when n.kind = 'ideas.reminder' then interval '1 day'
                                         else interval '3 days' end
         and not exists (select 1 from knowledge.hub_posts p
                          where p.author_id = n.recipient_id and p.kind = 'idea'
                            and p.created_at >= date_trunc('week', n.created_at, 'Africa/Lagos'))
         as idea_wanted,
       exists (select 1 from ops.email_messages m
                 join core.notifications x on x.id = any(m.notification_ids)
                where x.source_id = n.source_id and x.recipient_id = n.recipient_id
                  and not n.id = any(m.notification_ids)) as told_before,
       exists (select 1 from work.escalations p
                where p.rule_key = e.rule_key and p.record_id = e.record_id
                  and p.opened_at < e.opened_at) as happened_before
  from core.notifications n
  join core.users u on u.id = n.recipient_id
  left join work.escalations e on e.id = n.source_id
  left join core.users su on su.id = e.subject_user_id
  left join work.tasks t on n.record_type = 'task' and t.id = n.record_id
  left join work.checkins c on n.record_type = 'checkin' and c.id = n.record_id
  left join work.briefs b on n.record_type = 'brief' and b.id = n.record_id
  left join work.weekly_reports w on n.record_type = 'weekly_report' and w.id = n.record_id
"""


def category_of(e: asyncpg.Record) -> str | None:
    if e["kind"] != "escalation":
        return CATEGORY.get(e["kind"])
    if e["rule_key"] is None:
        return None
    if e["recipient_id"] == e["subject_user_id"] and e["rule_key"] in OWN_RULES:
        return OWN_RULES[e["rule_key"]]
    return "escalations"


def still_true(e: asyncpg.Record, today: date) -> bool:
    """False once there is nothing left to say, such as a reminder for a task now done."""
    if e["kind"] == "escalation":
        if e["esc_status"] != "open":
            return False
        if e["rule_key"].startswith("task_") and e["state"] not in (*WORKING, "pushed_back"):
            return False
        if category_of(e) == "escalations":
            return True
        return {
            "task_overdue": e["state"] in WORKING and bool(e["due_on"] and e["due_on"] < today),
            "task_ack_late": e["state"] == "assigned",
            "task_blocked": e["state"] == "blocked",
        }.get(e["rule_key"], True) and e["owner_id"] in (None, e["recipient_id"])
    if e["kind"] == "brief.ready":  # not once Bimad has read it
        return bool(e["brief_day"] == today and e["brief_status"] != "reviewed")
    if e["kind"] == "report.weekly":
        return bool(
            e["week_start"]
            and e["week_reviewed"] is None
            and today - e["week_start"] < timedelta(days=9)  # until the Tuesday after
        )
    if e["kind"].startswith("ideas."):
        return bool(e["idea_wanted"])
    if e["kind"] == "checkin.reminder":
        return bool(e["checkin_status"] == "open" and e["checkin_day"] == today)
    if e["record_type"] == "task":
        if e["owner_id"] != e["recipient_id"]:
            return False
        if e["kind"] == "task.due_soon":
            return e["state"] in WORKING and bool(e["due_on"] and e["due_on"] >= today)
        return bool(e["state"] == "assigned")
    return True


def is_exception(e: asyncpg.Record) -> bool:
    """The same task late again, or a problem at the highest level: Claude words it."""
    if e["kind"] != "escalation" or category_of(e) == "escalations":
        return False
    again = e["rule_key"] == "task_overdue" and (e["slip_count"] or e["happened_before"])
    return bool(e["level"] >= 3 or again)


async def _daily(conn: asyncpg.Connection, name: str, record_id: UUID, added: bool) -> Mail | None:
    day = await conn.fetchval(
        "select day from work.instruction_sheets where id = $1 and status = 'released'", record_id
    )
    if day is None:
        return None
    items = await conn.fetch(
        """select i.kind, i.text, i.added_after_release, t.number
             from work.instruction_items i left join work.tasks t on t.id = i.task_id
            where i.sheet_id = $1 order by i.sort_order, i.created_at""",
        record_id,
    )
    return templates.daily(
        name,
        day,
        [
            Item(
                templates.LABEL[i["kind"]]
                + (f" #{i['number']}" if i["number"] else "")
                + (" (added later)" if added and i["added_after_release"] else ""),
                i["text"],
            )
            for i in items
        ],
        added,
    )


async def _report(conn: asyncpg.Connection, category: str, name: str, record_id: UUID) -> Mail:
    """Filled from the finished report: nothing is written or judged here."""
    waiting = await conn.fetchval("select count(*) from ai.drafts where status = 'draft'")
    if category == "chairman_brief":
        r = await conn.fetchrow(
            "select day, headline, sections from work.briefs where id = $1", record_id
        )
        sections = r["sections"] or []
        decisions = [
            templates.line(i) for s in sections if s["key"] == "decisions" for i in s["items"]
        ]
        return templates.report(
            category, name, r["day"], r["headline"], sections, decisions, waiting
        )
    r = await conn.fetchrow(
        "select week_start, headline, sections from work.weekly_reports where id = $1", record_id
    )
    # Its own "decisions" are the ones already made; these still need Bimad.
    proposed = await conn.fetch(
        "select title from work.decisions where status = 'proposed' order by created_at"
    )
    return templates.report(
        category,
        name,
        r["week_start"],
        r["headline"],
        r["sections"] or [],
        [f"Confirm decision: {d['title']}" for d in proposed],
        waiting,
    )


async def build(
    conn: asyncpg.Connection, category: str, events: list[asyncpg.Record]
) -> Mail | None:
    """The email for these events as things stand now, or None if nothing is
    left to say. Also used just before sending, so a late email is never stale."""
    today = clock.now_wat().date()
    events = [e for e in events if still_true(e, today)]
    if not events:
        return None
    first = events[0]
    name = first["full_name"]
    if category == "daily_instructions":
        added = all(e["kind"] == "instructions.added" for e in events)
        return await _daily(conn, name, first["record_id"], added)
    if category == "special_instructions":
        s = await conn.fetchrow(
            "select subject, text, task_id from work.special_instructions where id = $1",
            first["record_id"],
        )
        if s is None:
            return None
        path = f"/tasks/{s['task_id']}?answer=delay" if s["task_id"] else None
        return templates.special(name, s["subject"], s["text"], path)
    if category in REPORTS:
        return await _report(conn, category, name, first["record_id"])
    if category == "weekly_ideas":
        return templates.ideas(name, any(e["kind"] == "ideas.reminder" for e in events))
    # The newest word on each task or problem.
    by_record = {
        (e["source_id"] if category == "escalations" else None)
        or e["task_id"]
        or e["source_id"]
        or e["record_id"]: e
        for e in events
    }
    return templates.listed(
        category, name, [templates.item(category, e) for e in by_record.values()]
    )


async def _switches(conn: asyncpg.Connection) -> dict[str, asyncpg.Record]:
    return {r["key"]: r for r in await conn.fetch("select * from ops.email_switches")}


def _allowed(sw: dict[str, asyncpg.Record], category: str, user_id: UUID) -> bool:
    auto = sw[AUTOMATIC]
    return bool(
        auto["is_on"]
        and category in sw
        and sw[category]["is_on"]
        and auto["only_user_id"] in (None, user_id)
    )


async def is_on(conn: asyncpg.Connection, category: str) -> bool:
    return bool(
        await conn.fetchval(
            "select bool_and(is_on) from ops.email_switches where key = any($1)",
            [AUTOMATIC, category],
        )
    )


async def _at_work(conn: asyncpg.Connection, user_id: UUID, now: datetime) -> bool:
    return OPENS <= now.hour < CLOSES and bool(
        await conn.fetchval("select core.works_on($1, $2)", user_id, now.date())
    )


async def collect() -> int:
    """Turn new notifications into waiting emails. While a person is not at
    work theirs are left alone, so what waited overnight goes out as one."""
    now = clock.now_wat()
    n = 0
    async with db.transaction() as conn:
        # Two scheduler runs at once must not both pick up the same event.
        await conn.execute("select pg_advisory_xact_lock(hashtext('imperium.email.collect'))")
        sw = await _switches(conn)
        if not sw[AUTOMATIC]["is_on"]:
            return 0
        rows = await conn.fetch(
            _EVENTS
            + """
            where n.kind = any($1) and n.created_at >= $2 
              and (n.record_id is not null or n.kind like 'ideas.%')
              and n.created_at > now() - make_interval(days => $3 + 2)
              and u.status = 'active'
              and not exists (select 1 from ops.demo_records d
                               where d.record_id in (n.record_id, n.source_id))
              and not exists (select 1 from ops.email_messages m
                               where n.id = any(m.notification_ids))
            order by n.created_at, n.id""",
            list(CATEGORY),
            sw[AUTOMATIC]["on_since"],
            EXPIRE_DAYS,
        )
        old = await conn.fetchval("select now() - make_interval(days => $1)", EXPIRE_DAYS)
        groups: dict[tuple[Any, ...], list[asyncpg.Record]] = defaultdict(list)
        for e in rows:
            category = category_of(e)
            if not category or not _allowed(sw, category, e["recipient_id"]):
                continue
            if e["created_at"] < sw[category]["on_since"]:
                continue
            if e["role"] == "founder" and category not in FOR_BIMAD:
                continue
            if category in REPORTS and e["told_before"]:
                continue
            # The person hears once about a problem of their own, and again only at the top.
            own = e["kind"] == "escalation" and category != "escalations"
            if own and e["told_before"] and e["level"] < 3:
                continue
            exception = is_exception(e) and _allowed(sw, "special_instructions", e["recipient_id"])
            alone = (
                e["record_id"] if category in PER_RECORD else e["source_id"] if exception else None
            )
            expired = e["created_at"] < old
            groups[(category, e["recipient_id"], alone, exception, expired)].append(e)
        for (category, user_id, _, exception, expired), events in groups.items():
            if not expired and category not in REPORTS and not await _at_work(conn, user_id, now):
                continue
            mail = await build(conn, category, events)
            why = "Waited too long to be sent" if expired else None
            if mail is None:
                mail, why = Mail(events[0]["title"], ""), "No longer needed"
            status = "skipped" if why else "held" if exception else "waiting"
            e = events[-1]
            mid = await conn.fetchval(
                """insert into ops.email_messages (category, dedupe_key, recipient_id,
                       to_address, subject, body_html, record_type, record_id,
                       notification_ids, status, last_error)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) returning id""",
                category,
                f"notification:{events[0]['id']}",
                user_id,
                e["work_email"],
                mail.subject[:300],
                mail.html,
                e["record_type"],
                e["record_id"],
                [x["id"] for x in events],
                status,
                why,
            )
            if status == "held":
                await conn.execute(
                    """insert into ops.jobs (kind, payload, max_attempts, idempotency_key)
                       values ('email.exception', $1, 1, $2)""",
                    {"message_id": str(mid)},
                    f"email.exception:{mid}",
                )
            n += 0 if why else 1
    return n


async def events_of(conn: asyncpg.Connection, message_id: UUID) -> list[asyncpg.Record]:
    return list(
        await conn.fetch(
            _EVENTS
            + """ where n.id = any((select notification_ids from ops.email_messages
                                    where id = $1)::uuid[]) order by n.created_at, n.id""",
            message_id,
        )
    )


async def _claim(seen: list[UUID], only: UUID | None = None) -> asyncpg.Record | None:
    """Take the next waiting email, or skip it if it should no longer go out.
    `only` is Bimad's own resend, which does not wait for working hours."""
    async with db.transaction() as conn:
        m = await conn.fetchrow(
            """select m.id, m.category, m.recipient_id, u.status::text as user_status,
                      m.queued_at < now() - make_interval(days => $3) as expired
                 from ops.email_messages m join core.users u on u.id = m.recipient_id
                where m.status = 'waiting' and m.next_attempt_at <= now()
                  and m.id <> all($1) and ($2::uuid is null or m.id = $2)
                order by m.next_attempt_at limit 1 for update of m skip locked""",
            seen,
            only,
            EXPIRE_DAYS,
        )
        if m is None:
            return None
        why = None
        if m["user_status"] != "active":
            why = "The person is no longer active"
        elif not _allowed(await _switches(conn), m["category"], m["recipient_id"]):
            why = "This kind of email is switched off"
        elif m["expired"]:
            why = "Waited too long to be sent"
        elif (
            only is None
            and m["category"] not in REPORTS
            and not await _at_work(conn, m["recipient_id"], clock.now_wat())
        ):
            return m
        mail = None if why else await build(conn, m["category"], await events_of(conn, m["id"]))
        if not why and mail is None:
            why = "No longer needed"
        await conn.execute(
            """update ops.email_messages
                  set status = $2, last_error = $3, next_attempt_at = now(),
                      subject = coalesce($4, subject), body_html = coalesce($5, body_html)
                where id = $1""",
            m["id"],
            "skipped" if why else "sending",
            why,
            mail.subject[:300] if mail else None,
            mail.html if mail else None,
        )
        return m


async def _is_sending(message_id: UUID) -> bool:
    async with db.connection() as conn:
        return bool(
            await conn.fetchval(
                "select status = 'sending' from ops.email_messages where id = $1", message_id
            )
        )


async def ready() -> bool:
    if service.missing_settings():
        return False
    async with db.connection() as conn:
        return bool(
            await conn.fetchval(
                """select refresh_token_enc is not null and not needs_reconnect
                     from ops.email_connection"""
            )
        )


async def close_stuck() -> None:
    """The service stopped in the middle of a send: the email may have gone,
    so it is not sent again by itself. An exception Claude never got to
    goes out with the template."""
    async with db.transaction() as conn:
        for r in await conn.fetch(
            """update ops.email_messages m
                  set status = 'unconfirmed', last_error = 'Imperium restarted while sending'
                where status = 'sending' and category <> 'test'
                  and next_attempt_at < now() - make_interval(mins => $1)
               returning id, subject, to_address""",
            STUCK_MINUTES,
        ):
            await service.tell_bimad(conn, r["id"], "unconfirmed", r["subject"], r["to_address"])
        await conn.execute(
            """update ops.email_messages set status = 'waiting', next_attempt_at = now()
                where status = 'held' and queued_at < now() - make_interval(mins => $1)""",
            HELD_MINUTES,
        )


async def send_waiting(limit: int = PER_RUN) -> int:
    seen: list[UUID] = []
    sent = 0
    while sent < limit and await ready():
        m = await _claim(seen)
        if m is None:
            break
        seen.append(m["id"])
        if await _is_sending(m["id"]):
            await service.deliver(m["id"], SYSTEM)
            sent += 1
    return sent


async def run() -> tuple[int, int]:
    """(emails prepared, emails attempted) in this scheduler run."""
    await close_stuck()
    if not await ready():
        return 0, 0
    return await collect(), await send_waiting()


async def resend(message_id: UUID, actor: Actor) -> bool:
    """Bimad sends a failed or unconfirmed email again. False if it can't be."""
    async with db.transaction() as conn:
        ok = await conn.fetchval(
            """update ops.email_messages
                  set status = 'waiting', queued_at = now(), next_attempt_at = now(),
                      last_error = null
                where id = $1 and category <> 'test' and status in ('failed', 'unconfirmed')
               returning true""",
            message_id,
        )
        if not ok:
            return False
        await write_audit(conn, actor, "email.resend", "email", message_id)
    if await _claim([], only=message_id) and await _is_sending(message_id):
        await service.deliver(message_id, actor)
    return True


def sample(kind: str, name: str) -> Mail:
    """Example emails for Bimad's own inbox, to see the layout."""
    today = clock.now_wat().date()
    task = "Task #12: Send the quotation"
    if kind == "daily_instructions":
        mail = templates.daily(
            name,
            today,
            [
                Item("Focus", "This is an example. Your main focus for the day appears here."),
                Item("Task", "A task to move forward today."),
                Item("Question", "Something for you to answer."),
            ],
            False,
        )
    elif kind == "special_instructions":
        mail = templates.special(
            name, "Example subject", "This is an example.\n\nThe approved text appears here."
        )
    elif kind in REPORTS:
        mail = templates.report(
            kind,
            name,
            today if kind == "chairman_brief" else today - timedelta(days=today.weekday()),
            "This is an example. The headline of the report appears here.",
            [
                {"key": "risks", "title": "Risks", "items": [{"text": "A client may leave."}]},
                {"key": "wins", "title": "Progress", "items": [{"text": "A quotation went out."}]},
            ],
            ["An example of something that needs your decision."],
            2,
        )
    elif kind == "weekly_ideas":
        mail = templates.ideas(name, False)
    else:
        label, text, path = {
            "new_tasks": (
                task,
                f"{templates.due(today)}\nDone means: the client has it.",
                "/tasks",
            ),
            "task_reminders": (task, f"Not acknowledged yet. {templates.due(today)}", "/tasks"),
            "overdue_tasks": (task, templates.due(today), "/tasks"),
            "escalations": (
                "L2: Task #12 overdue: Send the quotation",
                "Three working days late.\nPerson: an example.",
                "/escalations",
            ),
            "missed_checkins": (
                "Your check-in is overdue",
                "It was due at 10:30. When you submit it, please say why it is late.",
                "/today",
            ),
        }[kind]
        mail = templates.listed(kind, name, [Item(label, text, path)])
    return Mail(f"Sample: {mail.subject}", mail.html)


def as_dict(sw: asyncpg.Record) -> dict[str, Any]:
    return {k: sw[k] for k in ("key", "is_on", "on_since", "only_user_id")}
