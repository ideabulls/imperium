"""Weekly Executive Report, built Friday 19:00 for Bimad's Saturday review.
Facts come from the records by rules; Claude (when on) writes the narrative.
Only Bimad sees it, so it doesn't pass through the queue (like the daily brief)."""

import json
from datetime import date, timedelta
from typing import Any, Literal

import asyncpg
import structlog
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import db

log = structlog.get_logger()

SECTIONS: dict[str, str] = {
    "wins": "Wins this week",
    "people": "People and accountability",
    "objectives": "Objectives and key results",
    "risks": "Risks and escalations",
    "decisions": "Decisions made",
    "patterns": "Patterns from Daily Logs",
    "ideas": "Ideas from the team",
    "knowledge": "Knowledge captured and gaps",
    "next_week": "Suggested focus for next week",
}
SectionKey = Literal[
    "wins",
    "people",
    "objectives",
    "risks",
    "decisions",
    "patterns",
    "ideas",
    "knowledge",
    "next_week",
]


class Item(BaseModel):
    text: str
    person: str | None = None


class Section(BaseModel):
    key: SectionKey
    items: list[Item]


class TaskProposal(BaseModel):
    person: str
    title: str = Field(description="Short task title, a concrete piece of work")
    why: str
    risk: Literal["low", "medium", "high"]


class AIReport(BaseModel):
    headline: str = Field(description="One sentence: the week in a line")
    sections: list[Section]
    task_proposals: list[TaskProposal] = Field(default_factory=list)


SYSTEM = """You are Imperium, the virtual executive layer of Afroshine (Lagos, under 10 staff).
Write the Weekly Executive Report for Bimad, the founder, from the week's facts (JSON).
Be blunt and specific: name people, numbers and task numbers. No praise padding, no ranking of
people. Use only the facts given. Each item is one or two short sentences. For next_week give at
most 5 concrete suggestions; Bimad decides.
The daily_logs facts are the staff's private Daily Logs for the week. In "patterns" name
recurring problems (the same client, vendor, office or kind of delay coming up more than once),
risks you predict for next week from them, and suggested changes to how work is done. Then
propose at most 2 tasks per person in task_proposals, only where the logs clearly call for one;
each waits for Bimad's approval. In "ideas" name each idea staff shared this week and its author,
and say what it could bring and what is missing to judge it; leave the section out when there are
none. An idea marked only_bimad is private: never use it in a task proposal. Never
quote one person's log in another person's task."""


def week_start_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


