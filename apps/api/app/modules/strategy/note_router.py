"""The Strategic Intelligence Note and its hypotheses. Bimad only."""

from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.strategy import cases, questions
from app.modules.strategy.router import Requested, enqueue

router = APIRouter(prefix="/strategy", tags=["strategy"])

Mark = Literal["useful", "partly_useful", "not_useful"]


class Source(BaseModel):
    record: str
    id: UUID
    label: Literal["raw", "verified"]
    who: str | None
    day: str | None
    title: str
    text: str
    shows: str | None = None


class Item(BaseModel):
    kind: str
    text: str
    why: str
    sources: list[Source]
    hypothesis_id: UUID | None
    mark: Mark | None


class Missing(BaseModel):
    what: str
    person: str | None
    question: str


class Question(BaseModel):
    person: str
    question: str
    state: Literal["waiting_for_bimad", "asked", "answered", "refused", "cancelled"]
    answer: str | None


class Hypothesis(BaseModel):
    id: UUID
    number: int
    kind: str
    statement: str
    status: str
    rivals: list[str]
    evidence_for: list[Source]
    evidence_against: list[Source]
    missing: list[Missing]
    first_seen: date
    last_seen: date
    verdict_note: str | None
    decided_at: datetime | None
    questions: list[Question]
    # The strategy proposal made from it: draft (in the queue), approved or rejected.
    proposal: str | None


class Note(BaseModel):
    day: date
    # none: not written for this day; off: it could not be written, see reason
    status: Literal["none", "running", "ready", "off"]
    headline: str | None = None
    reason: str | None = None
    items: list[Item] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    generated_at: datetime | None = None
    cost_usd: float = 0
    read: int = 0
    new: int = 0


class MarkBody(BaseModel):
    day: date
    mark: Mark | None


class VerdictBody(BaseModel):
    verdict: Literal["confirmed", "rejected", "reopen"]
    note: str | None = Field(default=None, max_length=1000)


def _writing(note: dict[str, Any]) -> bool:
    """False again after 10 minutes, so a server restart cannot block the note."""
    return note.get("status") == "running" and datetime.fromisoformat(
        note["started_at"]
    ) > clock.now_wat() - timedelta(minutes=10)


async def _hypotheses(conn: asyncpg.Connection, where: str, *args: Any) -> list[Hypothesis]:
    rows = await conn.fetch(
        f"""select h.*, case when d.status = 'edited_approved' then 'approved'
                             else d.status::text end as proposal
              from work.hypotheses h left join ai.drafts d on d.id = h.draft_id
             where {where}""",
        *args,
    )
    asked = await questions.of(conn, [r["id"] for r in rows])
    return [Hypothesis(**dict(r), questions=asked.get(str(r["id"]), [])) for r in rows]


async def _note(conn: asyncpg.Connection, day: date) -> Note:
    n: dict[str, Any] | None = await conn.fetchval(
        "select note from work.briefs where day = $1", day
    )
    if not n:
        return Note(day=day, status="none")
    if n["status"] == "running" and not _writing(n):
        n |= {"status": "off", "reason": "It was interrupted"}
    ids = [i["hypothesis_id"] for i in n["items"] if i["hypothesis_id"]]
    return Note(day=day, hypotheses=await _hypotheses(conn, "h.id = any($1::uuid[])", ids), **n)


@router.get("/note", response_model=Note)
async def get_note(_: Founder, day: date | None = None) -> Note:
    async with db.connection() as conn:
        return await _note(conn, day or clock.now_wat().date())


@router.post("/note/run", response_model=Note, status_code=202)
async def run(user: Founder, request: Request, tasks: BackgroundTasks) -> Note:
    """Write today's note again, for example after late check-ins."""
    from app.jobs.runner import run_jobs

    now = clock.now_wat()
    day = now.date()
    async with db.transaction() as conn:
        b = await conn.fetchrow(
            "select status, note from work.briefs where day = $1 for update", day
        )
        if b is None or b["status"] == "running":
            raise ApiError(409, "not_ready", "The note follows today's brief. Prepare that first")
        n = b["note"] or {}
        if _writing(n):
            raise ApiError(409, "running", "The note is already being written")
        limit = await conn.fetchval(
            "select (value #>> '{}')::int from core.settings where key = 'brief_reruns_per_day'"
        )
        if n.get("runs", 0) >= 1 + (limit or 3):
            raise ApiError(429, "limit", "Daily re-run limit reached")
        await conn.execute(
            "update work.briefs set note = $2 where day = $1",
            day,
            {
                "status": "running",
                "started_at": now.isoformat(),
                "runs": n.get("runs", 0),
                "items": [],
            },
        )
        jid = await conn.fetchval(
            """insert into ops.jobs (kind, payload, max_attempts)
               values ('strategy.note', $1, 1) returning id""",
            {"day": day.isoformat()},
        )
        await write_audit(conn, user.actor(request), "strategy.note_requested", "job", jid)
    tasks.add_task(run_jobs, 300)
    async with db.connection() as conn:
        return await _note(conn, day)


