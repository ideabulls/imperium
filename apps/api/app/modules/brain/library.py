"""When may an approved answer be used again?

Only when the new question is the same question: the same words in the same
order, after ignoring capitals, spacing, closing punctuation and a few polite or
exactly equivalent openings. Shared keywords are never enough, because "Who
handles sales?" and "Who handles sales for Dangote?" need different answers.

A wrong reuse is worse than a missed one, so every doubt means "no": the question
then goes through knowledge search and Bimad's queue as usual. No AI call here."""

import re
import unicodedata
from datetime import datetime
from uuid import UUID

import asyncpg

from app.modules.brain.hub import find_posts
from app.modules.brain.knowledge import search
from app.modules.brain.records import find_records

_ACRONYMS = {"IT", "US", "WHO"}  # words with another meaning in small letters
_ASKS = r"(?=(?:who|whose|what|when|where|which|why|how)\b)"
_POLITE_START = re.compile(
    rf"^(?:please,? )?(?:(?:can|could) you (?:please )?tell me |tell me |do you know )?{_ASKS}"
)
_POLITE_END = re.compile(r",? please$")
_CLOSING = " .,;:!?…"
_WHO_RUNS = re.compile(
    r"^who (?:handles|is responsible for|is in charge of|takes care of|looks after) (?=\S)"
)

# The answer depends on what was said before, or on the day.
_CONTEXT = set(
    """it its this that these those he she him her his hers they them their theirs us
    here above same previous now today tonight yesterday tomorrow current currently latest
    recent recently next last still yet already ago""".split()
)
# The answer depends on who asks.
_PERSONAL = {"i", "me", "my", "mine", "myself"}
# The answer depends on who holds which area.
_ROLES = set(
    """who whose whom responsible responsibility responsibilities role roles duty duties
    owner backup""".split()
)


def canonical(question: str) -> str:
    """Two questions are the same question only if their canonical forms are equal.
    Names, numbers, symbols, small words and word order all stay significant."""
    q = unicodedata.normalize("NFC", question)
    q = q.translate(str.maketrans("‘’“”‐‑", "''\"\"--"))
    shouting = q == q.upper()
    q = " ".join(w if _is_acronym(w) and not shouting else w.casefold() for w in q.split())
    q = re.sub(r"(?<!\w)\"([^\"]*)\"(?!\w)", r"\1", q)
    q = re.sub(r"(?<!\w)'([^']*)'(?!\w)", r"\1", q)
    q = q.rstrip(_CLOSING)
    q = _POLITE_END.sub("", q).rstrip(_CLOSING)
    q = _POLITE_START.sub("", q)
    q = re.sub(r"^(who|what|where)'s ", r"\1 is ", q)
    # follow-up = follow up, but A-B Foods stays A-B Foods
    q = re.sub(r"(?<=[^\W\d_]{2})-(?=[^\W\d_]{2})", " ", q)
    return _WHO_RUNS.sub("who handles ", q)


def _is_acronym(word: str) -> bool:
    return re.split(r"\W", word.lstrip("\"'("))[0] in _ACRONYMS


def _words(canon: str) -> set[str]:
    # "today's" counts as "today", "i'm" as "i"
    return set(re.findall(r"\w+", canon))


async def find_reusable(
    conn: asyncpg.Connection, question: str, asker: UUID
) -> asyncpg.Record | None:
    """The approved answer (id, answer) that may be given again, or None."""
    canon = canonical(question)
    words = _words(canon)
    if not canon or words & _CONTEXT:
        return None
    rows = await conn.fetch(
        """select a.id, a.question, a.answer, a.status, q.asked_by, q.created_at as asked_at
             from ai.approved_answers a
             left join ai.drafts d on d.id = a.source_draft_id
             left join knowledge.questions q on q.id = d.record_id
            where not a.founder_only
               or exists (select 1 from core.users u where u.id = $1 and u.role = 'founder')
            order by a.created_at desc""",
        asker,
    )
    same = [r for r in rows if canonical(r["question"]) == canon]
    if words & _PERSONAL:
        same = [r for r in same if r["asked_by"] == asker]
    # Only the newest counts: an older answer never returns when it is retired.
    if not same or same[0]["status"] != "active" or same[0]["asked_at"] is None:
        return None
    lib, since = same[0], same[0]["asked_at"]
    if not await _sources_unchanged(conn, lib["id"]):
        return None
    if await _newer_evidence(conn, question, since):
        return None
    if await _newer_records(conn, question, since, asker):
        return None
    if words & _ROLES and await _areas_changed(conn, since):
        return None
    return lib


