"""Ask Imperium. A staff question is answered, in this order:
1. from the Approved Answer Library, if Bimad already approved an answer to the same
   question and it is still current (see library.py),
2. by Claude, as a draft that waits in Bimad's queue: a fact from approved knowledge,
   everything shared in Company Context and the Areas screen; or, when the question
   needs judgement, advice from the whole picture of the company (see advice.py),
3. or, when AI is off, by listing the matching items.
A fact that nothing covers opens a Knowledge Gap for the curator."""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

import asyncpg
import structlog
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import SignedIn
from app.modules.brain.advice import advise, as_text, picture, wants_advice
from app.modules.brain.common import curator_ids, notify
from app.modules.brain.hub import find_posts
from app.modules.brain.knowledge import Hit, search
from app.modules.brain.library import find_reusable
from app.modules.brain.records import RULES as RECORD_RULES
from app.modules.brain.records import fact as record_fact
from app.modules.brain.records import find_records as find_founder_records
from app.modules.brain.records import record_type
from app.modules.strategy.history import find_records

router = APIRouter(prefix="/ask", tags=["brain"])
log = structlog.get_logger()


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    # knowledge: facts from the records; chairman: advice from the whole picture;
    # auto: Imperium chooses from the wording.
    mode: Literal["auto", "knowledge", "chairman"] = "auto"
    advice: bool = False  # the same as mode chairman, from pages opened before the update


class Question(BaseModel):
    id: UUID
    question: str
    status: str
    mode: str | None
    advice: bool
    answer: str | None
    # What waits in the queue. Only Bimad gets it, on Bimad's own questions.
    draft: str | None
    sources: list[Hit]
    answered_at: datetime | None
    created_at: datetime


class AIAnswer(BaseModel):
    answered: bool = Field(description="False if the records given do not answer it")
    answer: str = Field(description="Plain answer for a colleague, at most 150 words")
    used_ids: list[str] = Field(description="ids of the records the answer relies on")
    conflicts: list[str] = Field(
        default_factory=list,
        description="Records that contradict each other, for Bimad: who said what, which you used",
    )


SYSTEM = """You are Imperium, the internal assistant of Afroshine, a small company in Lagos.
Someone in the company asked a question. Answer ONLY from the company records given to you:
approved knowledge, decisions, earlier approved answers, posts that people shared and, for
questions about who does what, the responsibility areas with their owner and backup.
Answer the question itself in the first sentence. Do not just repeat a record: combine the
records that bear on it and leave out the rest.
Posts are knowledge too, but they are what one person said on one day, not checked. When an
answer rests on a post, say who shared it and when. Approved knowledge, decisions and areas are
confirmed: where a post contradicts them, answer from those. Between two posts the newer one
usually counts. Report every contradiction that matters in conflicts.
The areas are the current record of who is responsible. If approved knowledge names someone
else, give both and say that they differ. If no area covers the subject, say that no area is
set up for it, and name the closest area and its owner only if it clearly fits. An area with
no owner has nobody assigned: say so.
Never invent facts, names, prices or dates. If the records do not answer the question,
set answered to false and say briefly what is missing. Write plainly, in at most 150 words.
Bimad, the founder, reviews your answer before anyone else sees it."""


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


def _post_hit(p: asyncpg.Record) -> Hit:
    said = f"{p['person']} shared on {p['created_at'].astimezone(clock.WAT):%d %b %Y}: "
    return Hit(kind="post", id=p["id"], title=p["title"], snippet=said + p["body"][:240], rank=1.0)


def _record_hit(r: asyncpg.Record) -> Hit:
    return Hit(
        kind="record",
        id=r["id"],
        title=r["title"],
        snippet=(r["answer"] or r["body"])[:240],
        rank=1.0,
        verified=record_type(r) == "founder_fact",
    )


