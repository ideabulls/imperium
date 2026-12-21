"""The memory test: 30 questions with verified answers.

Weekly search check (no AI): is the right record among the first 8 search results?
Full run on days 1, 30, 60 and 90: Imperium answers every question the way it
answers staff, and Bimad marks the answers. A run writes only to its own table: no
question, knowledge gap, draft or approved answer comes from it."""

import asyncio
import re
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import structlog

from app.ai import gateway
from app.core import db
from app.modules.brain.ask import Evidence, compose, gather
from app.modules.brain.common import founder_id, notify
from app.modules.brain.library import find_reusable

log = structlog.get_logger()

BANK_SIZE = 30
RUN_DAYS = (1, 30, 60, 90)
AT_ONCE = 3  # answers written at the same time

# Every record that may prove an answer, as staff can see it.
RECORDS = """
select 'knowledge' as kind, id, title, body as text, updated_at as changed_at
  from knowledge.units where status = 'approved'
union all
select 'decision', id, title, decision, coalesce(confirmed_at, created_at)
  from work.decisions where status = 'active'
union all
select 'area', h.id, h.name,
       'Owner: ' || coalesce(o.full_name, 'nobody yet')
         || coalesce(', backup: ' || b.full_name, ''),
       coalesce((select max(e.occurred_at) from audit.events e
                  where e.record_type = 'hat' and e.record_id = h.id), h.created_at)
  from core.hats h
  left join core.hat_assignments a on a.hat_id = h.id and a.ends_on is null
  left join core.users o on o.id = a.owner_id
  left join core.users b on b.id = a.backup_id
 where h.status = 'active'
"""


