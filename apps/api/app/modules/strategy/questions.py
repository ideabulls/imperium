"""What Imperium does not know becomes a question to a named person: a draft in Bimad's
queue, then their next check-in, and the answer comes back to its hypothesis."""

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

import asyncpg
import structlog

log = structlog.get_logger()

MAX_NEW = 3  # new questions per note, so the queue stays short
SHARED_WORDS = 5  # this many of someone's private words in a row is a quote

_QUESTIONS = """
select d.id, d.body ->> 'hypothesis_id' as hypothesis_id, d.subject_user_id,
       coalesce(d.edited_body ->> 'question', d.body ->> 'question') as question,
       u.full_name as person, d.reject_reason, f.answer ->> 'value' as answer,
       f.checkin_item_id, f.answered_at,
       case when d.status = 'draft' then 'waiting_for_bimad'
            when d.status = 'rejected' then 'refused'
            when f.status = 'answered' then 'answered'
            when f.status = 'cancelled' then 'cancelled'
            else 'asked' end as state
  from ai.drafts d join core.users u on u.id = d.subject_user_id
  left join work.followups f on f.draft_id = d.id
 where d.capability_key = 'followup.question' and d.body ->> 'hypothesis_id' = any($1::text[])
 order by d.created_at
"""


async def of(conn: asyncpg.Connection, ids: Iterable[UUID]) -> dict[str, list[dict[str, Any]]]:
    """Hypothesis id -> its questions with their state and answer, oldest first."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in await conn.fetch(_QUESTIONS, [str(i) for i in ids]):
        out.setdefault(r["hypothesis_id"], []).append(dict(r))
    return out


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _private(fact: dict[str, Any]) -> bool:
    return bool(fact.get("founder_only") or fact.get("only_bimad") or "answer" in fact)


def quotes_private(question: str, person: str, facts: Iterable[dict[str, Any]]) -> bool:
    """True when the question repeats what someone else wrote only for Bimad: a check-in
    answer, a Daily Log or a post marked Only Bimad."""
    asked = _words(question)
    runs = {" ".join(asked[i : i + SHARED_WORDS]) for i in range(len(asked) - SHARED_WORDS + 1)}
    for f in facts:
        if not _private(f) or f.get("person") == person:
            continue
        for key, v in f.items():
            if key in ("ref", "person", "day", "posted", "question") or not isinstance(v, str):
                continue
            said = " " + " ".join(_words(v)) + " "
            if any(f" {r} " in said for r in runs):
                return True
    return False


async def propose(
    conn: asyncpg.Connection,
    hypothesis_id: UUID,
    statement: str,
    missing: list[dict[str, Any]],
    staff: dict[str, UUID],
    facts: list[dict[str, Any]],
    room: int,
) -> int:
    """Put the missing facts in the queue as questions; returns how many."""
    before = (await of(conn, [hypothesis_id])).get(str(hypothesis_id), [])
    # One open question per person and hypothesis, and never the same one twice.
    busy = {q["subject_user_id"] for q in before if q["state"] in ("waiting_for_bimad", "asked")}
    asked = {" ".join(_words(q["question"])) for q in before}
    made = 0
    for m in missing:
        uid = staff.get((m["person"] or "").lower())
        text = m["question"].strip()
        if made >= room or uid is None or uid in busy or len(text) < 3:
            continue
        if " ".join(_words(text)) in asked:
            continue
        if quotes_private(text, m["person"], facts):
            log.info("note.private_question_dropped", hypothesis=str(hypothesis_id))
            continue
        await conn.execute(
            """insert into ai.drafts (capability_key, subject_user_id, risk, review_window,
                   title, body, rationale)
               values ('followup.question', $1, 'medium', 1, 'Question to test a hypothesis',
                       $2, $3)""",
            uid,
            {
                "user_id": str(uid),
                "question": text,
                "source": "note",
                "hypothesis_id": str(hypothesis_id),
            },
            f"Imperium wants to know: {m['what']}. It would help to test: {statement}",
        )
        busy.add(uid)
        made += 1
    return made


async def withdraw(conn: asyncpg.Connection, hypothesis_id: UUID) -> None:
    """Bimad decided the hypothesis: questions still in the queue are no longer needed."""
    await conn.execute(
        """delete from ai.drafts where status = 'draft' and capability_key = 'followup.question'
             and body ->> 'hypothesis_id' = $1""",
        str(hypothesis_id),
    )
