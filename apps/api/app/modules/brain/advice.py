"""Advice: Imperium thinks about a question with the whole picture of the company,
the same evidence as a strategy review, and takes a position. Bimad checks it first.

Bimad's own questions use everything. A staff question uses only what that person
may see, so nothing private can end up in the answer."""

import json
import re
from typing import Any

import asyncpg
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import clock
from app.modules.brain.knowledge import Hit
from app.modules.strategy import history
from app.modules.strategy.engine import evidence_pack
from app.modules.strategy.note import hypotheses

_ADVICE = set(
    """should shall recommend recommendation advise advice suggest suggestion suggestions strategy
    strategies strategic improve increase grow growth reduce better best worth plan prioritise
    prioritize priority priorities risk risks opportunity opportunities why idea ideas think
    opinion compare boost win expand scale hire focus weakness weaknesses strength strengths
    problem problems blocking threat threats more""".split()
)
_FACT = re.compile(
    r"^(?:who|whom|whose|where|when|which|what|do|does|did|is|are|was|were|has|have|can i|may i"
    r"|how (?:many|much|long|often|do i|does|is|are|to)|list|show|tell me|please)\b"
)


def wants_advice(question: str) -> bool:
    """Judged from the wording, without AI. A question that only looks something up
    starts like one and has no word that asks for judgement."""
    q = question.lower().strip()
    return bool(_ADVICE & set(re.findall(r"[a-z]+", q))) or not _FACT.match(q)


class AIAdvice(BaseModel):
    recommendation: str = Field(description="Your position, 1 to 3 sentences. Answers the question")
    reasons: list[str] = Field(description="Up to 5, each tied to what is happening in the company")
    alternatives: list[str] = Field(
        description="Up to 3 other explanations of the same records, and what would tell them apart"
    )
    risks: list[str] = Field(description="Up to 3, each with how to limit it")
    next_steps: list[str] = Field(description="Up to 5: who does what, by when")
    unknown: list[str] = Field(description="Up to 3 missing facts that could change the advice")
    conflicts: list[str] = Field(
        description="Records that contradict each other, for Bimad: who said what, which you used"
    )
    used: list[str] = Field(description="Refs of the records the advice rests on, e.g. C12")


SYSTEM = """You are Imperium, the strategic adviser of Afroshine, a Nigerian company of under 10
staff led by its founder Bimad. Someone in the company asks for your view. Think like an
experienced partner in the business, not like a search engine.

- Take a clear position in the recommendation. Weigh the alternatives before you choose, and say
  in the reasons why the main alternative is weaker.
- Connect the records: what objectives, tasks, sales, meetings, decisions and shared posts mean
  together. Never just list or repeat them.
- Facts about the company come only from the records. You may add general business judgement, but
  say that it is general. Never invent names, figures, clients or dates.
- A connection between records is a hypothesis, not a fact. Say may or possible, and give the other
  explanations in alternatives. Never call demand, a cause or a benefit proven.
- open_hypotheses, when given, are what Imperium already watches: say when the question touches one.
- Little evidence is no reason to refuse. Give the best view it allows, say how sure you are, and
  name what is missing.
- Shared posts are what one person said on one day, not checked. Approved knowledge, decisions and
  areas are confirmed: where a post contradicts them, use those. Between two posts the newer one
  usually counts. Report every contradiction that matters in conflicts.
- Challenge the question itself, also when Bimad asks, if the evidence points elsewhere.
- Next steps name a person from the list, chosen by area, and a date.
- Money stays in its own currency. No judgement of anyone's character.
- Write plainly, at most 350 words in all. Do not write refs in the text; list them in used."""

_FOR_BIMAD = """
Bimad asks, and only Bimad reads the answer. You may use Daily Logs and private posts."""
_FOR_STAFF = """
{name}, a staff member, asks. The records are only those {name} may see. Advise {name} on their
own work and what to raise with Bimad; do not guess about colleagues or private matters."""