async def bank(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    """The approved questions. record_title is null when no record proves the answer
    now, because none was chosen or because it was retired or reversed since."""
    rows: list[asyncpg.Record] = await conn.fetch(
        f"""select q.*, r.title as record_title from knowledge.test_questions q
              left join ({RECORDS}) r on r.kind = q.record_kind and r.id = q.record_id
             where q.status = 'approved' order by q.number"""
    )
    return rows


def rank_of(ev: Evidence, record_id: UUID | None) -> int | None:
    """Place of the right record in what Imperium was given, from 1. Areas are given
    as one list after the search results."""
    ids = [h.id for h in ev.hits] + [a["id"] for a in ev.areas]
    return ids.index(record_id) + 1 if record_id in ids else None


async def search_check(conn: asyncpg.Connection) -> list[tuple[asyncpg.Record, int | None]]:
    out = []
    for q in await bank(conn):
        ev = await gather(conn, q["question"]) if q["record_title"] else None
        out.append((q, rank_of(ev, q["record_id"]) if ev else None))
    return out


def _plain(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.casefold())
    return " " + " ".join(re.findall(r"\w+", text)) + " "


def has_terms(answer: str, terms: list[str]) -> bool:
    """Every key term appears as whole words, whatever the capitals or commas."""
    plain = _plain(answer)
    return bool(terms) and all(_plain(t) in plain for t in terms)


def suggest(has_record: bool, found: bool, knows: bool, answer: str, terms: list[str]) -> str:
    """A first mark for Bimad to confirm. "Outdated" needs judgement, so it is
    never suggested."""
    if not has_record:
        return "unsupported" if knows else "coverage_gap"
    if knows and has_terms(answer, terms):
        return "correct"
    return "incorrect" if found else "retrieval_failure"


# Runs ---------------------------------------------------------------------------


async def start(conn: asyncpg.Connection, label: str) -> UUID:
    """Copy the approved questions into a new run and queue the answering."""
    run_id = uuid4()
    for q in await bank(conn):
        await conn.execute(
            """insert into knowledge.test_results (run_id, run_label, question_id, topic, question,
                   expected_answer, key_terms, record_title)
               values ($1, $2, $3, $4, $5, $6, $7, $8)""",
            run_id,
            label,
            q["id"],
            q["topic"],
            q["question"],
            q["expected_answer"],
            q["key_terms"],
            q["record_title"],
        )
    await enqueue(conn, run_id)
    return run_id


async def enqueue(conn: asyncpg.Connection, run_id: UUID) -> None:
    await conn.execute(
        "insert into ops.jobs (kind, payload, max_attempts) values ('memory.run', $1, 3)",
        {"run_id": str(run_id)},
    )


async def _answer(conn_free: asyncio.Semaphore, r: asyncpg.Record, founder: UUID) -> bool:
    async with conn_free:
        async with db.connection() as conn:
            record_id = await conn.fetchval(
                "select record_id from knowledge.test_questions where id = $1", r["question_id"]
            )
            ev = await gather(conn, r["question"])
            lib = await find_reusable(conn, r["question"], founder)
        rank = rank_of(ev, record_id) if r["record_title"] else None
        mode, knows, answer, cost = "none", False, "", 0
        if lib:
            mode, knows, answer = "library", True, lib["answer"]
        elif ev.hits or ev.areas:
            try:
                a, res = await compose(r["question"], ev, "memory.test")
            except gateway.AIRefused as e:
                async with db.connection() as conn:
                    await conn.execute(
                        "update knowledge.test_results set status = 'failed', error = $2 "
                        "where id = $1",
                        r["id"],
                        str(e)[:300],
                    )
                return False
            mode, knows, answer, cost = "ai", a.answered, a.answer, res.cost_usd_micros
        async with db.connection() as conn:
            await conn.execute(
                """update knowledge.test_results set status = 'answered', rank = $2, mode = $3,
                          knows = $4, answer = $5, cost_usd_micros = $6, suggested = $7,
                          error = null, answered_at = now()
                    where id = $1""",
                r["id"],
                rank,
                mode,
                knows,
                answer or None,
                cost,
                suggest(
                    r["record_title"] is not None, rank is not None, knows, answer, r["key_terms"]
                ),
            )
        return True


async def run_job(payload: dict[str, Any]) -> str:
    """Answers what is still unanswered, so a restart never pays twice."""
    run_id = UUID(str(payload["run_id"]))
    async with db.connection() as conn:
        founder = await founder_id(conn)
        rows = await conn.fetch(
            """select * from knowledge.test_results
                where run_id = $1 and status <> 'answered' order by question""",
            run_id,
        )
    if founder is None or not rows:
        return "nothing to answer"
    free = asyncio.Semaphore(AT_ONCE)
    done = await asyncio.gather(*(_answer(free, r, founder) for r in rows))
    failed = done.count(False)
    label = rows[0]["run_label"]
    async with db.transaction() as conn:
        await notify(
            conn,
            founder,
            "memory.test",
            "memory_test",
            run_id,
            f"{label} memory test: {failed} answers failed, open it to try those again"
            if failed
            else f"{label} memory test is ready for you to mark",
        )
    return f"{len(done) - failed} answered, {failed} failed"


async def day_one(conn: asyncpg.Connection) -> date:
    v = await conn.fetchval("select value from core.settings where key = 'learning_day_one'")
    return date.fromisoformat(str(v))


async def schedule_job(day: date) -> str:
    async with db.transaction() as conn:
        n = (day - await day_one(conn)).days + 1
        if n not in RUN_DAYS:
            return f"day {n}: no memory test"
        label = f"Day {n}"
        if await conn.fetchval(
            "select exists (select 1 from knowledge.test_results where run_label = $1)", label
        ):
            return f"{label} already ran"
        ready = len(await bank(conn))
        if ready < BANK_SIZE:
            founder = await founder_id(conn)
            if founder:
                await notify(
                    conn,
                    founder,
                    "memory.test",
                    "memory_test",
                    uuid4(),
                    f"{label} memory test did not run: {ready} of {BANK_SIZE} questions approved",
                )
            return f"{label}: only {ready} questions approved"
        await start(conn, label)
    return f"{label} started"


# For the Saturday report --------------------------------------------------------


async def coverage(conn: asyncpg.Connection) -> tuple[int, int, list[dict[str, Any]]]:
    """Found, asked, and one entry per question with what the search check saw."""
    out, found = [], 0
    for q, rank in await search_check(conn):
        found += rank is not None
        if rank:
            state = f"Found: {q['record_title']}"
        elif q["record_title"]:
            state = f"Not found by search: {q['record_title']}"
        else:
            state = "No record yet"
        out.append({"question": q["question"], "found": rank is not None, "state": state})
    return found, len(out), out


async def last_run(conn: asyncpg.Connection, before: datetime) -> list[asyncpg.Record]:
    """The newest full run started by then. Runs with fewer questions are trials."""
    rows: list[asyncpg.Record] = await conn.fetch(
        """select * from knowledge.test_results where run_id = (
             select run_id from knowledge.test_results where run_started_at < $1
              group by run_id having count(*) >= $2
              order by min(run_started_at) desc limit 1)
            order by question""",
        before,
        BANK_SIZE,
    )
    return rows


async def first_questions(conn: asyncpg.Connection) -> set[UUID]:
    rows = await conn.fetch(
        """select question_id from knowledge.test_results where run_id = (
             select run_id from knowledge.test_results group by run_id having count(*) >= $1
              order by min(run_started_at) limit 1)""",
        BANK_SIZE,
    )
    return {r["question_id"] for r in rows}


def next_runs(first: date) -> list[tuple[str, date]]:
    return [(f"Day {n}", first + timedelta(days=n - 1)) for n in RUN_DAYS]
