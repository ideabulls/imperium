"""Question engine: decides what each person is asked each morning.

Rules only, no AI (design section G): follow-ups first (from Sprint 3), then
core questions rotated across the person's responsibility areas, then the
day's weekly-rhythm questions, up to 8; plus 2 standing questions. Areas whose
owner is away are asked of the backup.
"""

from datetime import date
from typing import Any
from uuid import UUID

import asyncpg

MAX_QUESTIONS = 8
WEEKDAY_KIND = {0: "week_start", 2: "mid_week", 4: "week_close"}  # Mon, Wed, Fri


def core_slots(hat_count: int) -> int:
    """About 2 core questions a day for up to 3 areas, 3 for more."""
    if hat_count == 0:
        return 0
    return 2 if hat_count <= 3 else 3


def rotate(per_hat: list[list[dict[str, Any]]], slots: int, day: date) -> list[dict[str, Any]]:
    """Interleave areas (round robin), then take a window that moves each
    working day, so every area comes up at least once a week."""
    pairs: list[dict[str, Any]] = []
    depth = max((len(q) for q in per_hat), default=0)
    for i in range(depth):
        for qs in per_hat:
            if i < len(qs):
                pairs.append(qs[i])
    if not pairs or slots == 0:
        return []
    if len(pairs) <= slots:
        return pairs
    start = (day.toordinal() * slots) % len(pairs)
    return [pairs[(start + k) % len(pairs)] for k in range(slots)]


async def build_for_user(conn: asyncpg.Connection, user_id: UUID, day: date) -> UUID | None:
    """Create the person's check-in for the day; returns its id, or None when
    they are not working that day. Safe to call twice."""
    existing = await conn.fetchval(
        "select id from work.checkins where user_id = $1 and day = $2", user_id, day
    )
    if existing:
        return UUID(str(existing))
    if not await conn.fetchval("select core.is_working_day($1, $2)", day, user_id):
        return None

    hats = await conn.fetch(
        """select h.id, h.name from core.hats h
            where h.status = 'active' and core.hat_responder(h.id, $1) = $2
            order by h.sort_order""",
        day,
        user_id,
    )
    per_hat: list[list[dict[str, Any]]] = []
    for h in hats:
        qs = await conn.fetch(
            """select id, prompt, answer_type::text as answer_type, choices, hat_id
                 from work.question_bank
                where hat_id = $1 and kind = 'core' and active order by sort_order""",
            h["id"],
        )
        per_hat.append([{**dict(q), "kind": "core", "hat_name": h["name"]} for q in qs])

    chosen = rotate(per_hat, core_slots(len(hats)), day)
    rhythm_kind = WEEKDAY_KIND.get(day.weekday())
    if rhythm_kind:
        rhythm = await conn.fetch(
            """select id, prompt, answer_type::text as answer_type, choices, null::uuid as hat_id
                 from work.question_bank where kind = $1::work.question_kind and active
                order by sort_order""",
            rhythm_kind,
        )
        chosen += [{**dict(q), "kind": rhythm_kind, "hat_name": None} for q in rhythm]
    chosen = chosen[:MAX_QUESTIONS]
    standing = await conn.fetch(
        """select id, prompt, answer_type::text as answer_type, choices, null::uuid as hat_id
             from work.question_bank where kind = 'standing' and active order by sort_order
            limit 2"""
    )
    chosen += [{**dict(q), "kind": "standing", "hat_name": None} for q in standing]

    cid = await conn.fetchval(
        """insert into work.checkins (user_id, day) values ($1, $2)
           on conflict (user_id, day) do nothing returning id""",
        user_id,
        day,
    )
    if cid is None:  # built concurrently
        return UUID(
            str(
                await conn.fetchval(
                    "select id from work.checkins where user_id = $1 and day = $2", user_id, day
                )
            )
        )
    for i, q in enumerate(chosen):
        await conn.execute(
            """insert into work.checkin_items
                 (checkin_id, question_id, hat_id, kind, prompt, answer_type, choices, sort_order)
               values ($1, $2, $3, $4::work.question_kind, $5, $6::work.answer_type, $7, $8)""",
            cid,
            q["id"],
            q["hat_id"],
            q["kind"],
            q["prompt"],
            q["answer_type"],
            q["choices"],
            i,
        )
    return UUID(str(cid))


async def build_all(conn: asyncpg.Connection, day: date) -> int:
    users = await conn.fetch(
        "select id from core.users where status = 'active' and role <> 'founder'"
    )
    n = 0
    for u in users:
        if await build_for_user(conn, u["id"], day):
            n += 1
    return n
