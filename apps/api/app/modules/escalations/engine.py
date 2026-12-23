"""Escalation engine. Runs at 07:00 and at the 18:00 day close. Each open
problem has one escalation that climbs in place:
L0 the person is reminded; L1 the coordinator (Queen) is told too;
L2 Bimad is told; L3 Bimad is told and it tops the Chairman Brief.
When the problem clears, the escalation resolves itself."""

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

import asyncpg

from app.core import db

LEVEL_NAME = {0: "L0", 1: "L1", 2: "L2", 3: "L3"}
DEFAULTS = {
    "task_overdue": [2, 3, 5],
    "task_ack_late": [1, 2, 3],
    "task_blocked": [2, 3, 5],
    "checkin_missed": [2, 3, 5],
    # only raised at 3+ missed Daily Logs in a week: 3-4 go to Bimad (L2), 5 is L3
    "daily_log_missed": [0, 0, 5],
    # an area that had an owner has none now, or its owner's account is deactivated:
    # Bimad is told at once (L2)
    "area_unowned": [0, 0, 9],
}


@dataclass
class Condition:
    rule_key: str
    subject: UUID
    record_type: str | None
    record_id: UUID | None
    count: int
    title: str
    detail: str | None = None

    @property
    def key(self) -> tuple[str, UUID]:
        return (self.rule_key, self.record_id or self.subject)


def level_for(count: int, thresholds: list[int]) -> int:
    return sum(1 for t in thresholds if count >= t)


async def _thresholds(conn: asyncpg.Connection) -> dict[str, list[int]]:
    v = await conn.fetchval("select value from core.settings where key = 'escalation_thresholds'")
    out = dict(DEFAULTS)
    if isinstance(v, dict):
        out.update({k: list(map(int, x)) for k, x in v.items() if k in DEFAULTS})
    return out


async def conditions(conn: asyncpg.Connection, day: date) -> list[Condition]:
    out: list[Condition] = []
    for t in await conn.fetch(
        """select id, number, title, owner_id, due_on,
                  core.working_days_between(due_on, $1, owner_id) as n
             from work.tasks
            where due_on < $1 and owner_id is not null
              and state in ('assigned', 'acknowledged', 'pushed_back', 'in_progress', 'blocked')""",
        day,
    ):
        n = max(int(t["n"]), 1)
        out.append(
            Condition(
                "task_overdue",
                t["owner_id"],
                "task",
                t["id"],
                n,
                f"Task #{t['number']} overdue: {t['title']}",
                f"Due {t['due_on']}, {n} working day(s) late",
            )
        )
    for t in await conn.fetch(
        """select id, number, title, owner_id,
                  core.working_days_between((ack_due_at at time zone 'Africa/Lagos')::date, $1,
                                            owner_id) as n
             from work.tasks where state = 'assigned' and ack_due_at < now()""",
        day,
    ):
        out.append(
            Condition(
                "task_ack_late",
                t["owner_id"],
                "task",
                t["id"],
                int(t["n"]),
                f"Task #{t['number']} not acknowledged: {t['title']}",
            )
        )
    for t in await conn.fetch(
        """select id, number, title, owner_id, blocked_reason,
                  core.working_days_between((blocked_at at time zone 'Africa/Lagos')::date, $1,
                                            owner_id) as n
             from work.tasks where state = 'blocked' and blocked_at is not null""",
        day,
    ):
        if int(t["n"]) >= 1:
            out.append(
                Condition(
                    "task_blocked",
                    t["owner_id"],
                    "task",
                    t["id"],
                    int(t["n"]),
                    f"Task #{t['number']} blocked: {t['title']}",
                    t["blocked_reason"],
                )
            )
    for p in await conn.fetch(
        """with days as (
             select d::date as d from generate_series($1::date - 13, $1::date, '1 day') d
              where core.is_working_day(d::date) order by d desc limit 5)
           select c.user_id, u.full_name, count(*)::int as n
             from work.checkins c join core.users u on u.id = c.user_id
            where c.status = 'missed' and c.day in (select d from days)
              and u.status = 'active'
            group by c.user_id, u.full_name""",
        day,
    ):
        out.append(
            Condition(
                "checkin_missed",
                p["user_id"],
                None,
                None,
                p["n"],
                f"{p['full_name']} missed {p['n']} check-in(s) in the last week",
            )
        )
    founder = await conn.fetchval(
        "select id from core.users where role = 'founder' and status = 'active' limit 1"
    )
    if founder:
        # Areas never assigned are a set-up item on the Go-live screen, not an alert.
        for a in await conn.fetch(
            """select h.id, h.name, o.full_name as owner_name
                 from core.hats h
                 left join core.hat_assignments a on a.hat_id = h.id and a.ends_on is null
                 left join core.users o on o.id = a.owner_id
                where h.status = 'active'
                  and exists (select 1 from core.hat_assignments x where x.hat_id = h.id)
                  and (a.id is null or o.status <> 'active')"""
        ):
            out.append(
                Condition(
                    "area_unowned",
                    founder,
                    "hat",
                    a["id"],
                    1,
                    f"Area without an active owner: {a['name']}",
                    f"{a['owner_name']}'s account is deactivated. Assign a new owner on Areas."
                    if a["owner_name"]
                    else "Assign an owner on Areas.",
                )
            )
    from app.modules.dailylog.engine import missed_this_week

    for p in await missed_this_week(conn, day):
        out.append(
            Condition(
                "daily_log_missed",
                p["user_id"],
                None,
                None,
                p["n"],
                f"{p['full_name']} missed {p['n']} Daily Logs this week",
            )
        )
    return out