async def _question(conn: asyncpg.Connection, qid: UUID) -> Question:
    r = await conn.fetchrow(
        """select q.*, u.role = 'founder' as by_founder, d.body as draft_body
             from knowledge.questions q join core.users u on u.id = q.asked_by
             left join ai.drafts d on d.id = q.draft_id
            where q.id = $1""",
        qid,
    )
    if r is None:
        raise ApiError(404, "not_found", "No such question")
    hits: list[Hit] = []
    body = r["draft_body"] or {}
    if "sources" in body:
        hits = [Hit(**s) for s in body["sources"]]
    elif r["unit_ids"]:
        rows = await conn.fetch(
            """select 'knowledge' as kind, id, title, left(body, 240) as snippet, 1.0::real as rank
                 from knowledge.units where id = any($1) and status = 'approved'""",
            r["unit_ids"],
        )
        hits = [Hit(**dict(x)) for x in rows]
    if body.get("used_ids") and "sources" not in body:
        used = body["used_ids"]
        hits += [_area_hit(a) for a in await conn.fetch(_AREAS, "") if str(a["id"]) in used]
    return Question(
        id=r["id"],
        question=r["question"],
        status=r["status"],
        mode=r["mode"],
        advice=r["advice"],
        answer=r["answer"] if r["status"] == "answered" else None,
        draft=body.get("answer") if r["by_founder"] and r["status"] == "pending" else None,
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
    chairman = body.advice or body.mode == "chairman"
    advice = chairman or (body.mode == "auto" and wants_advice(q))
    async with db.transaction() as conn:
        qid = await conn.fetchval(
            """insert into knowledge.questions (asked_by, question, advice) values ($1, $2, $3)
               returning id""",
            user.id,
            q,
            advice,
        )
        await write_audit(
            conn, user.actor(request), "ask.asked", "question", qid, after={"question": q}
        )
        lib = None if chairman else await find_reusable(conn, q, user.id)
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
        hits = await search(conn, q, limit=8, private=user.is_founder)
        units = [h for h in hits if h.kind == "knowledge"]
        found: list[Any] = (
            hits or await find_posts(conn, q, user.is_founder) or await areas_for(conn, q)
        )
        if not found and user.is_founder:
            found = await find_founder_records(conn, q)
        if not found and not (advice and gateway.live()):
            await conn.execute(
                "update knowledge.questions set status = 'no_answer' where id = $1", qid
            )
            if not advice:
                await open_gap(conn, qid, q, user.id)
            return await _question(conn, qid)
        await conn.execute(
            "update knowledge.questions set unit_ids = $2 where id = $1",
            qid,
            [h.id for h in units],
        )
        if not gateway.live():
            await _search_answer(conn, qid, hits)
            return await _question(conn, qid)
    bg.add_task(answer_with_ai, qid)
    async with db.connection() as conn:
        return await _question(conn, qid)


async def _asked(conn: asyncpg.Connection, qid: UUID) -> asyncpg.Record:
    r: asyncpg.Record = await conn.fetchrow(
        """select q.*, u.full_name, u.role = 'founder' as by_founder
             from knowledge.questions q join core.users u on u.id = q.asked_by where q.id = $1""",
        qid,
    )
    return r


async def _search_answer(conn: asyncpg.Connection, qid: UUID, hits: list[Hit]) -> None:
    """Nobody checks this list first, so it leaves out approved answers to other questions."""
    r = await _asked(conn, qid)
    question = r["question"]
    found = [_area_hit(a) for a in await areas_for(conn, question) if a["named"] and a["owner"]]
    found += [h for h in hits if h.kind != "answer"]
    found += [_post_hit(p) for p in await find_posts(conn, question, r["by_founder"], limit=3)]
    if r["by_founder"]:
        found += [_record_hit(x) for x in await find_founder_records(conn, question, limit=5)]
    if not found:
        await conn.execute("update knowledge.questions set status = 'no_answer' where id = $1", qid)
        if not r["advice"]:
            await open_gap(conn, qid, question, r["asked_by"])
        return
    label = {"knowledge": "Knowledge", "decision": "Decision", "area": "Area", "post": "Shared"}
    label["record"] = "Your record"
    text = "Imperium found these items:\n" + "\n".join(
        f"• {label[h.kind]}: {h.title}. {h.snippet}" for h in found[:8]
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
    posts: list[asyncpg.Record] = field(default_factory=list)
    records: list[asyncpg.Record] = field(default_factory=list)  # only for Bimad

    @property
    def empty(self) -> bool:
        return not (self.hits or self.areas or self.posts or self.records)


async def gather(
    conn: asyncpg.Connection,
    question: str,
    unit_ids: list[UUID] | None = None,
    private: bool = False,
) -> Evidence:
    """`private` adds what only Bimad may see, for Bimad's own questions."""
    hits = await search(conn, question, limit=8, private=private)
    units = await conn.fetch(
        """select id, kind, title, body, what_happened, do_next_time from knowledge.units
            where id = any($1) and status = 'approved'""",
        [h.id for h in hits if h.kind == "knowledge"] if unit_ids is None else unit_ids,
    )
    return Evidence(
        hits,
        units,
        await areas_for(conn, question),
        await find_posts(conn, question, private),
        await find_founder_records(conn, question) if private else [],
    )


def _post_fact(p: asyncpg.Record) -> dict[str, object]:
    return {
        "shared_by": p["person"],
        "shared_on": str(p["created_at"].astimezone(clock.WAT).date()),
        "title": p["title"],
        "text": p["body"],
        "replies": p["replies"],
        "files": p["files"],
        "only_bimad": p["only_bimad"],
    }


def _area_fact(a: asyncpg.Record) -> dict[str, object]:
    return {k: a[k] for k in ("name", "description", "owner", "backup")}


async def compose(
    question: str, ev: Evidence, capability: str = "ask.answer"
) -> tuple[AIAnswer, gateway.AIResult]:
    material = {
        "knowledge": [
            {k: str(u[k]) if u[k] is not None else None for k in u.keys()} for u in ev.units
        ],
        "other_matches": [h.model_dump(mode="json") for h in ev.hits if h.kind != "knowledge"],
        "shared_posts": [{"id": str(p["id"])} | _post_fact(p) for p in ev.posts],
        "areas": [{"id": str(a["id"])} | _area_fact(a) for a in ev.areas],
    }
    if ev.records:
        material["founder_records"] = [
            {"id": str(r["id"])} | record_fact(r, 4000) for r in ev.records
        ]
    res = await gateway.run(
        capability,
        SYSTEM + (RECORD_RULES if ev.records else ""),
        f"Question: {question}\n\nCompany records as JSON:\n"
        + json.dumps(material, ensure_ascii=False),
        AIAnswer,
        max_tokens=4000,
    )
    return res.parsed, res


@dataclass
class Written:
    """An answer ready for the queue."""

    answered: bool
    text: str
    used_ids: list[str]  # as Claude named them; an unknown one stops any reuse
    sources: list[Hit]
    conflicts: list[str]
    cost_usd_micros: int = 0


async def _write_fact(r: asyncpg.Record) -> Written:
    async with db.connection() as conn:
        ev = await gather(conn, r["question"], r["unit_ids"], r["by_founder"])
    a, _ = await compose(r["question"], ev)
    given = [
        Hit(kind="knowledge", id=u["id"], title=u["title"], snippet=u["body"][:240], rank=1.0)
        for u in ev.units
    ]
    given += [h for h in ev.hits if h.kind != "knowledge"]
    given += [_post_hit(p) for p in ev.posts] + [_area_hit(x) for x in ev.areas]
    given += [_record_hit(x) for x in ev.records]
    used = set(a.used_ids)
    return Written(
        a.answered, a.answer, a.used_ids, [h for h in given if str(h.id) in used], a.conflicts
    )


async def write_advice(
    question: str, founder: bool, name: str, capability: str = "ask.advice"
) -> Written:
    async with db.connection() as conn:
        ev = await gather(conn, question, None, founder)
        matching = [
            ("knowledge_unit", u["id"], {"title": u["title"], "text": u["body"][:1500]})
            for u in ev.units
        ]
        matching += [
            (
                "decision" if h.kind == "decision" else "answer",
                h.id,
                {"title": h.title, "text": h.snippet},
            )
            for h in ev.hits
            if h.kind != "knowledge"
        ]
        matching += [("hub_post", p["id"], _post_fact(p)) for p in ev.posts]
        if founder:
            matching += await find_records(conn, question)
            matching += [(record_type(x), x["id"], record_fact(x, 1500)) for x in ev.records]
        areas = [_area_fact(x) for x in await conn.fetch(_AREAS, "")]
        facts, known = await picture(conn, matching, areas, founder, name)
    a, res = await advise(question, facts, founder, name, capability)
    refs = dict.fromkeys(x.strip().strip("[]#") for x in a.used)
    sources = [known[x] for x in refs if x in known]
    ids = [str(s.id) for s in sources]
    return Written(True, as_text(a), ids, sources, a.conflicts, res.cost_usd_micros)


async def answer_with_ai(qid: UUID) -> str:
    async with db.connection() as conn:
        r = await _asked(conn, qid)
    try:
        if r["advice"]:
            a = await write_advice(r["question"], r["by_founder"], r["full_name"])
        else:
            a = await _write_fact(r)
    except gateway.AIRefused as e:
        log.info("ask.search_only", reason=str(e))
        async with db.transaction() as conn:
            hits = await search(conn, r["question"], limit=8, private=r["by_founder"])
            await _search_answer(conn, qid, hits)
        return "search"
    async with db.transaction() as conn:
        if not a.answered:
            await conn.execute(
                "update knowledge.questions set status = 'no_answer', mode = 'ai' where id = $1",
                qid,
            )
            await open_gap(conn, qid, r["question"], r["asked_by"])
            return "gap"
        basis = [f"{s.title} (Areas)" if s.kind == "area" else s.title for s in a.sources]
        why = ("Based on: " + ", ".join(basis))[:1000] if basis else "Imperium named no source"
        if a.conflicts:
            why += "\nConflicting records: " + " ".join(a.conflicts)[:1500]
        did = await conn.fetchval(
            """insert into ai.drafts (capability_key, subject_user_id, record_type, record_id,
                   risk, review_window, title, body, rationale)
               values ('ask.answer', $1, 'question', $2, 'medium', 1, $3, $4, $5) returning id""",
            r["asked_by"],
            qid,
            "Advice on a question" if r["advice"] else "Answer to a question",
            {
                "question_id": str(qid),
                "question": r["question"],
                "answer": a.text,
                "advice": r["advice"],
                "used_ids": a.used_ids,
                "sources": [s.model_dump(mode="json") for s in a.sources],
            },
            why,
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
        """insert into ai.approved_answers (question, answer, source_draft_id, created_by,
                   founder_only)
           values ($1, $2, $3, $4,
                   exists (select 1 from knowledge.questions q
                             join core.users u on u.id = q.asked_by
                            where q.id = $5 and u.role = 'founder')) returning id""",
        str(body["question"]),
        str(body["answer"]),
        draft_id,
        by,
        qid,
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
           returning asked_by, question, advice""",
        qid,
    )
    if r and not r["advice"]:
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
