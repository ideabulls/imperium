"""Ask Imperium. A staff question is answered, in this order:
1. from the Approved Answer Library, if Bimad already approved an answer to the same
   question and it is still current (see library.py),
2. by Claude from approved knowledge and, for questions about who does what, the
   Areas screen, as a draft that waits in Bimad's queue,
3. or, when AI is off, by listing the matching approved items.
No match at all opens a Knowledge Gap for the curator."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import asyncpg
import structlog
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import SignedIn
from app.modules.brain.common import curator_ids, notify
from app.modules.brain.knowledge import Hit, search
from app.modules.brain.library import find_reusable

router = APIRouter(prefix="/ask", tags=["brain"])
log = structlog.get_logger()


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class Question(BaseModel):
    id: UUID
    question: str
    status: str
    mode: str | None
    answer: str | None
    sources: list[Hit]
    answered_at: datetime | None
    created_at: datetime


class AIAnswer(BaseModel):
    answered: bool = Field(description="False if the records given do not answer it")
    answer: str = Field(description="Plain answer for a colleague, at most 150 words")
    used_ids: list[str] = Field(description="ids of the records the answer relies on")


SYSTEM = """You are Imperium, the internal assistant of Afroshine, a small company in Lagos.
A staff member asked a question. Answer ONLY from the company records given to you: approved
knowledge, decisions, earlier approved answers and, for questions about who does what, the
responsibility areas with their owner and backup.
Answer the question itself in the first sentence. Do not just repeat a record: combine the
records that bear on it and leave out the rest.
The areas are the current record of who is responsible. If approved knowledge names someone
else, give both and say that they differ. If no area covers the subject, say that no area is
set up for it, and name the closest area and its owner only if it clearly fits. An area with
no owner has nobody assigned: say so.
Never invent facts, names, prices or dates. If the records do not answer the question,
set answered to false and say briefly what is missing. Write plainly, in at most 150 words.
Bimad, the founder, reviews your answer before the staff member sees it."""


# A question about who does what is also answered from the Areas screen.
_RESPONSIBILITY = set(
    """who whom whose responsible responsibility responsibilities role roles duty duties
    owner owns backup handles handling charge""".split()
)

_AREAS = """select h.id, h.name, h.description, o.full_name as owner, b.full_name as backup,
                   to_tsvector('english', h.name || ' ' || coalesce(h.description, ''))
                     @@ to_tsquery('english', $1) as named
              from core.hats h
              left join core.hat_assignments a on a.hat_id = h.id and a.ends_on is null
              left join core.users o on o.id = a.owner_id and o.status <> 'deactivated'
              left join core.users b on b.id = a.backup_id and b.status <> 'deactivated'
             where h.status = 'active' order by h.sort_order"""


async def areas_for(conn: asyncpg.Connection, question: str) -> list[asyncpg.Record]:
    """Every active area if the question asks who does what, otherwise none.
    `named` marks the areas whose own words appear in the question."""
    words = re.findall(r"[^\W_]+", question.lower())
    if not _RESPONSIBILITY & set(words):
        return []
    rows: list[asyncpg.Record] = await conn.fetch(_AREAS, " | ".join(words))
    return rows


def _area_hit(a: asyncpg.Record) -> Hit:
    who = f"Owner: {a['owner'] or 'nobody yet'}"
    if a["backup"]:
        who += f", backup: {a['backup']}"
    return Hit(kind="area", id=a["id"], title=a["name"], snippet=who, rank=1.0)


async def _question(conn: asyncpg.Connection, qid: UUID) -> Question:
    r = await conn.fetchrow("select * from knowledge.questions where id = $1", qid)
    if r is None:
        raise ApiError(404, "not_found", "No such question")
    hits: list[Hit] = []
    if r["unit_ids"]:
        rows = await conn.fetch(
            """select 'knowledge' as kind, id, title, left(body, 240) as snippet, 1.0::real as rank
                 from knowledge.units where id = any($1) and status = 'approved'""",
            r["unit_ids"],
        )
        hits = [Hit(**dict(x)) for x in rows]
    if r["draft_id"]:
        used = await conn.fetchval(
            "select body->'used_ids' from ai.drafts where id = $1", r["draft_id"]
        )
        hits += [_area_hit(a) for a in await conn.fetch(_AREAS, "") if str(a["id"]) in (used or [])]
    return Question(
        id=r["id"],
        question=r["question"],
        status=r["status"],
        mode=r["mode"],
        answer=r["answer"] if r["status"] == "answered" else None,
        sources=hits,
        answered_at=r["answered_at"],
        created_at=r["created_at"],
    )


async def open_gap(conn: asyncpg.Connection, qid: UUID, question: str, by: UUID) -> None:
    gid = await conn.fetchval(
        """insert into knowledge.gaps (question, question_id, raised_by) values ($1, $2, $3)
           returning id""",
        question,
        qid,
        by,
    )
    for c in await curator_ids(conn):
        await notify(
            conn, c, "knowledge.gap", "knowledge_gap", gid, f"Knowledge gap: {question[:120]}"
        )


@router.post("", response_model=Question, status_code=201)
async def ask(body: AskBody, user: SignedIn, request: Request, bg: BackgroundTasks) -> Question:
    q = body.question.strip()
    async with db.transaction() as conn:
        qid = await conn.fetchval(
            "insert into knowledge.questions (asked_by, question) values ($1, $2) returning id",
            user.id,
            q,
        )
        await write_audit(
            conn, user.actor(request), "ask.asked", "question", qid, after={"question": q}
        )
        lib = await find_reusable(conn, q, user.id)
        if lib:
            await conn.execute(
                """update knowledge.questions set status = 'answered', mode = 'library',
                          answer = $2, approved_answer_id = $3, answered_at = now()
                    where id = $1""",
                qid,
                lib["answer"],
                lib["id"],
            )
            return await _question(conn, qid)
        hits = await search(conn, q, limit=8)
        units = [h for h in hits if h.kind == "knowledge"]
        if not hits and not await areas_for(conn, q):
            await conn.execute(
                "update knowledge.questions set status = 'no_answer' where id = $1", qid
            )
            await open_gap(conn, qid, q, user.id)
            return await _question(conn, qid)
        await conn.execute(
            "update knowledge.questions set unit_ids = $2 where id = $1",
            qid,
            [h.id for h in units],
        )
        if not gateway.live():
            await _search_answer(conn, qid, q, user.id, hits)
            return await _question(conn, qid)
    bg.add_task(answer_with_ai, qid)
    async with db.connection() as conn:
        return await _question(conn, qid)


async def _search_answer(
    conn: asyncpg.Connection, qid: UUID, question: str, asker: UUID, hits: list[Hit]
) -> None:
    """Nobody checks this list first, so it leaves out approved answers to other questions."""
    found = [_area_hit(a) for a in await areas_for(conn, question) if a["named"] and a["owner"]]
    found += [h for h in hits if h.kind != "answer"]
    if not found:
        await conn.execute("update knowledge.questions set status = 'no_answer' where id = $1", qid)
        await open_gap(conn, qid, question, asker)
        return
    label = {"knowledge": "Knowledge", "decision": "Decision", "area": "Area"}
    text = "Imperium found these approved items:\n" + "\n".join(
        f"• {label[h.kind]}: {h.title}. {h.snippet}" for h in found[:5]
    )
    await conn.execute(
        """update knowledge.questions set status = 'answered', mode = 'search', answer = $2,
                  answered_at = now() where id = $1""",
        qid,
        text,
    )


@dataclass
class Evidence:
    """Everything Imperium may answer from."""

    hits: list[Hit]
    units: list[asyncpg.Record]
    areas: list[asyncpg.Record]


async def gather(
    conn: asyncpg.Connection, question: str, unit_ids: list[UUID] | None = None
) -> Evidence:
    hits = await search(conn, question, limit=8)
    units = await conn.fetch(
        """select id, kind, title, body, what_happened, do_next_time from knowledge.units
            where id = any($1) and status = 'approved'""",
        [h.id for h in hits if h.kind == "knowledge"] if unit_ids is None else unit_ids,
    )
    return Evidence(hits, units, await areas_for(conn, question))


async def compose(
    question: str, ev: Evidence, capability: str = "ask.answer"
) -> tuple[AIAnswer, gateway.AIResult]:
    material = {
        "knowledge": [
            {k: str(u[k]) if u[k] is not None else None for k in u.keys()} for u in ev.units
        ],
        "other_matches": [h.model_dump(mode="json") for h in ev.hits if h.kind != "knowledge"],
        "areas": [
            {"id": str(a["id"])} | {k: a[k] for k in ("name", "description", "owner", "backup")}
            for a in ev.areas
        ],
    }
    res = await gateway.run(
        capability,
        SYSTEM,
        f"Question: {question}\n\nCompany records as JSON:\n"
        + json.dumps(material, ensure_ascii=False),
        AIAnswer,
        max_tokens=4000,
    )
    return res.parsed, res


async def answer_with_ai(qid: UUID) -> str:
    async with db.connection() as conn:
        r = await conn.fetchrow("select * from knowledge.questions where id = $1", qid)
        ev = await gather(conn, r["question"], r["unit_ids"])
    hits, units, areas = ev.hits, ev.units, ev.areas
    try:
        a, _ = await compose(r["question"], ev)
    except gateway.AIRefused as e:
        log.info("ask.search_only", reason=str(e))
        async with db.transaction() as conn:
            await _search_answer(conn, qid, r["question"], r["asked_by"], hits)
        return "search"
    used = set(a.used_ids)
    basis = [str(u["title"]) for u in units if str(u["id"]) in used]
    basis += [h.title for h in hits if h.kind != "knowledge" and str(h.id) in used]
    basis += [f"{x['name']} (Areas)" for x in areas if str(x["id"]) in used]
    async with db.transaction() as conn:
        if not a.answered:
            await conn.execute(
                "update knowledge.questions set status = 'no_answer', mode = 'ai' where id = $1",
                qid,
            )
            await open_gap(conn, qid, r["question"], r["asked_by"])
            return "gap"
        did = await conn.fetchval(
            """insert into ai.drafts (capability_key, subject_user_id, record_type, record_id,
                   risk, review_window, title, body, rationale)
               values ('ask.answer', $1, 'question', $2, 'medium', 1, 'Answer to a question',
                       $3, $4) returning id""",
            r["asked_by"],
            qid,
            {
                "question_id": str(qid),
                "question": r["question"],
                "answer": a.answer,
                "used_ids": a.used_ids,
            },
            ("Based on: " + ", ".join(basis))[:500] if basis else "Imperium named no source",
        )
        await conn.execute(
            "update knowledge.questions set mode = 'ai', draft_id = $2 where id = $1", qid, did
        )
    return "draft"


async def apply_answer(
    conn: asyncpg.Connection, draft_id: UUID, body: dict[str, object], by: UUID
) -> None:
    """Called by the queue when Bimad approves an answer."""
    qid = UUID(str(body["question_id"]))
    aid = await conn.fetchval(
        """insert into ai.approved_answers (question, answer, source_draft_id, created_by)
           values ($1, $2, $3, $4) returning id""",
        str(body["question"]),
        str(body["answer"]),
        draft_id,
        by,
    )
    asker = await conn.fetchval(
        """update knowledge.questions set status = 'answered', answer = $2,
                  approved_answer_id = $3, answered_at = now()
            where id = $1 returning asked_by""",
        qid,
        str(body["answer"]),
        aid,
    )
    await notify(conn, asker, "ask.answered", "question", qid, "Imperium answered your question")


async def reject_answer(conn: asyncpg.Connection, body: dict[str, object]) -> None:
    qid = UUID(str(body["question_id"]))
    r = await conn.fetchrow(
        """update knowledge.questions set status = 'no_answer' where id = $1
           returning asked_by, question""",
        qid,
    )
    if r:
        await open_gap(conn, qid, r["question"], r["asked_by"])


@router.get("/mine", response_model=list[Question])
async def mine(user: SignedIn) -> list[Question]:
    async with db.connection() as conn:
        ids = await conn.fetch(
            """select id from knowledge.questions where asked_by = $1
                order by created_at desc limit 50""",
            user.id,
        )
        return [await _question(conn, r["id"]) for r in ids]