async def _people(conn: asyncpg.Connection) -> tuple[UUID | None, list[UUID]]:
    founder = await conn.fetchval(
        "select id from core.users where role = 'founder' and status = 'active' limit 1"
    )
    coords = [
        r["id"]
        for r in await conn.fetch(
            "select id from core.users where is_coordinator and status = 'active'"
        )
    ]
    return founder, coords


async def _notify(
    conn: asyncpg.Connection,
    esc_id: UUID,
    level: int,
    c: Condition,
    founder: UUID | None,
    coords: list[UUID],
) -> None:
    to: list[UUID] = [c.subject]
    if level >= 1:
        to += [x for x in coords if x != c.subject]
    if level >= 2 and founder:
        to.append(founder)
    for r in dict.fromkeys(to):
        mine = r == c.subject
        title = (f"{LEVEL_NAME[level]}: " if not mine else "Reminder: ") + c.title
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, record_id, title,
                   source_id)
               values ($1, 'escalation', $2, $3, $4, $5)""",
            r,
            c.record_type or "escalation",
            c.record_id or esc_id,
            title,
            esc_id,
        )


async def evaluate(day: date) -> dict[str, int]:
    stats = {"opened": 0, "raised": 0, "resolved": 0}
    async with db.transaction() as conn:
        if not await conn.fetchval("select core.is_working_day($1)", day):
            return stats
        th = await _thresholds(conn)
        founder, coords = await _people(conn)
        current = {c.key: c for c in await conditions(conn, day)}
        open_rows = await conn.fetch(
            """select id, rule_key, coalesce(record_id, subject_user_id) as k, level
                 from work.escalations where status = 'open' for update"""
        )
        seen: set[tuple[str, Any]] = set()
        for e in open_rows:
            k = (e["rule_key"], e["k"])
            c = current.get(k)
            if c is None:
                await conn.execute(
                    """update work.escalations set status = 'resolved', resolved_at = now(),
                              resolution = 'Cleared' where id = $1""",
                    e["id"],
                )
                stats["resolved"] += 1
                continue
            seen.add(k)
            lvl = level_for(c.count, th[c.rule_key])
            if lvl > e["level"]:
                await conn.execute(
                    """update work.escalations set level = $2, raised_at = now(), title = $3,
                              detail = $4 where id = $1""",
                    e["id"],
                    lvl,
                    c.title,
                    c.detail,
                )
                await _notify(conn, e["id"], lvl, c, founder, coords)
                stats["raised"] += 1
        for k, c in current.items():
            if k in seen:
                continue
            snoozed = await conn.fetchval(
                """select 1 from work.escalations
                    where rule_key = $1 and coalesce(record_id, subject_user_id) = $2
                      and resolved_by is not null and resolved_at > now() - interval '3 days'""",
                c.rule_key,
                k[1],
            )
            if snoozed:
                continue
            lvl = level_for(c.count, th[c.rule_key])
            esc = await conn.fetchval(
                """insert into work.escalations (rule_key, subject_user_id, record_type, record_id,
                       level, title, detail)
                   values ($1, $2, $3, $4, $5, $6, $7) returning id""",
                c.rule_key,
                c.subject,
                c.record_type,
                c.record_id,
                lvl,
                c.title,
                c.detail,
            )
            await _notify(conn, esc, lvl, c, founder, coords)
            stats["opened"] += 1
    return stats
