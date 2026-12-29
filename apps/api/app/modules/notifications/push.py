"""Phone alerts. The in-app notifications are the only source: what lands there
also goes to the devices its person switched alerts on for.

Anyone near a phone can read its lock screen, so an alert says only what kind
of thing happened. Titles, names and figures stay inside the app."""

import asyncio
from typing import Any
from uuid import UUID

import asyncpg
import structlog

from app.core import clock, db
from app.modules.email.outbox import at_work
from app.modules.notifications import webpush

log = structlog.get_logger()

EXPIRE_DAYS = 5  # as for emails: long enough for a weekend with public holidays
ONE_BY_ONE = 3  # more than this at once becomes a single alert
OTHER = "You have a new alert"
# Exact kind first, then the part before the dot.
TEXT = {
    "instructions": "Your Daily Instructions are ready",
    "instructions.added": "Your Daily Instructions have an addition",
    "instructions.unread": "Please read and confirm your Daily Instructions",
    "instructions.unread_l1": "Daily Instructions have not been read",
    "instruction": "You have a special instruction",
    "task": "There is news on a task",
    "task.assigned": "You have a new task",
    "task.created": "A new task was created",
    "task.changed": "One of your tasks changed",
    "task.comment": "There is a new comment on a task",
    "task.ack_reminder": "A task is waiting for you to acknowledge it",
    "task.due_soon": "A task is due soon",
    "task.blocked_on_you": "A task is waiting on you",
    "task.approve": "A task is waiting for your approval",
    "escalation": "A problem needs your attention",
    "checkin": "Your check-in is due",
    "followup": "There is news on a follow-up question",
    "dailylog": "There is news on your Daily Log",
    "dailylog.reminder": "Your Daily Log is due by 18:00",
    "brief": "The Chairman Brief is ready",
    "report": "A weekly report is ready",
    "strategy": "There is news on strategy",
    "plan": "There is news on the strategic plan",
    "my_plan": "There is news on your plan",
    "meeting": "A meeting was recorded",
    "hub": "Something new was shared in Company Context",
    "ask": "Imperium answered your question",
    "ideas": "Share an idea to grow Afroshine this week",
    "knowledge": "Company knowledge needs a look",
    "record": "There is news on an open question",
    "files": "Daily Log files need archiving",
    "email": "An Imperium email needs a look",
}


def text_for(kind: str) -> str:
    return TEXT.get(kind) or TEXT.get(kind.split(".")[0]) or OTHER


def messages(alerts: list[asyncpg.Record], unread: int) -> list[dict[str, Any]]:
    if len(alerts) > ONE_BY_ONE:
        return [
            {
                "body": f"You have {len(alerts)} new alerts",
                "url": "/open",
                "tag": "imperium-many",
                "unread": unread,
            }
        ]
    return [
        {
            "body": text_for(n["kind"]),
            "url": f"/open?alert={n['id']}",
            "tag": str(n["id"]),
            "unread": unread,
        }
        for n in alerts
    ]


async def _claim(user_id: UUID) -> list[asyncpg.Record]:
    """Marked before sending, so two runs at once never send the same alert twice."""
    async with db.connection() as conn:
        rows = await conn.fetch(
            """update core.notifications n set pushed_at = now()
                where n.recipient_id = $1 and n.pushed_at is null and n.read_at is null
                  and n.created_at > now() - make_interval(days => $2)
                  and exists (select 1 from core.push_devices d
                               where d.user_id = $1 and d.created_at <= n.created_at)
            returning n.id, n.kind, n.created_at""",
            user_id,
            EXPIRE_DAYS,
        )
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))


async def deliver(device: asyncpg.Record, message: dict[str, Any]) -> webpush.Result:
    r = await webpush.send(device["endpoint"], device["p256dh"], device["auth"], message)
    async with db.connection() as conn:
        if r.gone:
            await conn.execute("delete from core.push_devices where id = $1", device["id"])
        else:
            await conn.execute(
                """update core.push_devices
                      set last_error = $2,
                          last_sent_at = case when $2::text is null then now() else last_sent_at end
                    where id = $1""",
                device["id"],
                r.error,
            )
    return r


async def run() -> int:
    """Send what is new. Staff alerts wait for working hours, as emails do;
    Bimad's go out at any time. Returns how many alerts reached a device."""
    if not webpush.configured():
        return 0
    now = clock.now_wat()
    async with db.connection() as conn:
        people = []
        for u in await conn.fetch(
            """select u.id, u.role::text as role from core.users u
                where u.status = 'active'
                  and exists (select 1 from core.push_devices d
                                join core.notifications n
                                  on n.recipient_id = d.user_id and n.created_at >= d.created_at
                               where d.user_id = u.id and n.pushed_at is null
                                 and n.read_at is null
                                 and n.created_at > now() - make_interval(days => $1))""",
            EXPIRE_DAYS,
        ):
            if u["role"] == "founder" or await at_work(conn, u["id"], now):
                people.append(u["id"])
    sent = 0
    for user_id in people:
        alerts = await _claim(user_id)
        async with db.connection() as conn:
            devices = await conn.fetch(
                "select * from core.push_devices where user_id = $1", user_id
            )
            unread = await conn.fetchval(
                """select count(*) from core.notifications
                    where recipient_id = $1 and read_at is null""",
                user_id,
            )
        results = [
            await deliver(d, m)
            for d in devices
            for m in messages([a for a in alerts if a["created_at"] >= d["created_at"]], unread)
        ]
        if any(r.ok for r in results):
            sent += len(alerts)
        elif any(r.retry for r in results):
            async with db.connection() as conn:
                await conn.execute(
                    "update core.notifications set pushed_at = null where id = any($1)",
                    [a["id"] for a in alerts],
                )
    return sent


_running: asyncio.Task[None] | None = None
_again = False


async def _safe_run() -> None:
    global _again
    while True:
        _again = False
        try:
            await run()
        except Exception as e:  # noqa: BLE001 - alerts must never break the app
            log.error("push.run_failed", error=f"{type(e).__name__}: {e}"[:300])
        if not _again:
            return


def wake() -> None:
    """Called after each change, so an alert does not wait for the next scheduler run."""
    global _running, _again
    if not webpush.configured():
        return
    if _running is not None and not _running.done():
        _again = True
        return
    _running = asyncio.get_running_loop().create_task(_safe_run())


async def stop() -> None:
    global _running
    if _running is not None and not _running.done():
        _running.cancel()
        await asyncio.gather(_running, return_exceptions=True)
    _running = None
