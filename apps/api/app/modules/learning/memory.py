"""The memory test: 20 facts with their right answers, and 10 real business problems.

Weekly check (no AI): is each fact in what Imperium would read for that question,
wherever it was shared? Full run on days 1, 30, 60 and 90: Imperium answers every
question the way it answers Bimad, who marks the facts and how useful the advice is.
A run writes only to its own table: no question, knowledge gap, draft or approved
answer comes from it."""

import asyncio
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import structlog

from app.ai import gateway
from app.core import db
from app.modules.brain.ask import Evidence, compose, gather, write_advice
from app.modules.brain.common import founder_id, notify
from app.modules.brain.library import find_reusable
from app.modules.brain.records import fact as record_fact

log = structlog.get_logger()

SIZES = {"fact": 20, "problem": 10}
BANK_SIZE = sum(SIZES.values())
RUN_DAYS = (1, 30, 60, 90)
AT_ONCE = 4  # answers written at the same time


async def bank(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await conn.fetch(
        "select * from knowledge.test_questions where status = 'approved' order by number"
    )
    return rows


def _records(ev: Evidence) -> list[tuple[str, str]]:
    """Title and full text of everything Imperium would read for a question."""
    out = [
        (
            u["title"],
            " ".join(str(u[k] or "") for k in ("title", "body", "what_happened", "do_next_time")),
        )
        for u in ev.units
    ]
    out += [(h.title, f"{h.title} {h.snippet}") for h in ev.hits if h.kind != "knowledge"]
    out += [
        (f"{p['title']}, shared by {p['person']}", f"{p['title']} {p['body']} {p['replies'] or ''}")
        for p in ev.posts
    ]
    out += [
        (r["title"], " ".join(str(v) for v in record_fact(r, 8000).values())) for r in ev.records
    ]
    # Every area is read for "who" questions; only the one asked about can hold the answer.
    out += [
        (f"{a['name']} (Areas)", f"{a['name']} {a['owner'] or ''} {a['backup'] or ''}")
        for a in ev.areas
        if a["named"]
    ]
    return out


def held_by(ev: Evidence, terms: list[str]) -> tuple[int, str] | None:
    """The first record with every key word of the right answer: its place and title."""
    for n, (title, text) in enumerate(_records(ev), 1):
        if has_terms(text, terms):
            return n, title
    return None


async def known_from(
    conn: asyncpg.Connection, question: str, terms: list[str], private: bool
) -> str | None:
    """Where Imperium knows this from now, without AI. `private` also looks at what
    only Bimad may see."""
    found = held_by(await gather(conn, question, private=private), terms) if terms else None
    return found[1] if found else None


def _plain(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.casefold())
    return " " + " ".join(re.findall(r"\w+", text)) + " "


def has_terms(answer: str, terms: list[str]) -> bool:
    """Every key term appears as whole words, whatever the capitals or commas."""
    plain = _plain(answer)
    return bool(terms) and all(_plain(t) in plain for t in terms)


def suggest(known: bool, knows: bool, answer: str, terms: list[str]) -> str:
    """A first mark for a fact, for Bimad to confirm. "Outdated" needs judgement, so it
    is never suggested, and neither is a mark for advice."""
    if knows and has_terms(answer, terms):
        return "correct"
    if known:
        return "incorrect"
    return "unsupported" if knows else "coverage_gap"


# Runs ---------------------------------------------------------------------------


async def start(conn: asyncpg.Connection, label: str) -> UUID:
    """Copy the approved questions into a new run and queue the answering."""
    run_id = uuid4()
    for q in await bank(conn):
        await conn.execute(
            """insert into knowledge.test_results (run_id, run_label, question_id, kind, topic,
                   question, expected_answer, key_terms)
               values ($1, $2, $3, $4, $5, $6, $7, $8)""",
            run_id,
            label,
            q["id"],
            q["kind"],
            q["topic"],
            q["question"],
            q["expected_answer"],
            q["key_terms"],
        )
    await enqueue(conn, run_id)
    return run_id


async def enqueue(conn: asyncpg.Connection, run_id: UUID) -> None:
    await conn.execute(
        "insert into ops.jobs (kind, payload, max_attempts) values ('memory.run', $1, 3)",
        {"run_id": str(run_id)},
    )


@dataclass
class Answer:
    mode: str = "none"
    knows: bool = False
    text: str = ""
    cost: int = 0
    held: tuple[int, str] | None = None
    suggested: str | None = None


async def _fact(r: asyncpg.Record, founder: UUID) -> Answer:
    async with db.connection() as conn:
        ev = await gather(conn, r["question"], private=True)
        lib = await find_reusable(conn, r["question"], founder)
    out = Answer(held=held_by(ev, r["key_terms"]))
    if lib:
        out.mode, out.knows, out.text = "library", True, lib["answer"]
    elif not ev.empty:
        a, res = await compose(r["question"], ev, "memory.test")
        out.mode, out.knows, out.text, out.cost = "ai", a.answered, a.answer, res.cost_usd_micros
    out.suggested = suggest(out.held is not None, out.knows, out.text, r["key_terms"])
    return out


async def _problem(r: asyncpg.Record) -> Answer:
    w = await write_advice(r["question"], True, "Bimad", "memory.test")
    return Answer("ai", True, w.text, w.cost_usd_micros)


async def _answer(free: asyncio.Semaphore, r: asyncpg.Record, founder: UUID) -> bool:
    """The answer Bimad would get, because only Bimad sees the results."""
    async with free:
        try:
            a = await (_problem(r) if r["kind"] == "problem" else _fact(r, founder))
        except gateway.AIRefused as e:
            async with db.connection() as conn:
                await conn.execute(
                    "update knowledge.test_results set status = 'failed', error = $2 where id = $1",
                    r["id"],
                    str(e)[:300],
                )
            return False
        async with db.connection() as conn:
            await conn.execute(
                """update knowledge.test_results set status = 'answered', rank = $2,
                          record_title = $3, mode = $4, knows = $5, answer = $6,
                          cost_usd_micros = $7, suggested = $8, error = null, answered_at = now()
                    where id = $1""",
                r["id"],
                a.held[0] if a.held else None,
                a.held[1] if a.held else None,
                a.mode,
                a.knows,
                a.text or None,
                a.cost,
                a.suggested,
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
    """Facts Imperium knows now, facts asked, and one entry per fact. No AI."""
    out: list[dict[str, Any]] = []
    for q in await bank(conn):
        if q["kind"] == "fact":
            source = await known_from(conn, q["question"], q["key_terms"], private=True)
            state = f"Known from: {source}" if source else "Nobody has shared this yet"
            out.append({"question": q["question"], "found": source is not None, "state": state})
    return sum(q["found"] for q in out), len(out), out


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
