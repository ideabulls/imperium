"""Question engine: decides what each person is asked each morning.

Rules only, no AI (design section G): follow-ups first (from Sprint 3), then
core questions rotated across the person's responsibility areas, then the
day's weekly-rhythm questions, up to 8; plus 2 standing questions. Areas whose
owner is away are asked of the backup. When a person has both primary and
secondary areas, primary areas come up about twice as often. Nobody gets a
check-in on a day off their own working schedule (employee profile).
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


def _interleave(per_hat: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    depth = max((len(q) for q in per_hat), default=0)
    for i in range(depth):
        for qs in per_hat:
            if i < len(qs):
                out.append(qs[i])
    return out


def rotate(
    per_hat: list[list[dict[str, Any]]],
    slots: int,
    day: date,
    primary: list[bool] | None = None,
) -> list[dict[str, Any]]:
    """Interleave areas (round robin), then take a window that moves each
    working day, so every area comes up at least once a week. When areas are
    a mix of primary and secondary, primary areas enter the cycle twice, and
    the window skips repeats so a day never asks the same question twice."""
    pairs: list[dict[str, Any]]
    if primary and len(set(primary)) > 1:
        main = _interleave([qs for qs, p in zip(per_hat, primary, strict=True) if p])
        side = _interleave([qs for qs, p in zip(per_hat, primary, strict=True) if not p])
        pairs = []
        if main and side:
            for k in range(max(-(-len(main) // 2), len(side))):
                pairs += [main[2 * k % len(main)], main[(2 * k + 1) % len(main)]]
                pairs.append(side[k % len(side)])
        else:
            pairs = main or side
    else:
        pairs = _interleave(per_hat)
    if not pairs or slots == 0:
        return []
    start = (day.toordinal() * slots) % len(pairs)
    out: list[dict[str, Any]] = []
    for k in range(len(pairs)):
        q = pairs[(start + k) % len(pairs)]
        if not any(q is x for x in out):
            out.append(q)
        if len(out) == slots:
            break
    return out


async def build_for_user(conn: asyncpg.Connection, user_id: UUID, day: date) -> UUID | None:
    """Create the person's check-in for the day; returns its id, or None when
    they are not working that day. Safe to call twice."""
    existing = await conn.fetchval(
        "select id from work.checkins where user_id = $1 and day = $2", user_id, day
    )
    if existing:
        return UUID(str(existing))
    if not await conn.fetchval("select core.works_on($2, $1)", day, user_id):
        return None

    hats = await conn.fetch(
        """select h.id, h.name,
                  coalesce((select a.weight from core.hat_assignments a
                             where a.hat_id = h.id and a.starts_on <= $1
                               and (a.ends_on is null or a.ends_on >= $1)
                             order by a.starts_on desc limit 1), 'primary') = 'primary'
                    as is_primary
             from core.hats h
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

    followups = await conn.fetch(
        """select id, question from work.followups
            where user_id = $1 and status = 'pending' and ask_on <= $2
            order by created_at limit $3""",
        user_id,
        day,
        MAX_QUESTIONS,
    )
    chosen = [
        {
            "id": None,
            "prompt": f["question"],
            "answer_type": "text",
            "choices": None,
            "hat_id": None,
            "kind": "follow_up",
            "hat_name": None,
            "followup_id": f["id"],
        }
        for f in followups
    ]
    chosen += rotate(per_hat, core_slots(len(hats)), day, [h["is_primary"] for h in hats])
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
        fid = q.get("followup_id")
        item = await conn.fetchval(
            """insert into work.checkin_items
                 (checkin_id, question_id, hat_id, kind, prompt, answer_type, choices, sort_order,
                  ref_type, ref_id)
               values ($1, $2, $3, $4::work.question_kind, $5, $6::work.answer_type, $7, $8,
                       $9, $10)
               returning id""",
            cid,
            q["id"],
            q["hat_id"],
            q["kind"],
            q["prompt"],
            q["answer_type"],
            q["choices"],
            i,
            "followup" if fid else None,
            fid,
        )
        if fid:
            await conn.execute(
                "update work.followups set status = 'asked', checkin_item_id = $2 where id = $1",
                fid,
                item,
            )
    return UUID(str(cid))


async def ask_now(conn: asyncpg.Connection, followup_id: UUID, checkin_id: UUID) -> None:
    """Put a follow-up at the top of a check-in that is already open today."""
    f = await conn.fetchrow("select question from work.followups where id = $1", followup_id)
    item = await conn.fetchval(
        """insert into work.checkin_items
             (checkin_id, kind, prompt, answer_type, sort_order, ref_type, ref_id)
           values ($1, 'follow_up', $2, 'text',
                   (select coalesce(min(sort_order), 0) - 1 from work.checkin_items
                     where checkin_id = $1),
                   'followup', $3)
           returning id""",
        checkin_id,
        f["question"],
        followup_id,
    )
    await conn.execute(
        "update work.followups set status = 'asked', checkin_item_id = $2 where id = $1",
        followup_id,
        item,
    )


async def build_all(conn: asyncpg.Connection, day: date) -> int:
    users = await conn.fetch(
        "select id from core.users where status = 'active' and role <> 'founder'"
    )
    n = 0
    for u in users:
        if await build_for_user(conn, u["id"], day):
            n += 1
    return n
