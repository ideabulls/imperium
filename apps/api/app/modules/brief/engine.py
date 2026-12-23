"""The daily analysis behind the Chairman Brief (design section on the 10:30
analysis). Facts come from the records; rules produce a brief that is always
ready; Claude then writes the brief and proposes instructions and follow-ups,
which wait in the Verification Queue for Bimad."""

import json
from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg
import structlog
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import db
from app.modules.dailylog.engine import last_log
from app.modules.learning import recall

log = structlog.get_logger()

SECTIONS: dict[str, str] = {
    "decisions": "Needs your decision",
    "blocked": "Blocked",
    "overdue": "Overdue and slipping",
    "risks": "Risks",
    "missed": "Missing check-ins",
    "people": "Per person",
    "wins": "Moved forward",
    "followups": "Answers to your follow-ups",
    "commitments": "Weekly commitments",
    "away": "Away today",
    "gaps": "What we don't know yet",
    "context": "Shared context",
    "focus": "Suggested focus for today",
}
SectionKey = Literal[
    "decisions",
    "blocked",
    "overdue",
    "risks",
    "missed",
    "people",
    "wins",
    "followups",
    "commitments",
    "away",
    "gaps",
    "context",
    "focus",
]


class BriefItem(BaseModel):
    text: str
    person: str | None = None


class BriefSection(BaseModel):
    key: SectionKey
    items: list[BriefItem]


class Proposal(BaseModel):
    kind: Literal["instruction", "followup", "task"]
    person: str
    text: str
    why: str
    risk: Literal["low", "medium", "high"]
    from_daily_log: bool = Field(
        default=False, description="True when this answers the person's last Daily Log"
    )


class AIBrief(BaseModel):
    headline: str
    sections: list[BriefSection]
    proposals: list[Proposal] = Field(default_factory=list)


class InformedProposal(Proposal):
    used: list[str] = Field(description="Refs of the knowledge and decisions it relies on")


class InformedBrief(AIBrief):
    """The brief once Imperium also reads past corrections and approved knowledge."""

    proposals: list[InformedProposal] = Field(default_factory=list)  # type: ignore[assignment]


SYSTEM = """You are Imperium, the chief of staff for Bimad, founder and CEO of Afroshine \
Global, a small company in Lagos, Nigeria (about 5 staff, flat structure, each person owns \
several responsibility areas). Every working morning staff answer a short check-in by 10:30 \
WAT, and every evening they write a Daily Log (what they did, what blocked them, what they \
need, what they learned, with optional attachments described by a one-line note). You \
read the facts from the company's records and write Bimad's Chairman Brief, which he reads \
before he releases each person's Daily Instructions by 11:30.

Rules:
- Use only the facts given. Never invent numbers, names, clients or events. If something \
important is unknown, say so in the "gaps" section.
- Be short and specific: one line per item, name the person, quote task numbers as #12.
- Put an item in only one section. Leave a section out when it has nothing.
- Escalations at L2 or L3 belong in "risks", L3 first.
- "decisions" is only for things that need Bimad himself: pushed-back tasks, work done and \
waiting for his verification, and explicit requests to him.
- The headline is one sentence on the state of the company today.
- Proposals are drafts for Bimad to approve, edit or reject; nothing reaches staff without \
his approval. Propose at most 2 per person and only where it clearly helps: an "instruction" \
is a line for that person's Daily Instructions today; a "followup" is a question to ask them \
in tomorrow's check-in; a "task" is a concrete piece of work, phrased as a short task title, \
for the person who can clear a blocker or meet a need raised in a Daily Log. Set \
from_daily_log when a proposal answers that person's last Daily Log. Treat Daily Log entries \
as private: never quote one person's log in a proposal meant for someone else; describe the \
work instead. Give each a one-line reason and a risk: low (routine nudge), medium \
(changes priorities), high (touches money, clients, or people matters).
- "shared_context" holds what staff posted in Company Context since the last brief: \
happenings, experiences, ideas and concerns shared at any time. Use it as background to \
understand the company, and put anything Bimad should know or act on in the right section \
(a concern may be a risk, an idea may need a decision); summarise the rest in "context". \
Posts marked only_bimad are private between the author and Bimad: never mention them in a \
proposal meant for someone else.
- No judgement of character and no ranking of people. Plain English."""


