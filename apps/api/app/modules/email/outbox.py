"""Automatic emails. After each scheduler run, the in-app notifications of the
switched-on categories become emails, and waiting emails are sent. The
workflows that write those notifications know nothing about email.

Nothing here writes text: every word comes from what Bimad released or approved."""

from collections import defaultdict
from datetime import date, datetime
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from app.core import clock, db
from app.core.audit import SYSTEM, Actor, write_audit
from app.modules.email import service

log = structlog.get_logger()

# switch -> the notifications it emails
KINDS: dict[str, tuple[str, ...]] = {
    "daily_instructions": ("instructions.released", "instructions.added"),
    "special_instructions": ("instruction.special",),
}
AUTOMATIC = "automatic"
OPENS, CLOSES = 8, 18  # staff are emailed in working hours only (WAT)
EXPIRE_DAYS = 5  # long enough for a weekend with public holidays
PER_RUN = 20  # Zoho allows 30 requests a minute
STUCK_MINUTES = 5

LABEL = {"focus": "Focus", "task": "Task", "guidance": "Guidance", "question": "Question"}


def day_name(d: date) -> str:
    return f"{d:%A} {d.day} {d:%B %Y}"


def daily_email(name: str, day: date, items: list[tuple[str, str]], added: bool) -> tuple[str, str]:
    """(subject, html). `items` are label and text, exactly as Bimad released them."""
    subject = f"{'Added to your' if added else 'Your'} Daily Instructions, {day_name(day)}"
    first = (
        f"Bimad has added to your Daily Instructions for {day_name(day)}. This is the full list."
        if added
        else f"Bimad has released your Daily Instructions for {day_name(day)}."
    )
    return subject, service.render(
        name,
        [first],
        "Read and confirm",
        f"/instructions?day={day.isoformat()}",
        items=items,
        after=["Please open Imperium and confirm that you have read them."],
    )


def special_email(name: str, subject: str, text: str) -> tuple[str, str]:
    return f"Special instruction: {subject}", service.render(
        name,
        ["Bimad has sent you this instruction:"],
        "Read and confirm",
        "/instructions",
        items=[(subject, text)],
        after=["Please open Imperium and confirm that you have read it."],
    )


async def _build(
    conn: asyncpg.Connection, category: str, name: str, record_id: UUID, kinds: set[str]
) -> tuple[str, str] | None:
    if category == "special_instructions":
        s = await conn.fetchrow(
            "select subject, text from work.special_instructions where id = $1", record_id
        )
        return special_email(name, s["subject"], s["text"]) if s else None
    day = await conn.fetchval(
        "select day from work.instruction_sheets where id = $1 and status = 'released'", record_id
    )
    if day is None:
        return None
    added = "instructions.released" not in kinds
    items = await conn.fetch(
        """select i.kind, i.text, i.added_after_release, t.number
             from work.instruction_items i left join work.tasks t on t.id = i.task_id
            where i.sheet_id = $1 order by i.sort_order, i.created_at""",
        record_id,
    )
    return daily_email(
        name,
        day,
        [
            (
                LABEL[i["kind"]]
                + (f" #{i['number']}" if i["number"] else "")
                + (" (added later)" if added and i["added_after_release"] else ""),
                i["text"],
            )
            for i in items
        ],
        added,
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
        for category, kinds in KINDS.items():
            if not (sw[AUTOMATIC]["is_on"] and sw[category]["is_on"]):
                continue
            rows = await conn.fetch(
                """select n.id, n.kind, n.record_type, n.record_id, n.title, n.recipient_id,
                          u.full_name, u.work_email,
                          n.created_at < now() - make_interval(days => $3) as expired
                     from core.notifications n join core.users u on u.id = n.recipient_id
                    where n.kind = any($1) and n.created_at >= $2
                      and u.status = 'active' and u.role <> 'founder'
                      and n.record_id is not null
                      and not exists (select 1 from ops.demo_records d
                                       where d.record_id = n.record_id)
                      and not exists (select 1 from ops.email_messages m
                                       where n.id = any(m.notification_ids))
                    order by n.created_at""",
                list(kinds),
                max(sw[AUTOMATIC]["on_since"], sw[category]["on_since"]),
                EXPIRE_DAYS,
            )
            groups: dict[tuple[UUID, UUID, bool], list[asyncpg.Record]] = defaultdict(list)
            for r in rows:
                if _allowed(sw, category, r["recipient_id"]):
                    groups[(r["recipient_id"], r["record_id"], r["expired"])].append(r)
            for (user_id, record_id, expired), events in groups.items():
                if not expired and not await _at_work(conn, user_id, now):
                    continue
                e = events[0]
                mail = await _build(
                    conn, category, e["full_name"], record_id, {x["kind"] for x in events}
                )
                why = "Waited too long to be sent" if expired else None
                if mail is None:
                    mail, why = (e["title"][:300], ""), "The instruction no longer exists"
                await conn.execute(
                    """insert into ops.email_messages (category, dedupe_key, recipient_id,
                           to_address, subject, body_html, record_type, record_id,
                           notification_ids, status, last_error)
                       values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
                    category,
                    f"notification:{e['id']}",
                    user_id,
                    e["work_email"],
                    mail[0][:300],
                    mail[1],
                    e["record_type"],
                    record_id,
                    [x["id"] for x in events],
                    "skipped" if why else "waiting",
                    why,
                )
                n += 0 if why else 1
    return n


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
        elif only is None and not await _at_work(conn, m["recipient_id"], clock.now_wat()):
            return m
        await conn.execute(
            """update ops.email_messages
                  set status = $2, last_error = $3, next_attempt_at = now() where id = $1""",
            m["id"],
            "skipped" if why else "sending",
            why,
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
    so it is not sent again by itself."""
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


def sample(kind: str, name: str) -> tuple[str, str]:
    """Example emails for Bimad's own inbox, to see the layout."""
    today = clock.now_wat().date()
    subject, html = {
        "daily_instructions": lambda: daily_email(
            name,
            today,
            [
                ("Focus", "This is an example. Your main focus for the day appears here."),
                ("Task", "A task to move forward today."),
                ("Question", "Something Bimad would like you to answer."),
            ],
            False,
        ),
        "special_instructions": lambda: special_email(
            name, "Example subject", "This is an example.\n\nThe approved text appears here."
        ),
    }[kind]()
    return f"Sample: {subject}", html


def as_dict(sw: asyncpg.Record) -> dict[str, Any]:
    return {k: sw[k] for k in ("key", "is_on", "on_since", "only_user_id")}
