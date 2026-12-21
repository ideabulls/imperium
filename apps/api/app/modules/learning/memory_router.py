"""Memory test screens. The knowledge curator and Bimad write the questions; only
Bimad approves them, starts a run, and sees and marks the answers."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn
from app.modules.brain.common import founder_id, need_curator, notify
from app.modules.learning import memory

router = APIRouter(prefix="/memory-test", tags=["memory-test"])

Topic = Literal[
    "employees",
    "responsibilities",
    "customers",
    "vendors",
    "finance",
    "operations",
    "projects",
    "procedures",
    "decisions",
    "lessons",
]
Kind = Literal["knowledge", "decision", "area"]
Mark = Literal[
    "correct", "incorrect", "unsupported", "outdated", "retrieval_failure", "coverage_gap"
]


class RecordRef(BaseModel):
    kind: Kind
    id: UUID
    title: str
    text: str


class QuestionBody(BaseModel):
    topic: Topic
    question: str = Field(min_length=5, max_length=500)
    expected_answer: str | None = Field(default=None, max_length=2000)
    key_terms: list[str] = Field(default=[], max_length=8)
    record_kind: Kind | None = None
    record_id: UUID | None = None


class TestQuestion(BaseModel):
    id: UUID
    number: int
    topic: Topic
    question: str
    expected_answer: str | None
    key_terms: list[str]
    record_kind: Kind | None
    record_id: UUID | None
    record_title: str | None
    record_text: str | None
    # none: no record chosen; gone: retired or reversed; changed: edited since Bimad confirmed
    record_state: Literal["none", "gone", "changed", "ok"]
    status: Literal["draft", "approved", "retired"]
    drafted_by_name: str | None
    confirmed_at: datetime | None


class Bank(BaseModel):
    size: int
    approved: int
    questions: list[TestQuestion]


class ActionBody(BaseModel):
    action: Literal["approve", "retire", "reopen"]


class Planned(BaseModel):
    label: str
    day: date


class RunSummary(BaseModel):
    run_id: UUID
    label: str
    started_at: datetime
    asked: int
    answered: int
    failed: int
    marked: int
    full: bool
    running: bool
    marks: dict[str, int]
    cost_usd: float


class Runs(BaseModel):
    planned: list[Planned]
    runs: list[RunSummary]


class Result(BaseModel):
    id: UUID
    topic: Topic
    question: str
    expected_answer: str | None
    key_terms: list[str]
    record_title: str | None
    status: str
    rank: int | None
    mode: str | None
    knows: bool | None
    answer: str | None
    error: str | None
    suggested: Mark | None
    mark: Mark | None
    note: str | None


class Run(RunSummary):
    results: list[Result]


class MarkBody(BaseModel):
    mark: Mark
    note: str | None = Field(default=None, max_length=1000)


_QUESTIONS = f"""
select q.*, u.full_name as drafted_by_name, r.title as record_title, r.text as record_text,
       case when q.record_id is null then 'none' when r.id is null then 'gone'
            when q.confirmed_at < r.changed_at then 'changed' else 'ok' end as record_state
  from knowledge.test_questions q
  left join core.users u on u.id = q.drafted_by
  left join ({memory.RECORDS}) r on r.kind = q.record_kind and r.id = q.record_id