def _staff_view(facts: dict[str, Any], name: str) -> dict[str, Any]:
    """Only what every staff member can open in Imperium, plus this person's own tasks."""
    return {
        "today": facts["today"],
        "objectives": facts["objectives"],
        "people": [
            {k: p[k] for k in ("name", "primary_areas", "secondary_areas")} for p in facts["people"]
        ],
        "company_context": [
            c for c in facts["company_context_and_bimad_inputs"] if not c["only_bimad"]
        ],
        "own_open_tasks": [t for t in facts["open_tasks"] if t["owner"] == name],
        "sales_companies": facts["sales_companies"],
        "decisions": [
            {k: d[k] for k in ("ref", "day", "title", "decision")} for d in facts["decisions"]
        ],
        "approved_knowledge": facts["approved_knowledge"],
    }


_HIT = {
    "knowledge_unit": "knowledge",
    "decision": "decision",
    "hub_post": "post",
    "founder_fact": "record",
    "founder_note": "record",
}


def _titles(facts: Any) -> dict[str, str]:
    """ref -> what to call the record, for everything the answer may cite."""
    out: dict[str, str] = {}
    if isinstance(facts, list):
        for x in facts:
            out |= _titles(x)
    elif isinstance(facts, dict):
        if "ref" in facts:
            name = facts.get("title") or facts.get("name")
            if not name:
                kind = "Check-in" if "question" in facts else "Daily Log"
                name = f"{kind}: {facts.get('person')}, {facts.get('day')}"
            out[str(facts["ref"])] = str(name)
        for v in facts.values():
            if isinstance(v, list):
                out |= _titles(v)
    return out


async def picture(
    conn: asyncpg.Connection,
    matching: list[tuple[str, Any, dict[str, Any]]],
    areas: list[dict[str, Any]],
    founder: bool,
    name: str,
) -> tuple[dict[str, Any], dict[str, Hit]]:
    """What Claude reads, and the record behind each ref. `matching` is what search found
    for the question, however old: (record type, id, fact)."""
    facts, refs = await evidence_pack(conn, clock.now_wat().date())
    records = dict(refs["records"])
    if founder:
        facts["open_hypotheses"] = (await hypotheses(conn, records))[0]["open_hypotheses"]
    else:
        facts = _staff_view(facts, name)
    shown = {records[r][1] for r in _titles(facts) if r in records}
    extra: list[dict[str, Any]] = []
    for record, rid, fact in matching:
        if rid not in shown:
            ref = f"X{len(extra) + 1}"
            records[ref] = (record, rid)
            extra.append({"ref": ref} | fact)
    facts["records_matching_the_question"] = extra
    facts["areas"] = areas
    sources = {
        ref: Hit(
            kind=_HIT.get(records[ref][0], "other"),
            id=records[ref][1],
            title=title,
            snippet="",
            rank=1.0,
            verified=records[ref][0] in history.VERIFIED,
        )
        for ref, title in _titles(facts).items()
        if ref in records
    }
    return facts, sources


def as_text(a: AIAdvice) -> str:
    """One plain text, so Bimad can edit it in the queue like any other answer."""
    out = [a.recommendation.strip()]
    for title, lines, n in (
        ("Why", a.reasons, 5),
        ("What else could explain it", a.alternatives, 3),
        ("Risks", a.risks, 3),
        ("Next steps", a.next_steps, 5),
        ("What I don't know yet", a.unknown, 3),
    ):
        if lines:
            out.append(f"{title}:\n" + "\n".join(f"• {x.strip()}" for x in lines[:n]))
    return "\n\n".join(out)


async def advise(
    question: str, facts: dict[str, Any], founder: bool, name: str, capability: str = "ask.advice"
) -> tuple[AIAdvice, gateway.AIResult]:
    res = await gateway.run(
        capability,
        SYSTEM + (history.RULES + _FOR_BIMAD if founder else _FOR_STAFF.format(name=name)),
        f"Question: {question}\n\nThe company as JSON:\n"
        + json.dumps(facts, ensure_ascii=False, default=str),
        AIAdvice,
        max_tokens=16000,
    )
    return res.parsed, res