async def _sources_unchanged(conn: asyncpg.Connection, answer_id: UUID) -> bool:
    """Every source is still approved and unedited since the answer was written.
    A source that cannot be found or checked counts as changed."""
    r = await conn.fetchrow(
        """select a.status, d.body, q.unit_ids, q.created_at as asked_at
             from ai.approved_answers a
             join ai.drafts d on d.id = a.source_draft_id
             join knowledge.questions q on q.id = d.record_id
            where a.id = $1""",
        answer_id,
    )
    # Advice depends on the state of the company that day, so it is never given again.
    if r is None or r["status"] != "active" or r["body"].get("advice"):
        return False
    try:
        ids = {UUID(str(i)) for i in r["body"].get("used_ids") or r["unit_ids"]}
    except ValueError:
        return False
    if not ids:
        return False
    good = await conn.fetch(
        """select id from knowledge.units
            where id = any($1::uuid[]) and status = 'approved' and updated_at <= $2
           union all
           select id from work.decisions
            where id = any($1::uuid[]) and status = 'active'
              and coalesce(confirmed_at, created_at) <= $2
           union all
           select p.id from knowledge.hub_posts p
            where p.id = any($1::uuid[]) and p.status <> 'archived' and p.updated_at <= $2
              and not exists (select 1 from knowledge.hub_comments c
                               where c.post_id = p.id and c.created_at > $2)
           union all
           select id from knowledge.records
            where id = any($1::uuid[]) and status = 'active' and updated_at <= $2
           union all
           select h.id from core.hats h
            where h.id = any($1::uuid[]) and h.status = 'active'
              and not exists (select 1 from audit.events e
                               where e.record_type = 'hat' and e.record_id = h.id
                                 and e.occurred_at > $2)
              and not exists (select 1 from core.hat_assignments a
                                join core.users u on u.id in (a.owner_id, a.backup_id)
                               where a.hat_id = h.id and a.ends_on is null
                                 and u.status = 'deactivated')""",
        list(ids),
        r["asked_at"],
    )
    rest = ids - {g["id"] for g in good}
    # An answer may rest on an earlier approved answer, which must hold up too.
    earlier = await conn.fetch(
        "select id from ai.approved_answers where id = any($1::uuid[]) and created_at <= $2",
        list(rest),
        r["asked_at"],
    )
    if len(earlier) != len(rest):
        return False
    for e in earlier:
        if not await _sources_unchanged(conn, e["id"]):
            return False
    return True


async def _newer_evidence(conn: asyncpg.Connection, question: str, since: datetime) -> bool:
    """Would a fresh answer now be based on something shared or approved since?"""
    if any(p["changed_at"] > since for p in await find_posts(conn, question, private=False)):
        return True
    ids = [h.id for h in await search(conn, question, limit=8) if h.kind != "answer"]
    return bool(
        await conn.fetchval(
            """select exists (select 1 from knowledge.units
                               where id = any($1::uuid[]) and updated_at > $2)
                   or exists (select 1 from work.decisions
                               where id = any($1::uuid[])
                                 and coalesce(confirmed_at, created_at) > $2)""",
            ids,
            since,
        )
    )


async def _newer_records(
    conn: asyncpg.Connection, question: str, since: datetime, asker: UUID
) -> bool:
    """Founder records count for Bimad's own questions only."""
    if not await conn.fetchval("select role = 'founder' from core.users where id = $1", asker):
        return False
    return any(r["updated_at"] > since for r in await find_records(conn, question))


async def _areas_changed(conn: asyncpg.Connection, since: datetime) -> bool:
    """Did any area get a new owner or backup, or was it renamed or removed?
    Read from the audit trail, because a same-day change edits the row in place."""
    return bool(
        await conn.fetchval(
            """select exists (select 1 from audit.events
                               where record_type = 'hat' and occurred_at > $1)""",
            since,
        )
    )
