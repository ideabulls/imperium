"""Daily Log rules (design approved 2026-12-18). No AI here: the logs are
read by the 10:30 analysis and the Friday report, which already run."""

from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

import asyncpg

OPENS = time(15, 0)
DUE = time(18, 0)
NOTHING = {"", "none", "no", "nothing", "n/a", "na", "-", "nil", "no blocker", "nothing today"}


def is_nothing(text: str | None) -> bool:
    return (text or "").strip().lower().rstrip(".") in NOTHING


async def previous_working_day(conn: asyncpg.Connection, user_id: UUID, day: date) -> date | None:
    """The person's last working day before `day`, looking back up to 10 days."""
    for back in range(1, 11):
        d = day - timedelta(days=back)
        if await conn.fetchval("select core.works_on($2, $1)", d, user_id):
            return d
    return None


async def can_write(
    conn: asyncpg.Connection, user_id: UUID, day: date, now: datetime
) -> tuple[bool, str]:
    """Whether the person may write or edit the log for `day` right now.
    Today: from 15:00 until 23:59. The previous working day: all of today,
    if it was missed or is being written late today."""
    today = now.date()
    if not await conn.fetchval("select core.works_on($2, $1)", day, user_id):
        return False, "You were not working that day, so no Daily Log is needed."
    if day == today:
        if now.time() < OPENS:
            return False, "Today's Daily Log opens at 15:00."
        return True, ""
    if day > today:
        return False, "That day has not happened yet."
    prev = await previous_working_day(conn, user_id, today)
    if day != prev:
        return False, "Only today's log and your last working day's log can be written."
    row = await conn.fetchrow(
        "select status::text as status, submitted_at from work.daily_logs "
        "where user_id = $1 and day = $2",
        user_id,
        day,
    )
    if row is None or row["status"] == "missed":
        return True, ""
    if row["status"] == "late" and row["submitted_at"] is not None:
        sub = await conn.fetchval(
            "select ($1::timestamptz at time zone 'Africa/Lagos')::date", row["submitted_at"]
        )
        if sub == today:
            return True, ""
    return False, "That log is locked. Logs can be edited until 23:59 on the day they are written."