"""


async def _one(conn: asyncpg.Connection, qid: UUID) -> TestQuestion:
    r = await conn.fetchrow(_QUESTIONS + " where q.id = $1", qid)
    if r is None:
        raise ApiError(404, "not_found", "No such test question")
    return TestQuestion(**dict(r))


async def _values(conn: asyncpg.Connection, b: QuestionBody) -> list[object]:
    if (b.record_kind is None) != (b.record_id is None):
        raise ApiError(422, "invalid", "Choose the record that proves the answer")
    if b.record_id and not await conn.fetchval(
        f"select exists (select 1 from ({memory.RECORDS}) r where r.kind = $1 and r.id = $2)",
        b.record_kind,
        b.record_id,
    ):
        raise ApiError(422, "invalid", "That record is not approved or in force")
    terms = list(dict.fromkeys(t.strip() for t in b.key_terms if t.strip()))
    if b.expected_answer and terms and not memory.has_terms(b.expected_answer, terms):
        raise ApiError(422, "invalid", "The expected answer must contain every key term")
    return [
        b.topic,
        b.question.strip(),
        (b.expected_answer or "").strip() or None,
        terms,
        b.record_kind,
        b.record_id,
    ]


@router.get("/records", response_model=list[RecordRef])
async def records(user: SignedIn) -> list[RecordRef]:
    need_curator(user)
    async with db.connection() as conn:
        rows = await conn.fetch(
            f"select kind, id, title, left(text, 400) as text from ({memory.RECORDS}) r "
            "order by kind, title limit 1000"
        )
    return [RecordRef(**dict(r)) for r in rows]


@router.get("/questions", response_model=Bank)
async def questions(user: SignedIn) -> Bank:
    need_curator(user)
    async with db.connection() as conn:
        rows = await conn.fetch(_QUESTIONS + " where q.status <> 'retired' order by q.number")
    return Bank(
        size=memory.BANK_SIZE,
        approved=sum(r["status"] == "approved" for r in rows),
        questions=[TestQuestion(**dict(r)) for r in rows],
    )


@router.post("/questions", response_model=TestQuestion, status_code=201)
async def add(body: QuestionBody, user: SignedIn, request: Request) -> TestQuestion:
    need_curator(user)
    async with db.transaction() as conn:
        qid = await conn.fetchval(
            """insert into knowledge.test_questions (topic, question, expected_answer, key_terms,
                   record_kind, record_id, drafted_by)
               values ($1, $2, $3, $4, $5, $6, $7) returning id""",
            *await _values(conn, body),
            user.id,
        )
        await write_audit(conn, user.actor(request), "memory_test.drafted", "test_question", qid)
        return await _one(conn, qid)


@router.put("/questions/{qid}", response_model=TestQuestion)
async def edit(qid: UUID, body: QuestionBody, user: SignedIn, request: Request) -> TestQuestion:
    """An edited question is a draft again until Bimad approves it."""
    need_curator(user)
    async with db.transaction() as conn:
        q = await _one(conn, qid)
        if q.status != "draft" and not user.is_founder:
            raise ApiError(409, "approved", "Bimad approved this question; only Bimad can edit it")
        await conn.execute(
            """update knowledge.test_questions set topic = $2, question = $3, expected_answer = $4,
                      key_terms = $5, record_kind = $6, record_id = $7, status = 'draft',
                      approved_by = null, confirmed_at = null
                where id = $1""",
            qid,
            *await _values(conn, body),
        )
        await write_audit(conn, user.actor(request), "memory_test.edited", "test_question", qid)
        return await _one(conn, qid)


@router.post("/questions/{qid}/actions", response_model=TestQuestion)
async def act(qid: UUID, body: ActionBody, user: Founder, request: Request) -> TestQuestion:
    async with db.transaction() as conn:
        await conn.execute("select pg_advisory_xact_lock(hashtext('memory_test.bank'))")
        q = await _one(conn, qid)
        if body.action == "approve":
            others = await conn.fetchval(
                """select count(*) from knowledge.test_questions
                    where status = 'approved' and id <> $1""",
                qid,
            )
            if others >= memory.BANK_SIZE:
                raise ApiError(
                    409, "full", f"{memory.BANK_SIZE} questions are approved. Retire one first"
                )
            if q.record_state == "gone":
                raise ApiError(422, "invalid", "Its record is no longer in force. Choose another")
            if q.record_id and not (q.expected_answer and q.key_terms):
                raise ApiError(422, "invalid", "Add the expected answer and at least one key term")
            await conn.execute(
                """update knowledge.test_questions set status = 'approved', approved_by = $2,
                          confirmed_at = now() where id = $1""",
                qid,
                user.id,
            )
        else:
            await conn.execute(
                """update knowledge.test_questions set status = $2, approved_by = null,
                          confirmed_at = null where id = $1""",
                qid,
                "retired" if body.action == "retire" else "draft",
            )
        await write_audit(
            conn, user.actor(request), f"memory_test.{body.action}", "test_question", qid
        )
        return await _one(conn, qid)


@router.post("/ready", status_code=204)
async def ready(user: SignedIn) -> None:
    """The curator tells Bimad that questions are waiting for approval."""
    need_curator(user)
    async with db.transaction() as conn:
        n = await conn.fetchval(
            "select count(*) from knowledge.test_questions where status = 'draft'"
        )
        first = await conn.fetchval(
            "select id from knowledge.test_questions where status = 'draft' limit 1"
        )
        if n:
            await notify(
                conn,
                await founder_id(conn),
                "memory.test",
                "memory_test",
                first,
                f"{user.full_name}: {n} memory test questions are ready for you to approve",
            )


# Runs ---------------------------------------------------------------------------

_RUNS = """
select r.run_id, min(r.run_label) as label, min(r.run_started_at) as started_at,
       count(*)::int as asked, count(*) filter (where r.status = 'answered')::int as answered,
       count(*) filter (where r.status = 'failed')::int as failed, count(r.mark)::int as marked,
       count(*) >= $1 as full, sum(r.cost_usd_micros) / 1000000.0 as cost_usd,
       exists (select 1 from ops.jobs j where j.kind = 'memory.run'
                 and j.payload ->> 'run_id' = r.run_id::text
                 and j.status in ('queued', 'running')) as running,
       array_agg(r.mark) filter (where r.mark is not null) as marks
  from knowledge.test_results r