async def collect(conn: asyncpg.Connection, start: date) -> dict[str, Any]:
    end = start + timedelta(days=7)
    people = await conn.fetch(
        """select u.id, u.full_name,
              (select count(*) from work.tasks t where t.owner_id = u.id
                 and t.assigned_at >= $1 and t.assigned_at < $2) as given,
              (select count(*) from work.tasks t where t.owner_id = u.id
                 and t.done_at >= $1 and t.done_at < $2) as done,
              (select count(*) from work.tasks t where t.owner_id = u.id
                 and t.done_at >= $1 and t.done_at < $2 and t.due_on is not null
                 and (t.done_at at time zone 'Africa/Lagos')::date > t.due_on) as done_late,
              (select count(*) from work.tasks t where t.owner_id = u.id
                 and t.state in ('assigned','acknowledged','in_progress','blocked','pushed_back')
                 and t.due_on < ($2::date - 1)) as overdue_now,
              (select count(*) from work.checkins c where c.user_id = u.id
                 and c.day >= $1 and c.day < $2 and c.status::text like 'submitted%') as checkins,
              (select count(*) from work.checkins c where c.user_id = u.id
                 and c.day >= $1 and c.day < $2) as checkins_due
             from core.users u where u.status = 'active' and u.role <> 'founder'
            order by u.full_name""",
        start,
        end,
    )
    verified = await conn.fetch(
        """select t.number, t.title, u.full_name from work.tasks t
             left join core.users u on u.id = t.owner_id
            where t.verified_at >= $1 and t.verified_at < $2 order by t.number""",
        start,
        end,
    )
    esc = await conn.fetch(
        """select e.level, e.title, e.status, u.full_name from work.escalations e
             left join core.users u on u.id = e.subject_user_id
            where e.opened_at < $2 and (e.status = 'open' or e.resolved_at >= $1)
            order by e.level desc""",
        start,
        end,
    )
    krs = await conn.fetch(
        """select o.title as objective, k.title, k.status, k.current_value, k.target_value, k.unit
             from work.key_results k join work.objectives o on o.id = k.objective_id
            where o.status = 'active' order by o.sort_order, k.sort_order"""
    )
    decisions = await conn.fetch(
        """select title, decision, status from work.decisions
            where decided_on >= $1 and decided_on < $2 order by decided_on, created_at""",
        start,
        end,
    )
    meetings = await conn.fetchval(
        "select count(*) from work.meetings where held_on >= $1 and held_on < $2", start, end
    )
    knowledge = await conn.fetch(
        """select title, kind from knowledge.units
            where approved_at >= $1 and approved_at < $2""",
        start,
        end,
    )
    gaps = await conn.fetch(
        "select question from knowledge.gaps where status = 'open' order by created_at limit 10"
    )
    waiting = await conn.fetchval("select count(*) from knowledge.units where status = 'submitted'")
    posts = await conn.fetchval(
        "select count(*) from knowledge.hub_posts where created_at >= $1 and created_at < $2",
        start,
        end,
    )
    ideas = await conn.fetch(
        """select u.full_name as person, p.title, left(p.body, 1500) as text,
                  p.visibility = 'bimad' as only_bimad
             from knowledge.hub_posts p join core.users u on u.id = p.author_id
            where p.kind = 'idea' and p.status <> 'archived'
              and p.created_at >= $1 and p.created_at < $2
            order by p.created_at limit 30""",
        start,
        end,
    )
    from app.modules.dailylog.engine import week_facts

    return {
        "daily_logs": await week_facts(conn, start, end),
        "week": f"{start.isoformat()} to {(end - timedelta(days=1)).isoformat()}",
        "people": [
            {k: (str(p[k]) if k == "id" else p[k]) for k in p.keys() if k != "id"} for p in people
        ],
        "tasks_verified": [
            {"number": v["number"], "title": v["title"], "person": v["full_name"]} for v in verified
        ],
        "escalations": [
            {
                "level": f"L{e['level']}",
                "title": e["title"],
                "status": e["status"],
                "person": e["full_name"],
            }
            for e in esc
        ],
        "key_results": [dict(k) for k in krs],
        "decisions": [dict(d) for d in decisions],
        "meetings_recorded": meetings,
        "knowledge_approved": [dict(k) for k in knowledge],
        "knowledge_waiting_approval": waiting,
        "hub_posts": posts,
        "ideas": [dict(i) for i in ideas],
        "open_gaps": [g["question"] for g in gaps],
    }


def rules_sections(f: dict[str, Any]) -> list[dict[str, Any]]:
    s: dict[str, list[dict[str, Any]]] = {k: [] for k in SECTIONS}
    for v in f["tasks_verified"]:
        s["wins"].append({"text": f"#{v['number']} {v['title']} verified", "person": v["person"]})
    for p in f["people"]:
        n = p["full_name"]
        bits = [
            f"{p['done']} of {p['given']} new tasks done"
            if p["given"]
            else f"{p['done']} tasks done"
        ]
        if p["done_late"]:
            bits.append(f"{p['done_late']} late")
        if p["overdue_now"]:
            bits.append(f"{p['overdue_now']} overdue now")
        if p["checkins_due"]:
            bits.append(f"check-ins {p['checkins']}/{p['checkins_due']}")
        dl = next((x for x in f.get("daily_logs", []) if x["person"] == n), None)
        if dl:
            bits.append(
                f"Daily Logs {dl['on_time']} on time, {dl['late']} late, {dl['missed']} missed"
            )
        s["people"].append({"text": f"{n}: " + ", ".join(bits), "person": n})
    for k in f["key_results"]:
        tgt = f" of {k['target_value']}" if k["target_value"] is not None else ""
        s["objectives"].append(
            {
                "text": f"{k['objective']}: {k['title']} {k['current_value']}{tgt} "
                f"{k['unit'] or ''} ({k['status'].replace('_', ' ')})".replace("  ", " "),
                "person": None,
            }
        )
    for e in f["escalations"]:
        s["risks"].append(
            {"text": f"{e['level']} {e['title']} ({e['status']})", "person": e["person"]}
        )
    for d in f["decisions"]:
        s["decisions"].append(
            {"text": f"{d['title']}: {d['decision']} ({d['status']})", "person": None}
        )
    if f["knowledge_approved"] or f["hub_posts"] or f["knowledge_waiting_approval"]:
        s["knowledge"].append(
            {
                "text": f"{len(f['knowledge_approved'])} knowledge items approved, "
                f"{f['knowledge_waiting_approval']} waiting for you, "
                f"{f['hub_posts']} Hub posts, {f['meetings_recorded']} meetings recorded",
                "person": None,
            }
        )
    for dl in f.get("daily_logs", []):
        blockers = [x for x in dl["logs"] if x.get("blocked")]
        if len(blockers) >= 2:
            s["patterns"].append(
                {
                    "text": f"{dl['person']} reported a blocker on {len(blockers)} days: "
                    + "; ".join(str(x["blocked"])[:80] for x in blockers[:3]),
                    "person": dl["person"],
                }
            )
    for i in f["ideas"]:
        s["ideas"].append({"text": i["title"], "person": i["person"]})
    for g in f["open_gaps"]:
        s["knowledge"].append({"text": f"Gap: {g}", "person": None})
    return [{"key": k, "title": SECTIONS[k], "items": v} for k, v in s.items() if v]