TEXT_BUDGET = 60_000  # characters of attached text files read per analysis
TEXT_EACH = 20_000
TEXT_TYPES = (".txt", ".md", ".csv", ".vtt", ".srt", ".json")


async def _attachments(
    conn: asyncpg.Connection, user_id: UUID, day: date, budget: list[int]
) -> list[dict[str, Any]]:
    """File names and notes; short text files (such as meeting transcripts)
    are read too, within a small budget so the AI cap is safe."""
    from app.core.storage import get_storage

    out: list[dict[str, Any]] = []
    for f in await conn.fetch(
        """select file_name, note, content_type, size_bytes, storage_path, status
             from work.daily_log_files
            where user_id = $1 and day = $2 and status in ('stored', 'archived')
            order by created_at""",
        user_id,
        day,
    ):
        item: dict[str, Any] = {"file": f["file_name"], "note": f["note"]}
        texty = (f["content_type"] or "").startswith("text/") or f["file_name"].lower().endswith(
            TEXT_TYPES
        )
        if f["status"] == "stored" and texty and budget[0] > 0:
            text = await get_storage().read_text(
                "attachments", f["storage_path"], min(TEXT_EACH, budget[0])
            )
            if text:
                item["text"] = text
                budget[0] -= len(text)
        out.append(item)
    return out


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


CONTEXT_POSTS = 30
CONTEXT_CHARS = 1500


async def shared_context(conn: asyncpg.Connection, day: date) -> list[dict[str, Any]]:
    """Company Context posts since the previous working morning (Monday picks
    up the weekend), newest last, trimmed so the AI cap is safe."""
    back = 3 if day.weekday() == 0 else 1
    rows = await conn.fetch(
        """select p.id, p.kind, p.title, p.body, p.tags, p.visibility, p.created_at,
                  u.full_name,
                  (select coalesce(json_agg(json_build_object('file', f.file_name,
                                                              'note', f.note)), '[]')
                     from knowledge.hub_files f
                    where f.post_id = p.id and f.status = 'stored') as files,
                  (select count(*) from knowledge.hub_comments c where c.post_id = p.id)
                    as replies
             from knowledge.hub_posts p join core.users u on u.id = p.author_id
            where p.status <> 'archived' and p.kind <> 'profile_update'
              and p.created_at >= (($1::date - $2::int)::timestamp + time '10:30')
                                   at time zone 'Africa/Lagos'
            order by p.created_at desc limit $3""",
        day,
        back,
        CONTEXT_POSTS,
    )
    out = []
    for r in reversed(rows):
        body = r["body"]
        files = r["files"]
        if isinstance(files, str):
            files = json.loads(files)
        out.append(
            {
                "person": r["full_name"],
                "kind": r["kind"],
                "title": r["title"],
                "text": body if len(body) <= CONTEXT_CHARS else body[:CONTEXT_CHARS] + "…",
                "tags": list(r["tags"]),
                "only_bimad": r["visibility"] == "bimad",
                "files": files,
                "replies": r["replies"],
                "posted": r["created_at"].isoformat(),
            }
        )
    return out


def _late(c: asyncpg.Record) -> str:
    if not c["late"]:
        return ""
    return f" (late: {c['late_reason'][:300]})" if c["late_reason"] else " (late)"


