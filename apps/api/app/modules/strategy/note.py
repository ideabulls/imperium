"""The Strategic Intelligence Note (capability strategy.note), written after the brief.

The brief reports the day; the note thinks about it. Claude reads what is new next to
four weeks of evidence, past outcomes and the hypotheses that are still open, and says
what may be connected, what else could explain it, what is missing and what to do.

Hypotheses are kept in work.hypotheses, so weak signals add up over weeks. The code, not
Claude, decides what counts: a claim without a real record is dropped, the label of a
source follows from the kind of record, and only Bimad confirms or rejects a hypothesis.
Only Bimad reads the note; nothing in it reaches staff."""

import json
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg
import structlog
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import clock, db
from app.modules.learning import recall
from app.modules.strategy import history, questions
from app.modules.strategy.engine import _same_subject, _setting, _staff, evidence_pack
from app.modules.strategy.history import VERIFIED, cut

log = structlog.get_logger()

CAPABILITY = "strategy.note"
MAX_ITEMS = 7
OPEN_HYPOTHESES = 30
EVIDENCE_KEPT = 30
FIRST_DAYS = 7  # what counts as new the very first time

Kind = Literal[
    "signal",
    "pattern",
    "opportunity",
    "contradiction",
    "missing_evidence",
    "investigation",
    "action",
]


class AIShows(BaseModel):
    ref: str = Field(description="The ref of one record, e.g. C12")
    shows: str = Field(description="What this record shows, in one line")


class AIMissing(BaseModel):
    what: str = Field(description="The missing fact")
    person: str | None = Field(description="Full name of the staff member who can find out")
    question: str = Field(description="The question to ask that person, at most 300 characters")


class AIHypothesis(BaseModel):
    ref: str = Field(description="H and a number for an open one, N1, N2 and so on for a new one")
    kind: Literal["opportunity", "risk", "explanation"]
    statement: str = Field(description="One sentence that evidence could prove wrong")
    standing: Literal["unproven", "supported", "weakened"]
    rivals: list[str] = Field(description="1 to 3 other explanations of the same records")
    evidence_for: list[AIShows]
    evidence_against: list[AIShows]
    missing: list[AIMissing] = Field(description="Up to 3 facts that would settle it")
    search_words: list[str] = Field(
        description="Up to 12 single words, with synonyms, that later records may use"
    )


class AIItem(BaseModel):
    kind: Kind
    text: str = Field(description="The point, 1 or 2 sentences")
    why: str = Field(description="Why it matters for growth or profit, one sentence")
    refs: list[str] = Field(description="Refs of the records it rests on")
    hypothesis: str | None = Field(description="Ref of the hypothesis it belongs to, or null")


class AINote(BaseModel):
    headline: str = Field(description="What Bimad should take from today, one sentence")
    items: list[AIItem] = Field(description="At most 7, most important first")
    hypotheses: list[AIHypothesis] = Field(description="Only new ones and ones that changed")


SYSTEM = f"""You are the strategic intelligence officer of Afroshine, a Nigerian company of under
10 staff led by its founder Bimad. Every working day, after the staff reports are in, you write
Bimad a short Strategic Intelligence Note. The daily brief already reports the day. Your work is to
think: what does today's news mean next to everything else the company knows?

How to think:
- Start from new_since_last_note. For each new record ask what older record it belongs with, across
  people and departments, and how it bears on the objectives and on Bimad's strategic inputs.
- A connection is a hypothesis, not a fact. Always name what else could explain the same records.
- Look for evidence against a hypothesis as hard as for it. Several records of the same event or
  from the same person count as one.
- Never say that demand, a cause or a benefit is proven. Words such as may and possible are right.
- One weak signal that could matter for growth, profit or a serious risk is worth keeping as an
  unproven hypothesis, so that a later signal can join it. It need not be an item in the note.
- Two things that only share a word are not connected. Saying that nothing connects today is a good
  answer: leave items empty then. A pattern that is not there costs Bimad more than silence.

What the records are:
- Check-ins, Daily Logs, company context, meetings, tasks and researched companies are raw: what
  someone reported. Approved knowledge, decisions, objectives and initiatives are confirmed.
- Where records contradict each other and it matters, report the contradiction and do not choose.

Items, at most {MAX_ITEMS}, one line of thought each:
- signal: one new report that matters for the business, and why.
- pattern: the same thing coming up more than once. It needs at least 2 records.
- opportunity: a possible gain worth investigating.
- contradiction: records that cannot both be true. It needs at least 2 records.
- missing_evidence: what must be known before Bimad can decide something.
- investigation: who should find out what.
- action: something to do now, only when the evidence is already enough.
Do not repeat the daily brief, and do not repeat an earlier note unless something changed.
earlier_notes shows how Bimad marked past items: write more like the useful ones.

Hypotheses:
- Return an open one only if today's records change it, under its own H ref. Return a new one as N1,
  N2 and so on. Do not return one that Bimad decided, or a new one that says the same as another.
- supported means at least 2 records from 2 people point to it; weakened means records speak
  against it. Bimad alone confirms or rejects.
- A question in missing goes to the person by name if Bimad agrees. Ask for one fact they can find
  out, in words that make sense on their own. Never reveal in it the hypothesis, or what someone
  else wrote in a check-in, a Daily Log or a post marked only_bimad.
- questions under a hypothesis are already asked. An answer is evidence: return the hypothesis with
  the answer for or against it. Do not ask again what was asked or what Bimad refused.

Use only the records given, and give the refs for every claim. Never invent names, figures or dates.
No judgement of anyone's character and no ranking of people. Write plainly and briefly. Do not write
refs in the text."""