async def _task_drafts(conn: asyncpg.Connection, start: date, tasks: list[TaskProposal]) -> int:
    from app.modules.brief.engine import _staff_ids

    await conn.execute(
        """delete from ai.drafts where status = 'draft' and capability_key = 'task.from_log'
             and body ->> 'source' = 'weekly' and body ->> 'week' = $1""",
        start.isoformat(),
    )
    ids = await _staff_ids(conn)
    made = 0
    for t in tasks:
        uid = ids.get(t.person.lower()) or ids.get(t.person.split()[0].lower())
        if not uid:
            continue
        await conn.execute(
            """insert into ai.drafts (capability_key, subject_user_id, risk, review_window,
                   title, body, rationale)
               values ('task.from_log', $1, $2::ai.risk_level, 1, 'Suggested task (weekly)',
                       $3, $4)""",
            uid,
            t.risk,
            {
                "user_id": str(uid),
                "title": t.title[:200],
                "source": "weekly",
                "week": start.isoformat(),
            },
            t.why,
        )
        made += 1
    return made


async def build_weekly(start: date) -> str:
    async with db.transaction() as conn:
        await conn.execute(
            """insert into work.weekly_reports (week_start, status) values ($1, 'running')
               on conflict (week_start) do update set status = 'running'""",
            start,
        )
        facts = await collect(conn, start)
    rules = rules_sections(facts)
    mode, headline, sections, note, cost = "rules", None, rules, None, 0
    tasks: list[TaskProposal] = []
    try:
        res = await gateway.run(
            "report.weekly",
            SYSTEM,
            "The week's facts as JSON:\n" + json.dumps(facts, default=str, ensure_ascii=False),
            AIReport,
        )
        rep: AIReport = res.parsed
        mode, headline, cost = "ai", rep.headline, res.cost_usd_micros
        sections = [
            {"key": x.key, "title": SECTIONS[x.key], "items": [i.model_dump() for i in x.items]}
            for x in rep.sections
            if x.items
        ]
        tasks = rep.task_proposals
    except gateway.AIRefused as e:
        note = str(e)
        log.info("weekly.rules_only", reason=note)
    async with db.transaction() as conn:
        await _task_drafts(conn, start, tasks)
        report_id = await conn.fetchval(
            """update work.weekly_reports set status = 'ready', mode = $2, headline = $3,
                      sections = $4, facts = $5, ai_note = $6,
                      cost_usd_micros = cost_usd_micros + $7, generated_at = now(),
                      reviewed_at = null
                where week_start = $1 returning id""",
            start,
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
                   values ($1, 'report.weekly', 'weekly_report', $2, $3, $3)""",
                founder,
                "This week's Executive Report is ready for your Saturday review",
                report_id,
            )
    return f"weekly report {start} ({mode})"