async def collect(conn: asyncpg.Connection, day: date) -> dict[str, Any]:
    people = await conn.fetch(
        """select u.id, u.full_name, core.works_on(u.id, $1) as working
             from core.users u where u.status = 'active' and u.role <> 'founder'
            order by u.full_name""",
        day,
    )
    out: list[dict[str, Any]] = []
    budget = [TEXT_BUDGET]
    for p in people:
        uid = p["id"]
        areas = await conn.fetch(
            """select h.name from core.hats h join core.hat_assignments a on a.hat_id = h.id
                where a.ends_on is null and a.owner_id = $1 and h.status = 'active'
                order by h.sort_order""",
            uid,
        )
        c = await conn.fetchrow(
            """select id, status::text as status, late, late_reason from work.checkins
                where user_id = $1 and day = $2""",
            uid,
            day,
        )
        answers = []
        if c:
            answers = [
                {
                    "area": r["hat_name"] or r["kind"],
                    "question": r["prompt"],
                    "answer": (r["answer"] or {}).get("value"),
                }
                for r in await conn.fetch(
                    """select i.kind::text as kind, h.name as hat_name, i.prompt, i.answer
                         from work.checkin_items i left join core.hats h on h.id = i.hat_id
                        where i.checkin_id = $1 and i.answer is not null order by i.sort_order""",
                    c["id"],
                )
            ]
        daily_log = await last_log(conn, uid, day)
        if daily_log is not None:
            daily_log["attachments"] = await _attachments(
                conn, uid, date.fromisoformat(daily_log["day"]), budget
            )
        tasks = await conn.fetch(
            """select number, title, state::text as state, due_on, slip_count, blocked_reason,
                      pushback_reason, (due_on is not null and due_on < $2) as overdue,
                      (state = 'assigned' and ack_due_at < now()) as ack_late
                 from work.tasks
                where owner_id = $1 and state in ('assigned', 'acknowledged', 'pushed_back',
                                                  'in_progress', 'blocked', 'done')
                order by due_on nulls last""",
            uid,
            day,
        )
        commitments = await conn.fetch(
            """select outcome, status from work.weekly_commitments
                where user_id = $1 and week_start = $2 order by rank""",
            uid,
            _week_start(day),
        )
        leave = await conn.fetchval(
            """select kind::text from core.leave_entries where user_id = $1 and status = 'active'
                 and $2 between starts_on and ends_on limit 1""",
            uid,
            day,
        )
        out.append(
            {
                "name": p["full_name"],
                "areas": [a["name"] for a in areas],
                "working_today": p["working"],
                "on_leave": leave,
                "checkin": c["status"] + _late(c) if c else "none",
                "answers": answers,
                "last_daily_log": daily_log,
                "open_tasks": [
                    {
                        **{
                            k: t[k]
                            for k in (
                                "number",
                                "title",
                                "state",
                                "slip_count",
                                "overdue",
                                "ack_late",
                            )
                        },
                        "due": t["due_on"].isoformat() if t["due_on"] else None,
                        "blocked_reason": t["blocked_reason"],
                        "pushback_reason": t["pushback_reason"],
                    }
                    for t in tasks
                ],
                "week_commitments": [dict(x) for x in commitments],
            }
        )
    followups = await conn.fetch(
        """select u.full_name, f.question, f.answer -> 'value' as answer
             from work.followups f join core.users u on u.id = f.user_id
            where f.status = 'answered' and f.answered_at >= now() - interval '1 day'""",
    )
    escalations = await conn.fetch(
        """select e.level, e.title, u.full_name from work.escalations e
             left join core.users u on u.id = e.subject_user_id
            where e.status = 'open' order by e.level desc"""
    )
    krs = await conn.fetch(
        """select o.title as objective, k.title, k.status, k.current_value, k.target_value,
                  k.unit, u.full_name as owner
             from work.key_results k join work.objectives o on o.id = k.objective_id
             left join core.users u on u.id = o.owner_id
            where o.status = 'active' and k.status in ('at_risk', 'off_track')"""
    )
    proposed = await conn.fetch(
        "select title, decision from work.decisions where status = 'proposed' order by created_at"
    )
    return {
        "key_results_at_risk": [
            {
                "objective": k["objective"],
                "key_result": k["title"],
                "status": k["status"],
                "now": k["current_value"],
                "target": k["target_value"],
                "unit": k["unit"],
                "owner": k["owner"],
            }
            for k in krs
        ],
        "decisions_to_confirm": [dict(d) for d in proposed],
        "open_escalations": [
            {"level": f"L{x['level']}", "title": x["title"], "person": x["full_name"]}
            for x in escalations
        ],
        "day": day.isoformat(),
        "weekday": day.strftime("%A"),
        "founder_on_leave": await conn.fetchval("select core.founder_on_leave($1)", day),
        "people": out,
        "shared_context": await shared_context(conn, day),
        "followups_answered": [
            {"person": f["full_name"], "question": f["question"], "answer": f["answer"]}
            for f in followups
        ],
    }


