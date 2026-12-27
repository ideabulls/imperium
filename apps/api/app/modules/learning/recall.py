"""What Imperium remembers when it writes: Bimad's past corrections, and approved
knowledge and decisions that bear on today. Chosen with SQL; no extra AI call.
Nothing is given before the start date, so the 30-day baseline stays as it was."""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import asyncpg

from app.core import clock
from app.modules.brain.knowledge import search

CORRECTION_DAYS = 90
CORRECTIONS = 25
KNOWLEDGE = 12
DECISIONS = 10
QUERY_WORDS = 300

ABOUT = {
    "instruction.item": "instruction",
    "followup.question": "follow-up question",
    "task.from_log": "suggested task",
    "strategy.propose": "strategy",
    "ask.answer": "answer to a question",
    "email.special": "special instruction",
    "email.exception": "message about a repeated problem",
}
BRIEF = ["instruction.item", "followup.question", "task.from_log"]
STRATEGY = ["strategy.propose"]

RULES = """

What you learned before:
- "past_corrections" lists what Bimad changed or rejected in your earlier drafts, and why. \
Do not make the same mistake again: apply the reason to comparable situations, for the same \
person or the same kind of work. A correction for one situation is not a rule for every other.
- Never mention a correction, or that Bimad corrected something, in text that staff will read."""

BRIEF_RULES = (
    RULES
    + """
- "approved_knowledge" and "active_decisions" are what the company has confirmed. Follow them, \
and prefer them to older statements elsewhere in the facts. Leave out what does not bear on today.
- For each proposal, list in "used" the refs (such as K1 or D2) of the knowledge and decisions \
it relies on. Leave it empty when it relies on none."""
)


@dataclass
class Memory:
    facts: dict[str, Any] = field(default_factory=dict)
    corrections: list[UUID] = field(default_factory=list)
    refs: dict[str, tuple[UUID, str]] = field(default_factory=dict)  # ref -> id, title

    def used(self, refs: list[str]) -> list[tuple[UUID, str]]:
        """The records behind the refs Claude named; unknown refs are dropped."""
        known = (self.refs.get(r.strip().strip("[]#").upper()) for r in refs)
        return list(dict.fromkeys(k for k in known if k))


def _cut(v: Any, n: int) -> str:
    s = " ".join(str(v or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


async def start_date(conn: asyncpg.Connection) -> date:
    v = await conn.fetchval("select value from core.settings where key = 'corrections_from'")
    return date.fromisoformat(str(v))


async def _corrections(conn: asyncpg.Connection, capabilities: list[str]) -> list[asyncpg.Record]:
    """Newest first, real mistakes before wording. Wrong facts and wrong people matter
    to every kind of draft; other mistakes only to the same kind."""
    rows: list[asyncpg.Record] = await conn.fetch(
        """select d.id, d.capability_key, d.status::text as status, d.title, d.body,
                  d.edited_body, d.mistake_type, d.decided_at, u.full_name,
                  coalesce(d.reject_reason, d.correction_note) as reason
             from ai.drafts d left join core.users u on u.id = d.subject_user_id
            where d.mistake_type is not null and d.decided_at >= $1
              and (d.capability_key = any($2::text[])
                   or (d.capability_key = any($3::text[])
                       and d.mistake_type in ('wrong_fact', 'outdated_fact', 'wrong_person')))
              -- a sensitive record serves only Bimad's own questions
              and not exists (select 1 from knowledge.records r
                               where r.section = 'sensitive_information'
                                 and d.body -> 'used_ids' ? r.id::text)
            order by (d.mistake_type = 'wording'), d.decided_at desc limit $4""",
        clock.now_wat() - timedelta(days=CORRECTION_DAYS),
        capabilities,
        list(ABOUT),
        CORRECTIONS,
    )
    return rows


def _as_fact(d: asyncpg.Record) -> dict[str, Any]:
    from app.modules.learning.engine import MISTAKE, change_of

    return {
        "date": d["decided_at"].astimezone(clock.WAT).date().isoformat(),
        "about": ABOUT[d["capability_key"]],
        "person": d["full_name"],
        "mistake": MISTAKE[d["mistake_type"]],
        "result": "rejected" if d["status"] == "rejected" else "changed",
        "what": _cut(change_of(d), 700),
        "reason": _cut(d["reason"], 400) or None,
    }


def _words(facts: dict[str, Any]) -> str:
    """The words of today's open work: what knowledge search looks for."""
    parts: list[str] = []
    for p in facts["people"]:
        for t in p["open_tasks"]:
            parts += [t["title"], t["blocked_reason"] or "", t["pushback_reason"] or ""]
        parts += [str(a["answer"] or "") for a in p["answers"]]
        log = p["last_daily_log"] or {}
        parts += [str(log.get(k) or "") for k in ("blocked", "needs", "did")]
    parts += [c["title"] for c in facts["shared_context"]]
    words = dict.fromkeys(re.findall(r"[^\W\d_]{4,}", " ".join(parts).lower()))
    return " ".join(list(words)[:QUERY_WORDS])


async def for_brief(conn: asyncpg.Connection, day: date, facts: dict[str, Any]) -> Memory | None:
    """None before the start date."""
    if day < await start_date(conn):
        return None
    m = Memory()
    rows = await _corrections(conn, BRIEF)
    m.corrections = [r["id"] for r in rows]
    hits = await search(conn, _words(facts), limit=60)
    units = await conn.fetch(
        """select id, kind, title, coalesce(do_next_time, body) as text from knowledge.units
            where id = any($1::uuid[]) and status = 'approved'
            order by array_position($1::uuid[], id)""",
        [h.id for h in hits if h.kind == "knowledge"][:KNOWLEDGE],
    )
    # Decisions that match today's work first, then the newest.
    decisions = await conn.fetch(
        """select id, title, decision as text from work.decisions where status = 'active'
            order by array_position($1::uuid[], id) nulls last, decided_on desc limit $2""",
        [h.id for h in hits if h.kind == "decision"],
        DECISIONS,
    )
    m.refs = {f"K{n}": (u["id"], u["title"]) for n, u in enumerate(units, 1)}
    m.refs |= {f"D{n}": (d["id"], d["title"]) for n, d in enumerate(decisions, 1)}
    m.facts = {
        "past_corrections": [_as_fact(r) for r in rows],
        "approved_knowledge": [
            {"ref": f"K{n}", "kind": u["kind"], "title": u["title"], "text": _cut(u["text"], 400)}
            for n, u in enumerate(units, 1)
        ],
        "active_decisions": [
            {"ref": f"D{n}", "title": d["title"], "decision": _cut(d["text"], 300)}
            for n, d in enumerate(decisions, 1)
        ],
    }
    return m


async def for_strategy(conn: asyncpg.Connection, day: date) -> Memory | None:
    """Corrections only: strategy reviews already read knowledge and decisions."""
    if day < await start_date(conn):
        return None
    rows = await _corrections(conn, STRATEGY)
    return Memory({"past_corrections": [_as_fact(r) for r in rows]}, [r["id"] for r in rows])
