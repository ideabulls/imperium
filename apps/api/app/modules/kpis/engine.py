"""Discipline KPIs per person. Facts and rates only; no ranking."""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

import asyncpg

LABELS = {
    "checkin_rate": "Check-ins submitted",
    "checkin_on_time": "Check-ins on time (by 10:30)",
    "daily_log_rate": "Daily Logs written",
    "daily_log_on_time": "Daily Logs on time (by 18:00)",
    "ack_on_time": "Tasks acknowledged within 2 working hours",
    "done_on_time": "Tasks finished by their due date",
    "instructions_read": "Daily Instructions read the same day",
    "commitments_done": "Weekly commitments done",
}


def _pct(n: float, d: float) -> float | None:
    return round(100 * n / d, 1) if d else None


async def scorecard(
    conn: asyncpg.Connection, user_id: UUID, start: date, end: date
) -> dict[str, Any]:
    working = await conn.fetchval(
        """select count(*) from generate_series($1::date, $2::date, '1 day') d
            where core.is_working_day(d::date, $3)""",
        start,
        end,
        user_id,
    )
    c = await conn.fetchrow(
        """select count(*) filter (where status = 'submitted') as sub,
                  count(*) filter (where status = 'submitted' and not late) as on_time
             from work.checkins where user_id = $1 and day between $2 and $3""",
        user_id,
        start,
        end,
    )
    lg = await conn.fetchrow(
        """select count(*) filter (where status in ('on_time', 'late')) as written,
                  count(*) filter (where status = 'on_time') as on_time
             from work.daily_logs where user_id = $1 and day between $2 and $3""",
        user_id,
        start,
        end,
    )
    a = await conn.fetchrow(
        """select count(*) filter (where acknowledged_at <= ack_due_at) as ok,
                  count(*) filter (where acknowledged_at is not null or ack_due_at < now()) as due
             from work.tasks where owner_id = $1
              and (assigned_at at time zone 'Africa/Lagos')::date between $2 and $3""",
        user_id,
        start,
        end,
    )
    d = await conn.fetchrow(
        """select count(*) filter (where due_on is null
                    or (done_at at time zone 'Africa/Lagos')::date <= due_on) as ok,
                  count(*) as n
             from work.tasks where owner_id = $1 and done_at is not null
              and (done_at at time zone 'Africa/Lagos')::date between $2 and $3""",
        user_id,
        start,
        end,
    )
    i = await conn.fetchrow(
        """select count(*) filter (where read_at is not null
                    and (read_at at time zone 'Africa/Lagos')::date = day) as ok,
                  count(*) as n
             from work.instruction_sheets where user_id = $1 and status = 'released'
              and day between $2 and $3""",
        user_id,
        start,
        end,
    )
    w = await conn.fetchrow(
        """select coalesce(sum(case status when 'done' then 1 when 'partly' then 0.5 else 0 end), 0)
                    as ok,
                  count(*) filter (where status <> 'open') as n
             from work.weekly_commitments where user_id = $1
              and week_start between $2::date - 6 and $3""",
        user_id,
        start,
        end,
    )
    now = await conn.fetchrow(
        """select count(*) filter (where due_on < $2 and state not in
                    ('done', 'verified', 'cancelled')) as overdue,
                  count(*) filter (where state = 'blocked') as blocked,
                  count(*) filter (where state not in ('done', 'verified', 'cancelled')
                                   and state <> 'suggested' and state <> 'approved') as open
             from work.tasks where owner_id = $1""",
        user_id,
        end,
    )
    return {
        "working_days": working,
        "values": {
            "checkin_rate": (_pct(c["sub"], working), f"{c['sub']} of {working}"),
            "checkin_on_time": (_pct(c["on_time"], working), f"{c['on_time']} of {working}"),
            "daily_log_rate": (_pct(lg["written"], working), f"{lg['written']} of {working}"),
            "daily_log_on_time": (
                _pct(lg["on_time"], working),
                f"{lg['on_time']} of {working}",
            ),
            "ack_on_time": (_pct(a["ok"], a["due"]), f"{a['ok']} of {a['due']}"),
            "done_on_time": (_pct(d["ok"], d["n"]), f"{d['ok']} of {d['n']}"),
            "instructions_read": (_pct(i["ok"], i["n"]), f"{i['ok']} of {i['n']}"),
            "commitments_done": (_pct(float(w["ok"]), w["n"]), f"{float(w['ok']):g} of {w['n']}"),
        },
        "open_tasks": now["open"],
        "overdue_now": now["overdue"],
        "blocked_now": now["blocked"],
    }


async def snapshot(conn: asyncpg.Connection, day: date) -> int:
    users = await conn.fetch(
        "select id from core.users where status = 'active' and role <> 'founder'"
    )
    n = 0
    for u in users:
        sc = await scorecard(conn, u["id"], day - timedelta(days=6), day)
        rows = [(k, v[0]) for k, v in sc["values"].items()] + [
            ("overdue_now", sc["overdue_now"]),
            ("open_tasks", sc["open_tasks"]),
        ]
        for k, v in rows:
            await conn.execute(
                """insert into work.kpi_snapshots (day, user_id, key, value)
                   values ($1, $2, $3, $4)
                   on conflict (day, user_id, key) do update set value = excluded.value""",
                day,
                u["id"],
                k,
                v,
            )
            n += 1
    return n