def rules_sections(facts: dict[str, Any]) -> list[dict[str, Any]]:
    s: dict[str, list[dict[str, Any]]] = {k: [] for k in SECTIONS}
    for p in facts["people"]:
        n = p["name"]
        if p["on_leave"]:
            s["away"].append({"text": f"{n} is on {p['on_leave']} leave.", "person": n})
        elif p["working_today"] and not p["checkin"].startswith("submitted"):
            s["missed"].append({"text": f"{n} has not submitted today's check-in.", "person": n})
        for t in p["open_tasks"]:
            ref = f"#{t['number']} {t['title']}"
            if t["state"] == "pushed_back":
                s["decisions"].append(
                    {"text": f"{n} pushed back {ref}: {t['pushback_reason']}", "person": n}
                )
            elif t["state"] == "done":
                s["decisions"].append(
                    {"text": f"{n} finished {ref}; waiting for your check.", "person": n}
                )
            elif t["state"] == "blocked":
                s["blocked"].append({"text": f"{ref}: {t['blocked_reason']}", "person": n})
            if t["overdue"] and t["state"] not in ("done",):
                s["overdue"].append(
                    {
                        "text": f"{ref} was due {t['due']}"
                        + (f", moved {t['slip_count']}×" if t["slip_count"] else ""),
                        "person": n,
                    }
                )
            elif t["ack_late"]:
                s["overdue"].append({"text": f"{ref} not acknowledged yet", "person": n})
        dl = p.get("last_daily_log")
        if dl:
            if dl.get("blocked"):
                s["blocked"].append(
                    {"text": f"{n} (Daily Log {dl['day']}): {dl['blocked']}", "person": n}
                )
            if dl.get("needs"):
                s["decisions"].append(
                    {"text": f"{n} needs (Daily Log {dl['day']}): {dl['needs']}", "person": n}
                )
        for a in p["answers"]:
            q = str(a["question"]).lower()
            val = str(a["answer"] or "").strip()
            if not val or val.lower() in ("none", "no", "nothing", "n/a", "-"):
                continue
            if "need from bimad" in q:
                s["decisions"].append({"text": f"{n} needs: {val}", "person": n})
            elif "blocking you" in q:
                s["blocked"].append({"text": f"{n}: {val}", "person": n})
    for e in facts.get("open_escalations", []):
        if e["level"] in ("L2", "L3"):
            s["risks"].append({"text": f"{e['level']}: {e['title']}", "person": e["person"]})
    for k in facts.get("key_results_at_risk", []):
        s["risks"].append(
            {
                "text": f"{k['objective']}: '{k['key_result']}' is {k['status'].replace('_', ' ')}",
                "person": k["owner"],
            }
        )
    for d in facts.get("decisions_to_confirm", []):
        s["decisions"].append({"text": f"Confirm decision: {d['title']}", "person": None})
    kinds = {"concern": "Concern", "idea": "Idea", "happening": "Happening"}
    for c in facts.get("shared_context", []):
        label = kinds.get(c["kind"], "Shared")
        target = "risks" if c["kind"] == "concern" else "context"
        private = " (to you only)" if c["only_bimad"] else ""
        s[target].append({"text": f"{label}{private}: {c['title']}", "person": c["person"]})
    for f in facts["followups_answered"]:
        s["followups"].append({"text": f"{f['question']} → {f['answer']}", "person": f["person"]})
    return [{"key": k, "title": SECTIONS[k], "items": v} for k, v in s.items() if v]


async def _staff_ids(conn: asyncpg.Connection) -> dict[str, UUID]:
    rows = await conn.fetch(
        "select id, full_name from core.users where status = 'active' and role <> 'founder'"
    )
    m: dict[str, UUID] = {}
    for r in rows:
        m[r["full_name"].lower()] = r["id"]
        m.setdefault(r["full_name"].split()[0].lower(), r["id"])
    return m