# What Claude reads ------------------------------------------------------------------


def _with_ref(facts: Any) -> Iterator[dict[str, Any]]:
    if isinstance(facts, list):
        for x in facts:
            yield from _with_ref(x)
    elif isinstance(facts, dict):
        if "ref" in facts:
            yield facts
        for v in facts.values():
            if isinstance(v, list):
                yield from _with_ref(v)


def _first(fact: dict[str, Any], *keys: str) -> Any:
    return next((fact[k] for k in keys if fact.get(k)), None)


def sources(
    facts: dict[str, Any], records: dict[str, tuple[str, UUID]]
) -> dict[str, dict[str, Any]]:
    """ref -> the record behind it, as Bimad sees it under a claim."""
    out = {}
    for f in _with_ref(facts):
        if f["ref"] not in records:
            continue
        record, rid = records[f["ref"]]
        out[f["ref"]] = {
            "record": record,
            "id": str(rid),
            "label": "verified" if record in VERIFIED else "raw",
            "who": _first(f, "person", "owner", "lead", "recorded_by"),
            "day": _first(f, "day", "posted", "finished_on", "closed_on"),
            "title": cut(_first(f, "title", "name", "question") or "Daily Log", 160),
            "text": cut(
                _first(f, "answer", "text", "did", "summary", "decision", "what_happened", "proof"),
                240,
            ),
        }
    return out


async def _last_note(conn: asyncpg.Connection, day: date) -> datetime:
    v = await conn.fetchval(
        """select note ->> 'generated_at' from work.briefs
            where day < $1 and note ->> 'status' = 'ready' order by day desc limit 1""",
        day,
    )
    return datetime.fromisoformat(v) if v else clock.now_wat() - timedelta(days=FIRST_DAYS)


async def _new_ids(conn: asyncpg.Connection, since: datetime) -> set[UUID]:
    rows = await conn.fetch(
        """select i.id from work.checkin_items i join work.checkins c on c.id = i.checkin_id
            where i.answer is not null and coalesce(i.answered_at, c.submitted_at) > $1
           union select id from work.daily_logs where submitted_at > $1
           union select id from knowledge.hub_posts where created_at > $1
           union select post_id from knowledge.hub_comments where created_at > $1
           union select id from work.meetings where created_at > $1
           union select task_id from work.task_events
                  where created_at > $1
                    and to_state in ('blocked', 'pushed_back', 'done', 'verified', 'cancelled')
           union select id from work.decisions where greatest(created_at, confirmed_at) > $1
           union select id from knowledge.units where approved_at > $1
           union select id from knowledge.records where updated_at > $1
           union select id from work.initiatives where greatest(created_at, closed_at) > $1""",
        since,
    )
    return {r["id"] for r in rows}


def _brief_evidence(ev: list[dict[str, Any]]) -> list[str]:
    return [f"{e.get('who') or e['record']}, {e.get('day')}: {e['shows']}" for e in ev[-8:]]


