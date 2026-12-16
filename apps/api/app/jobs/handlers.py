"""Scheduled job handlers. Each one is idempotent: running it twice for the
same day has the same effect as running it once."""

from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any

from app.core import db
from app.core.audit import SYSTEM, write_audit
from app.modules.checkins.engine import build_all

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
        n = await build_all(conn, d)
    return f"{n} check-ins built"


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


HANDLERS: dict[str, Handler] = {
    "checkin.build": build_checkins,
    "analysis.start": checkin_deadline,
    "day.midnight": midnight,
    "audit.verify": audit_verify,
}
