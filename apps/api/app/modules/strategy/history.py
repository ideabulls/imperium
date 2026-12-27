"""What Imperium can learn from later on: how past work turned out, and older
records on the same subject. Plain SQL; no AI call here."""

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import asyncpg

from app.core import clock
from app.modules.brain import records
from app.modules.brain.knowledge import query_words

OUTCOME_DAYS = 180
PER_KIND = 6  # older records of each kind that may join one request
TEXT = 600

# Confirmed by Bimad. Everything else is what one person reported.
VERIFIED = {"knowledge_unit", "decision", "objective", "initiative", "answer", "founder_fact"}

RULES = """
- closed_initiatives, finished_tasks, withdrawn_decisions and rejected_proposals show how earlier
  ideas turned out. Learn from them: build on what helped, and do not suggest again what failed or
  was refused unless you can say what has changed since."""
RULES += records.RULES


def cut(v: Any, n: int) -> str:
    s = " ".join(str(v or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


async def outcomes(
    conn: asyncpg.Connection, day: date, ref_for: Callable[[str, str, UUID], str]
) -> dict[str, list[dict[str, Any]]]:
    """Closed strategies, finished tasks, withdrawn decisions and refused proposals."""
    since = day - timedelta(days=OUTCOME_DAYS)
    closed = await conn.fetch(
        """select i.id, i.number, i.title, i.category, i.status, i.outcome_note,
                  (i.closed_at at time zone 'Africa/Lagos')::date::text as closed_on,
                  i.benefit_amount::float8 as expected, i.benefit_currency as expected_in,
                  i.actual_benefit_amount::float8 as actual, i.actual_benefit_currency as actual_in,
                  i.actual_benefit_evidence, i.imperium_share,
                  (select coalesce(json_agg(json_build_object('title', k.title,
                            'start', k.start_value, 'target', k.target_value,
                            'end', k.current_value, 'unit', k.unit) order by k.sort_order), '[]')
                     from work.key_results k where k.initiative_id = i.id) as measures
             from work.initiatives i
            where i.status in ('succeeded', 'failed', 'stopped')
            order by i.closed_at desc limit 20"""
    )
    # Tasks that a recommendation or a strategy led to first: their result teaches most.
    tasks = await conn.fetch(
        """select t.id, t.number, t.title, u.full_name as owner, t.state::text as state,
                  t.proof, t.helped, t.closed_reason, t.slip_count,
                  coalesce((t.verified_at at time zone 'Africa/Lagos')::date,
                           (t.updated_at at time zone 'Africa/Lagos')::date)::text as finished_on
             from work.tasks t left join core.users u on u.id = t.owner_id
            where t.state in ('verified', 'cancelled') and t.updated_at >= $1::date
            order by (t.helped in ('yes', 'no')) is true desc,
                     (t.source_draft_id is not null or t.initiative_id is not null) desc,
                     t.updated_at desc limit 40""",
        since,
    )
    decisions = await conn.fetch(
        """select id, title, decision, status, reversed_reason, decided_on::text as day
             from work.decisions where status in ('reversed', 'rejected') and decided_on >= $1
            order by decided_on desc limit 15""",
        since,
    )
    rejected = await conn.fetch(
        """select title, reject_reason, decided_at from ai.drafts
            where capability_key = 'strategy.propose' and status = 'rejected'
              and decided_at >= $1::date
            order by decided_at desc limit 15""",
        since,
    )
    return {
        "closed_initiatives": [
            {
                "ref": ref_for(f"S-{r['number']}", "initiative", r["id"]),
                "title": r["title"],
                "category": r["category"],
                "result": r["status"],
                "closed_on": r["closed_on"],
                "what_happened": cut(r["outcome_note"], TEXT),
                "measures": r["measures"],
                "expected_benefit": _money(r["expected"], r["expected_in"]),
                "actual_benefit": _money(r["actual"], r["actual_in"]),
                "benefit_evidence": cut(r["actual_benefit_evidence"], 300) or None,
                "due_to_imperium": r["imperium_share"],
            }
            for r in closed
        ],
        "finished_tasks": [
            {
                "ref": ref_for(f"T{r['number']}", "task", r["id"]),
                "title": r["title"],
                "owner": r["owner"],
                "result": r["state"],
                "finished_on": r["finished_on"],
                "proof": cut(r["proof"], 300) or None,
                "recommendation_helped": r["helped"],
                "cancelled_because": cut(r["closed_reason"], 200) or None,
                "slips": r["slip_count"],
            }
            for r in tasks
        ],
        "withdrawn_decisions": [
            {
                "ref": ref_for(f"W{n}", "decision", r["id"]),
                "day": r["day"],
                "title": r["title"],
                "decision": cut(r["decision"], 300),
                "result": r["status"],
                "reason": cut(r["reversed_reason"], 300) or None,
            }
            for n, r in enumerate(decisions, start=1)
        ],
        "rejected_proposals": [
            {
                "title": r["title"],
                "rejected_on": r["decided_at"].astimezone(clock.WAT).date().isoformat(),
                "reason": cut(r["reject_reason"], 300),
            }
            for r in rejected
        ],
    }


def _money(amount: float | None, currency: str | None) -> str | None:
    return None if amount is None else f"{currency} {amount:,.0f}"


_LOG = "concat_ws(' ', l.did, l.blocked, l.need, l.learned, l.notes)"
_MEETING = "concat_ws(' ', m.title, m.counterpart, m.summary)"
_TASK = (
    "concat_ws(' ', t.title, t.description, t.proof, t.blocked_reason, t.pushback_reason,"
    " t.closed_reason)"
)


async def find_records(
    conn: asyncpg.Connection, subject: str
) -> list[tuple[str, UUID, dict[str, Any]]]:
    """Check-in answers, Daily Logs, meetings and tasks about the subject, however old:
    (record type, id, fact), best match first. For answers to Bimad only: these records
    are private to the person and Bimad."""
    words = query_words(subject)
    if not words:
        return []
    q = " | ".join(words)
    found: list[tuple[str, UUID, dict[str, Any]]] = []

    async def add(record: str, sql: str) -> None:
        for r in await conn.fetch(sql, q, PER_KIND):
            fact = {k: v for k, v in r.items() if k != "id" and v not in (None, "")}
            found.append((record, r["id"], fact))

    match = "to_tsvector('english', {0}) @@ to_tsquery('english', $1)"
    best = "ts_rank(to_tsvector('english', {0}), to_tsquery('english', $1)) desc"
    answer = "concat_ws(' ', i.prompt, i.answer ->> 'value')"
    said = "coalesce(i.answer ->> 'value', '')"
    await add(
        "checkin_item",
        f"""select i.id, c.day::text as day, u.full_name as person, i.prompt as question,
                   left(i.answer ->> 'value', {TEXT}) as answer
              from work.checkin_items i join work.checkins c on c.id = i.checkin_id
              join core.users u on u.id = c.user_id
             where {match.format(said)}
             order by {best.format(answer)}, c.day desc limit $2""",
    )
    await add(
        "daily_log",
        f"""select l.id, l.day::text as day, u.full_name as person,
                   left(l.did, {TEXT}) as did, left(l.blocked, {TEXT}) as blocked,
                   left(l.need, {TEXT}) as need, left(l.learned, {TEXT}) as learned,
                   true as founder_only
              from work.daily_logs l join core.users u on u.id = l.user_id
             where l.submitted_at is not null and {match.format(_LOG)}
             order by {best.format(_LOG)}, l.day desc limit $2""",
    )
    await add(
        "meeting",
        f"""select m.id, m.held_on::text as day, m.title, m.kind, m.counterpart,
                   left(m.summary, {2 * TEXT}) as summary
              from work.meetings m
             where {match.format(_MEETING)}
             order by {best.format(_MEETING)}, m.held_on desc limit $2""",
    )
    await add(
        "task",
        f"""select t.id, t.number, t.title, u.full_name as owner, t.state::text as state,
                   t.due_on::text as due_on, left(t.proof, 300) as proof,
                   t.helped as recommendation_helped
              from work.tasks t left join core.users u on u.id = t.owner_id
             where {match.format(_TASK)}
             order by {best.format(_TASK)}, t.updated_at desc limit $2""",
    )
    return found