@router.post("/note/items/{n}/mark", response_model=Note)
async def mark(n: int, body: MarkBody, _: Founder) -> Note:
    """How useful an item was. The next notes read it."""
    async with db.transaction() as conn:
        note = await conn.fetchval(
            "select note from work.briefs where day = $1 for update", body.day
        )
        if not note or not 0 <= n < len(note["items"]):
            raise ApiError(404, "not_found", "No such item")
        note["items"][n]["mark"] = body.mark
        await conn.execute("update work.briefs set note = $2 where day = $1", body.day, note)
        return await _note(conn, body.day)


@router.get("/hypotheses", response_model=list[Hypothesis])
async def hypotheses(_: Founder, status: Literal["open", "decided"] = "open") -> list[Hypothesis]:
    where = (
        "h.status not in ('confirmed', 'rejected') order by h.last_seen desc, h.number desc"
        if status == "open"
        else "h.status in ('confirmed', 'rejected') order by h.decided_at desc"
    )
    async with db.connection() as conn:
        return await _hypotheses(conn, f"{where} limit 100")


@router.post("/hypotheses/{hid}/verdict", response_model=Hypothesis)
async def verdict(hid: UUID, body: VerdictBody, user: Founder, request: Request) -> Hypothesis:
    why = (body.note or "").strip() or None
    if body.verdict == "rejected" and not why:
        raise ApiError(422, "missing", "Say why, so Imperium does not suggest it again")
    reopen = body.verdict == "reopen"
    async with db.transaction() as conn:
        old = await conn.fetchrow("select * from work.hypotheses where id = $1 for update", hid)
        if old is None:
            raise ApiError(404, "not_found", "No such hypothesis")
        r = await conn.fetchrow(
            """update work.hypotheses set status = $2, verdict_note = $3, decided_by = $4,
                      decided_at = case when $4::uuid is null then null else now() end
                where id = $1 returning *""",
            hid,
            "unproven" if reopen else body.verdict,
            None if reopen else why,
            None if reopen else user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            f"hypothesis.{body.verdict}",
            "hypothesis",
            hid,
            before={"status": old["status"]},
            after={"status": r["status"], "note": why},
        )
        if not reopen:
            await questions.withdraw(conn, hid)
        return (await _hypotheses(conn, "h.id = $1", hid))[0]


@router.post("/hypotheses/{hid}/propose", response_model=Requested, status_code=202)
async def propose(hid: UUID, user: Founder, request: Request, tasks: BackgroundTasks) -> Requested:
    """Turn a hypothesis Bimad likes into a strategy proposal for the queue."""
    async with db.connection() as conn:
        found = await _hypotheses(conn, "h.id = $1", hid)
    if not found:
        raise ApiError(404, "not_found", "No such hypothesis")
    h = found[0]
    if h.status == "rejected":
        raise ApiError(409, "rejected", "You rejected this one. Open it again first")
    if h.proposal in ("draft", "approved"):
        raise ApiError(409, "exists", "It already has a proposal")

    def lines(rows: list[Source]) -> str:
        return "; ".join(f"{s.shows} ({s.who or s.title}, {s.day})" for s in rows) or "none"

    idea = (
        f"{h.statement}\nIt is {h.status}, not a fact.\nFor: {lines(h.evidence_for)}\n"
        f"Against: {lines(h.evidence_against)}\nOther explanations: {'; '.join(h.rivals)}\n"
        f"Still missing: {'; '.join(m.what for m in h.missing)}\n"
        "While facts are missing, prefer a small, cheap test with a clear measure."
    )
    return await enqueue({"idea": idea, "hypothesis_id": str(hid)}, user, request, tasks)


# The reasoning test ---------------------------------------------------------------


class CaseResult(BaseModel):
    key: str
    title: str
    expect: str
    passed: bool
    said: list[str]
    records: list[str]


class ReasoningTest(BaseModel):
    status: Literal["none", "running", "ready", "stopped"]
    reason: str | None = None
    finished_at: datetime | None = None
    cost_usd: float = 0
    total: int = len(cases.CASES)
    cases: list[CaseResult] = Field(default_factory=list)


async def _test() -> ReasoningTest:
    r = await cases.last()
    if not r:
        return ReasoningTest(status="none")
    if r["status"] == "running" and not _writing(r):
        r |= {"status": "stopped", "reason": "It was interrupted"}
    return ReasoningTest(**r)


@router.get("/test", response_model=ReasoningTest)
async def reasoning_test(_: Founder) -> ReasoningTest:
    return await _test()


@router.post("/test/run", response_model=ReasoningTest, status_code=202)
async def run_reasoning_test(
    user: Founder, request: Request, tasks: BackgroundTasks
) -> ReasoningTest:
    from app.jobs.runner import run_jobs

    if (await _test()).status == "running":
        raise ApiError(409, "running", "The test is already running")
    async with db.transaction() as conn:
        jid = await conn.fetchval(
            """insert into ops.jobs (kind, payload, max_attempts)
               values ('strategy.test', '{}'::jsonb, 1) returning id"""
        )
        await write_audit(conn, user.actor(request), "strategy.test_requested", "job", jid)
    await cases.start()
    tasks.add_task(run_jobs, 300)
    return await _test()