async def hypotheses(
    conn: asyncpg.Connection, records: dict[str, tuple[str, UUID]]
) -> tuple[dict[str, Any], dict[str, asyncpg.Record]]:
    """Facts for Claude, and the open hypotheses by ref (H and their number)."""
    rows = await conn.fetch(
        """select * from work.hypotheses where status not in ('confirmed', 'rejected')
            order by last_seen desc, number desc limit $1""",
        OPEN_HYPOTHESES,
    )
    decided = await conn.fetch(
        """select statement, status, verdict_note from work.hypotheses
            where status in ('confirmed', 'rejected') order by decided_at desc limit 20"""
    )
    asked = await questions.of(conn, [r["id"] for r in rows])
    ref_of = {rid: ref for ref, (_, rid) in records.items()}

    def _asked(q: dict[str, Any]) -> dict[str, Any]:
        fact = {"person": q["person"], "question": q["question"], "state": q["state"]}
        if q["state"] == "refused":
            fact["bimad_said"] = q["reject_reason"]
        if q["state"] == "answered" and q["checkin_item_id"]:
            ref = ref_of.get(q["checkin_item_id"]) or f"Q{len(records) + 1}"
            records[ref] = ("checkin_item", q["checkin_item_id"])
            day = q["answered_at"].astimezone(clock.WAT).date().isoformat()
            fact |= {"ref": ref, "day": day, "answer": cut(q["answer"], 600)}
        return fact

    return {
        "open_hypotheses": [
            {
                "ref": f"H{r['number']}",
                "kind": r["kind"],
                "statement": r["statement"],
                "standing": r["status"],
                "since": r["first_seen"].isoformat(),
                "for": _brief_evidence(r["evidence_for"]),
                "against": _brief_evidence(r["evidence_against"]),
                "rivals": r["rivals"],
                "missing": [m["what"] for m in r["missing"]],
                "questions": [_asked(q) for q in asked.get(str(r["id"]), [])],
            }
            for r in rows
        ],
        "hypotheses_bimad_decided": [
            {"statement": r["statement"], "verdict": r["status"], "why": r["verdict_note"]}
            for r in decided
        ],
    }, {f"H{r['number']}": r for r in rows}


async def _earlier(conn: asyncpg.Connection, day: date) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        """select day, note -> 'items' as items from work.briefs
            where day < $1 and note ->> 'status' = 'ready' order by day desc limit 10""",
        day,
    )
    return [
        {"day": r["day"].isoformat(), "kind": i["kind"], "text": i["text"], "marked": i["mark"]}
        for r in rows
        for i in r["items"]
    ]


# What Claude may keep ---------------------------------------------------------------


def clean_ref(ref: str) -> str:
    return ref.strip().strip("[]#")