async def record_outcome(
    conn: asyncpg.Connection,
    log_id: UUID | str,
    kind: str,
    text: str,
    record_id: UUID | str | None = None,
    picked_up: bool = True,
) -> None:
    """Show the author what came of their log, and move an open blocker on."""
    entry = {
        "kind": kind,
        "text": text[:300],
        "record_id": str(record_id) if record_id else None,
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    await conn.execute(
        """update work.daily_logs
              set outcomes = outcomes || jsonb_build_array($2::jsonb),
                  blocker_status = case when $3 and blocker_status = 'open'
                                        then 'picked_up'::work.blocker_status
                                        else blocker_status end
            where id = $1""",
        UUID(str(log_id)),
        entry,
        picked_up,
    )


async def remind(conn: asyncpg.Connection, day: date) -> int:
    """17:00: in-app reminder to working staff with no log yet (rule-based,
    so it does not go through the Verification Queue)."""
    rows = await conn.fetch(
        """select u.id from core.users u
            where u.status = 'active' and u.role <> 'founder'
              and core.works_on(u.id, $1)
              and not exists (select 1 from work.daily_logs l
                               where l.user_id = u.id and l.day = $1)
              and not exists (select 1 from core.notifications n
                               where n.recipient_id = u.id and n.kind = 'dailylog.reminder'
                                 and (n.created_at at time zone 'Africa/Lagos')::date = $1)""",
        day,
    )
    for r in rows:
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, title)
               values ($1, 'dailylog.reminder', 'daily_log',
                       'Your Daily Log is due by 18:00. It takes about 3 minutes.')""",
            r["id"],
        )
    return len(rows)


async def mark_missed(conn: asyncpg.Connection, day: date) -> int:
    """18:00 day close: a working person with no log for the day is marked missed.
    They can still write it late tomorrow."""
    r = await conn.execute(
        """insert into work.daily_logs (user_id, day, status)
           select u.id, $1, 'missed' from core.users u
            where u.status = 'active' and u.role <> 'founder'
              and core.works_on(u.id, $1)
           on conflict (user_id, day) do nothing""",
        day,
    )
    return int(str(r).split()[-1])


async def missed_this_week(conn: asyncpg.Connection, day: date) -> list[asyncpg.Record]:
    """People with 3 or more logs still missed this week (Monday to `day`)."""
    start = day - timedelta(days=day.weekday())
    rows: list[asyncpg.Record] = await conn.fetch(
        """select l.user_id, u.full_name, count(*)::int as n
             from work.daily_logs l join core.users u on u.id = l.user_id
            where l.status = 'missed' and l.day between $1 and $2 and u.status = 'active'
            group by l.user_id, u.full_name
           having count(*) >= 3""",
        start,
        day,
    )
    return rows


def log_facts(r: asyncpg.Record | dict[str, Any]) -> dict[str, Any]:
    return {
        "day": r["day"].isoformat(),
        "status": str(r["status"]),
        "done": r["did"],
        "blocked": None if is_nothing(r["blocked"]) else r["blocked"],
        "needs": None if is_nothing(r["need"]) else r["need"],
        "learned": None if is_nothing(r["learned"]) else r["learned"],
        "other": r["notes"],
    }


async def last_log(conn: asyncpg.Connection, user_id: UUID, day: date) -> dict[str, Any] | None:
    """The person's most recent written log before `day` (within 5 days),
    for the 10:30 analysis."""
    r = await conn.fetchrow(
        """select id, day, status::text as status, did, blocked, need, learned, notes
             from work.daily_logs
            where user_id = $1 and day < $2 and day >= $2 - 5 and status <> 'missed'
            order by day desc limit 1""",
        user_id,
        day,
    )
    if r is None:
        return None
    return {"log_id": str(r["id"]), **log_facts(r)}


async def week_facts(conn: asyncpg.Connection, start: date, end: date) -> list[dict[str, Any]]:
    """All logs of the week, per person, for the Friday report."""
    rows = await conn.fetch(
        """select u.full_name, l.day, l.status::text as status, l.did, l.blocked, l.need,
                  l.learned, l.notes
             from work.daily_logs l join core.users u on u.id = l.user_id
            where l.day >= $1 and l.day < $2
            order by u.full_name, l.day""",
        start,
        end,
    )
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        p = out.setdefault(
            r["full_name"],
            {"person": r["full_name"], "on_time": 0, "late": 0, "missed": 0, "logs": []},
        )
        p[r["status"]] += 1
        if r["status"] != "missed":
            p["logs"].append(log_facts(r))
    return list(out.values())


async def create_suggested_task(
    conn: asyncpg.Connection,
    owner_id: UUID,
    title: str,
    by: UUID,
    due_on: Any = None,
    draft_id: UUID | None = None,
    initiative_id: UUID | None = None,
) -> tuple[UUID, int]:
    """An approved task proposal from a Daily Log or, with initiative_id, from the weekly
    review of a strategy: assigned straight to the person, with the usual
    acknowledgement clock."""
    origin = "the weekly strategy review" if initiative_id else "a Daily Log"
    hours = await conn.fetchval(
        "select (value #>> '{}')::numeric from core.settings where key = 'task_ack_working_hours'"
    )
    ack_due = await conn.fetchval(
        "select core.add_working_hours(now(), $1, $2)", hours or 2, owner_id
    )
    due = date.fromisoformat(str(due_on)) if due_on else None
    title = title.strip()
    if len(title) < 3:
        title = f"{title} (from Daily Log)"
    r = await conn.fetchrow(
        """insert into work.tasks (title, description, owner_id, priority, due_on, original_due_on,
               state, assigned_at, ack_due_at, created_by, source, source_draft_id, initiative_id)
           values ($1, $7, $2, 'normal', $3, $3, 'assigned', now(), $4, $5, 'ai', $6, $8)
           returning id, number""",
        title[:200],
        owner_id,
        due,
        ack_due,
        by,
        draft_id,
        f"Suggested by Imperium from {origin}, approved by Bimad",
        initiative_id,
    )
    await conn.execute(
        """insert into work.task_events (task_id, actor_id, kind, to_state, note)
           values ($1, $2, 'created', 'assigned', $3)""",
        r["id"],
        by,
        f"From {origin}",
    )
    await conn.execute(
        """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
           values ($1, 'task.assigned', 'task', $2, $3)""",
        owner_id,
        r["id"],
        f"New task #{r['number']}: {title[:120]}",
    )
    return r["id"], r["number"]