async def run_analysis(day: date) -> str:
    async with db.transaction() as conn:
        await conn.execute(
            """insert into work.briefs (day, status) values ($1, 'running')
               on conflict (day) do update set status = 'running'""",
            day,
        )
        facts = await collect(conn, day)
        memory = await recall.for_brief(conn, day, facts)
        if memory:
            facts |= memory.facts
    rules = rules_sections(facts)
    mode, headline, sections, note, cost = "rules", None, rules, None, 0
    proposals: list[Proposal] = []
    try:
        res = await gateway.run(
            "analysis.daily",
            SYSTEM + recall.BRIEF_RULES if memory else SYSTEM,
            "Today's facts as JSON:\n" + json.dumps(facts, default=str, ensure_ascii=False),
            InformedBrief if memory else AIBrief,
        )
        brief: AIBrief = res.parsed
        mode, headline, cost = "ai", brief.headline, res.cost_usd_micros
        sections = [
            {
                "key": sec.key,
                "title": SECTIONS[sec.key],
                "items": [i.model_dump() for i in sec.items],
            }
            for sec in brief.sections
            if sec.items
        ]
        proposals = brief.proposals
    except gateway.AIRefused as e:
        note = str(e)
        log.info("brief.rules_only", reason=note)

    async with db.transaction() as conn:
        ids = await _staff_ids(conn)
        log_ids = {
            p["name"].lower(): p["last_daily_log"]["log_id"]
            for p in facts["people"]
            if p.get("last_daily_log")
        }
        for p in facts["people"]:
            if p.get("last_daily_log"):
                log_ids.setdefault(p["name"].split()[0].lower(), p["last_daily_log"]["log_id"])
        await conn.execute(
            """delete from ai.drafts where status = 'draft' and capability_key in
                 ('instruction.item', 'followup.question', 'task.from_log')
                 and body ->> 'source' = 'analysis' and body ->> 'day' = $1""",
            day.isoformat(),
        )
        made = 0
        for p in proposals:
            uid = ids.get(p.person.lower()) or ids.get(p.person.split()[0].lower())
            if not uid:
                continue
            body: dict[str, Any] = {
                "user_id": str(uid),
                "day": day.isoformat(),
                "source": "analysis",
            }
            log_id = log_ids.get(p.person.lower()) or log_ids.get(p.person.split()[0].lower())
            if p.from_daily_log and log_id:
                body["log_id"] = log_id
            if p.kind == "instruction":
                cap, title = "instruction.item", "Daily Instructions line"
                body.update(kind="guidance", text=p.text)
            elif p.kind == "task":
                cap, title = "task.from_log", "Suggested task"
                body.update(title=p.text[:200])
            else:
                cap, title = "followup.question", "Follow-up question"
                body.update(question=p.text)
            used = memory.used(getattr(p, "used", [])) if memory else []
            why = p.why
            if used:
                why += " Based on: " + "; ".join(t for _, t in used) + "."
            await conn.execute(
                """insert into ai.drafts (capability_key, subject_user_id, risk, review_window,
                       title, body, rationale, read_corrections, used_ids)
                   values ($1, $2, $3::ai.risk_level, 1, $4, $5, $6, $7, $8)""",
                cap,
                uid,
                p.risk,
                title,
                body,
                why,
                memory.corrections if memory else [],
                [i for i, _ in used],
            )
            made += 1
        brief_id = await conn.fetchval(
            """update work.briefs set status = 'ready', mode = $2, headline = $3, sections = $4,
                      facts = $5, ai_note = $6, runs = runs + 1,
                      cost_usd_micros = cost_usd_micros + $7, generated_at = now(),
                      reviewed_at = null
                where day = $1 returning id""",
            day,
            mode,
            headline,
            sections,
            {"rules_sections": rules, "data": facts},
            note,
            cost,
        )
        founder = await conn.fetchval(
            "select id from core.users where role = 'founder' and status = 'active' limit 1"
        )
        if founder:
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title,
                       record_id, source_id)
                   values ($1, 'brief.ready', 'brief', $2, $3, $3)""",
                founder,
                "Chairman Brief is ready"
                + (f" with {made} proposal{'s' if made != 1 else ''} in the Queue" if made else "")
                + ("" if mode == "ai" else " (rules only)"),
                brief_id,
            )
    return f"{mode} brief, {made} proposals"