def _evidence(shows: list[AIShows], known: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for s in shows:
        src = known.get(clean_ref(s.ref))
        if src:
            out.setdefault(src["id"], src | {"shows": cut(s.shows, 300)})
    return list(out.values())


def _add(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged = {e["id"]: e for e in old} | {e["id"]: e for e in new}
    return list(merged.values())[-EVIDENCE_KEPT:]


def standing(claimed: str, pro: list[dict[str, Any]], con: list[dict[str, Any]]) -> str:
    """Claude proposes; the records decide."""
    if claimed == "weakened" and con:
        return "weakened"
    if claimed == "supported" and len({e["who"] or e["id"] for e in pro}) >= 2:
        return "supported"
    return "unproven"


async def _keep(
    conn: asyncpg.Connection,
    day: date,
    h: AIHypothesis,
    opened: dict[str, asyncpg.Record],
    known: dict[str, dict[str, Any]],
    names: dict[str, str],
) -> UUID | None:
    """Save one hypothesis; None when no real record supports or changes it."""
    pro, con = _evidence(h.evidence_for, known), _evidence(h.evidence_against, known)
    old = opened.get(clean_ref(h.ref))
    if not (pro or (con and old)):
        log.info("note.hypothesis_dropped", statement=h.statement)
        return None
    pro = _add(old["evidence_for"] if old else [], pro)
    con = _add(old["evidence_against"] if old else [], con)
    values = (
        standing(h.standing, pro, con),
        [cut(r, 300) for r in h.rivals[:3]],
        pro,
        con,
        [
            {
                "what": cut(m.what, 300),
                "person": names.get((m.person or "").strip().lower()),
                "question": cut(m.question, 500),
            }
            for m in h.missing[:3]
        ],
        " ".join(dict.fromkeys(w.strip().lower() for w in h.search_words[:12] if w.strip())),
        day,
    )
    if old:
        # The statement stays, so its evidence keeps meaning the same thing.
        return UUID(
            str(
                await conn.fetchval(
                    """update work.hypotheses set status = $2, rivals = $3, evidence_for = $4,
                              evidence_against = $5, missing = $6, search_words = $7,
                              last_seen = $8
                        where id = $1 returning id""",
                    old["id"],
                    *values,
                )
            )
        )
    return UUID(
        str(
            await conn.fetchval(
                """insert into work.hypotheses (kind, statement, status, rivals, evidence_for,
                           evidence_against, missing, search_words, first_seen, last_seen)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $9) returning id""",
                h.kind,
                cut(h.statement, 500),
                *values,
            )
        )
    )


def _item(
    i: AIItem, known: dict[str, dict[str, Any]], kept: dict[str, UUID]
) -> dict[str, Any] | None:
    """None when the claim has no real record behind it, or too few for its kind."""
    src = {known[r]["id"]: known[r] for r in map(clean_ref, i.refs) if r in known}
    need = 2 if i.kind in ("pattern", "contradiction") else 1
    if len(src) < need:
        log.info("note.item_dropped", kind=i.kind, text=i.text)
        return None
    hid = kept.get(clean_ref(i.hypothesis)) if i.hypothesis else None
    return {
        "kind": i.kind,
        "text": cut(i.text, 600),
        "why": cut(i.why, 400),
        "sources": list(src.values()),
        "hypothesis_id": str(hid) if hid else None,
        "mark": None,
    }


# The run ----------------------------------------------------------------------------


async def _save(conn: asyncpg.Connection, day: date, note: dict[str, Any]) -> None:
    await conn.execute("update work.briefs set note = $2 where day = $1", day, note)


async def write_note(day: date) -> str:
    """Write the day's note. Does nothing on a day without a brief."""
    async with db.transaction() as conn:
        if not await _setting(conn, "strategy_enabled", True):
            return "strategy is switched off"
        before = await conn.fetchrow("select note from work.briefs where day = $1 for update", day)
        if before is None:
            return "no brief for this day"
        old = before["note"] or {}
        runs = old.get("runs", 0) + 1
        await _save(
            conn,
            day,
            {
                "status": "running",
                "started_at": clock.now_wat().isoformat(),
                "runs": runs,
                "items": [],
            },
        )
    try:
        note = await _think(day)
    except gateway.AIRefused as e:
        note = {"status": "off", "reason": str(e), "items": []}
    except Exception:
        async with db.transaction() as conn:
            await _save(
                conn,
                day,
                {
                    "status": "off",
                    "reason": "Something went wrong while writing it",
                    "runs": runs,
                    "items": [],
                },
            )
        raise
    note |= {"runs": runs, "generated_at": clock.now_wat().isoformat()}
    async with db.transaction() as conn:
        await _save(conn, day, note)
        if note["items"]:
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title)
                   select id, 'strategy.note', 'brief', $1 from core.users
                    where role = 'founder' and status = 'active'""",
                f"Strategic Intelligence Note: {note['headline']}"[:300],
            )
    return f"note {note['status']}, {len(note['items'])} items"


async def ask_claude(
    facts: dict[str, Any], more_rules: str = "", capability: str = CAPABILITY
) -> gateway.AIResult:
    return await gateway.run(
        capability,
        SYSTEM + history.RULES + more_rules,
        "The company as JSON:\n" + json.dumps(facts, default=str, ensure_ascii=False),
        AINote,
        max_tokens=24000,
    )


async def _think(day: date) -> dict[str, Any]:
    async with db.connection() as conn:
        facts, refs = await evidence_pack(conn, day)
        records: dict[str, tuple[str, UUID]] = refs["records"]
        new = await _new_ids(conn, await _last_note(conn, day))
        fresh = [ref for ref, (_, rid) in records.items() if rid in new]
        if not fresh:
            return {
                "status": "ready",
                "headline": "Nothing new was reported since the last note.",
                "items": [],
            }
        about, opened = await hypotheses(conn, records)
        # Older records that belong to something Imperium is already watching.
        subject = " ".join(
            dict.fromkeys(w for r in opened.values() for w in r["search_words"].split())
        )
        facts |= about
        facts["older_records_on_open_hypotheses"] = await _same_subject(conn, subject, records)
        facts["new_since_last_note"] = fresh
        facts["earlier_notes"] = await _earlier(conn, day)
        memory = await recall.for_strategy(conn, day)
        if memory:
            facts |= memory.facts
        ids = await _staff(conn)
        full = {
            r["id"]: r["full_name"]
            for r in await conn.fetch("select id, full_name from core.users")
        }
    names = {name: full[uid] for name, uid in ids.items()}
    known = sources(facts, records)
    res = await ask_claude(facts, recall.RULES if memory else "")
    out: AINote = res.parsed
    kept: dict[str, UUID] = {}
    async with db.transaction() as conn:
        room = questions.MAX_NEW
        staff = await _staff(conn)
        for h in out.hypotheses:
            hid = await _keep(conn, day, h, opened, known, names)
            if hid:
                kept[clean_ref(h.ref)] = hid
                saved = await conn.fetchrow(
                    "select statement, missing from work.hypotheses where id = $1", hid
                )
                room -= await questions.propose(
                    conn,
                    hid,
                    saved["statement"],
                    saved["missing"],
                    staff,
                    list(_with_ref(facts)),
                    room,
                )
    kept = {ref: r["id"] for ref, r in opened.items()} | kept
    items = [x for x in (_item(i, known, kept) for i in out.items) if x][:MAX_ITEMS]
    return {
        "status": "ready",
        "headline": cut(out.headline, 400)
        if items
        else "Nothing in the new reports connects to anything worth your time today.",
        "items": items,
        "read": len(known),
        "new": len(fresh),
        "cost_usd": res.cost_usd_micros / 1_000_000,
    }


async def job(payload: dict[str, Any]) -> str:
    return await write_note(date.fromisoformat(str(payload["day"])))