"""


def _summary(r: asyncpg.Record) -> dict[str, object]:
    marks = list(r["marks"] or [])
    return dict(r) | {"marks": {m: marks.count(m) for m in marks}, "cost_usd": float(r["cost_usd"])}


async def _run(conn: asyncpg.Connection, run_id: UUID) -> Run:
    s = await conn.fetchrow(
        _RUNS + " where r.run_id = $2 group by r.run_id", memory.BANK_SIZE, run_id
    )
    if s is None:
        raise ApiError(404, "not_found", "No such memory test")
    rows = await conn.fetch(
        """select t.* from knowledge.test_results t
             join knowledge.test_questions q on q.id = t.question_id
            where t.run_id = $1 order by q.number""",
        run_id,
    )
    return Run(**_summary(s), results=[Result(**dict(r)) for r in rows])


@router.get("/runs", response_model=Runs)
async def runs(_: Founder) -> Runs:
    async with db.connection() as conn:
        rows = await conn.fetch(
            _RUNS + " group by r.run_id order by min(r.run_started_at) desc", memory.BANK_SIZE
        )
        planned = memory.next_runs(await memory.day_one(conn))
    return Runs(
        planned=[Planned(label=n, day=d) for n, d in planned],
        runs=[RunSummary(**_summary(r)) for r in rows],
    )


@router.get("/runs/{run_id}", response_model=Run)
async def get_run(run_id: UUID, _: Founder) -> Run:
    async with db.connection() as conn:
        return await _run(conn, run_id)


async def _not_running(conn: asyncpg.Connection) -> None:
    await conn.execute("select pg_advisory_xact_lock(hashtext('memory_test.run'))")
    if await conn.fetchval(
        """select exists (select 1 from ops.jobs where kind = 'memory.run'
                           and status in ('queued', 'running'))"""
    ):
        raise ApiError(409, "running", "A memory test is already running")


@router.post("/runs", response_model=Run, status_code=202)
async def start_run(user: Founder, request: Request, tasks: BackgroundTasks) -> Run:
    """A run now. With fewer than 30 questions it is a trial and never counts."""
    from app.jobs.runner import run_jobs

    async with db.transaction() as conn:
        await _not_running(conn)
        n = len(await memory.bank(conn))
        if not n:
            raise ApiError(409, "empty", "Approve at least one question first")
        run_id = await memory.start(conn, "Extra" if n >= memory.BANK_SIZE else "Trial")
        await write_audit(conn, user.actor(request), "memory_test.started", "memory_test", run_id)
        out = await _run(conn, run_id)
    tasks.add_task(run_jobs, 300)
    return out


@router.post("/runs/{run_id}/continue", response_model=Run, status_code=202)
async def continue_run(run_id: UUID, _: Founder, tasks: BackgroundTasks) -> Run:
    """Ask again only the questions that have no answer yet."""
    from app.jobs.runner import run_jobs

    async with db.transaction() as conn:
        await _not_running(conn)
        await _run(conn, run_id)
        await memory.enqueue(conn, run_id)
        out = await _run(conn, run_id)
    tasks.add_task(run_jobs, 300)
    return out


@router.put("/results/{rid}", response_model=Run)
async def mark(rid: UUID, body: MarkBody, _: Founder) -> Run:
    async with db.transaction() as conn:
        run_id = await conn.fetchval(
            """update knowledge.test_results set mark = $2, note = $3, marked_at = now()
                where id = $1 and status = 'answered' returning run_id""",
            rid,
            body.mark,
            (body.note or "").strip() or None,
        )
        if run_id is None:
            raise ApiError(404, "not_found", "No answer to mark")
        return await _run(conn, run_id)


@router.post("/runs/{run_id}/confirm-correct", response_model=Run)
async def confirm_correct(run_id: UUID, _: Founder) -> Run:
    """Accept every "correct" that the key terms suggested and Bimad has not marked."""
    async with db.transaction() as conn:
        await conn.execute(
            """update knowledge.test_results set mark = 'correct', marked_at = now()
                where run_id = $1 and mark is null and suggested = 'correct'""",
            run_id,
        )
        return await _run(conn, run_id)
