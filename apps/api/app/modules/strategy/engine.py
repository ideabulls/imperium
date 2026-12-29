"""Strategic Advisory Panel (capability strategy.propose).

Builds an evidence pack from the last 4 weeks, how earlier work turned out and
older records on the same subject, asks Claude for up to
strategy_max_proposals strategies ranked by growth and profitability (or, for
"Test an idea", one strategy that builds or challenges Bimad's idea), and
writes each valid proposal as a high-risk draft in the Verification Queue.
Nothing reaches staff until Bimad approves (see service.apply_strategy).

Daily Log content is founder-only: it may be cited as evidence, which only
Bimad sees, but the prompt forbids quoting it in task text for staff."""

import json
from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

import asyncpg
import structlog
from pydantic import BaseModel, Field, ValidationError

from app.ai import gateway
from app.core import clock, db
from app.modules.brain import records as founder_records
from app.modules.brain.hub import find_posts
from app.modules.learning import recall
from app.modules.strategy import history
from app.modules.strategy.history import cut
from app.modules.strategy.schemas import Category, StrategyProposal

log = structlog.get_logger()

CAPABILITY = "strategy.propose"
WINDOW_DAYS = 28
TEXT = 300  # characters kept per free-text answer
OLDER_TEXT = 160  # and per answer older than RECENT_DAYS, so 4 weeks fit
RECENT_DAYS = 10
# Shared equally between the staff, so nobody's reports push out a colleague's.
CHECKIN_ANSWERS = 500
DAILY_LOGS = 150


# What Claude returns -----------------------------------------------------------


class AIRisk(BaseModel):
    risk: str
    mitigation: str


class AIChallenge(BaseModel):
    assumption: str
    evidence: str
    alternative: str


class AIEvidence(BaseModel):
    type: str = Field(
        description="checkin, daily_log, context, task, meeting, company, "
        "knowledge, decision, objective or initiative"
    )
    ref: str = Field(description="The ref given in the evidence pack, e.g. C12")
    label: str = Field(description="What the record shows, in one line")


class AITask(BaseModel):
    title: str
    owner: str = Field(description="Staff member's full name from the people list")
    due_on: date
    definition_of_done: str
    effort_size: Literal["small", "medium", "large"]


class AIMetric(BaseModel):
    title: str
    unit: str | None
    baseline: float
    target: float


class AIMoney(BaseModel):
    amount: float | None
    currency: str | None = Field(description="ISO code such as NGN or USD, or null")
    basis: str


class AICost(AIMoney):
    staff_days: float | None


class AIProposal(BaseModel):
    title: str
    category: Category
    objective_ref: str | None = Field(description="Ref of an active objective, e.g. O2")
    new_objective_title: str | None = Field(
        description="Only when no active objective fits; then objective_ref is null"
    )
    justification: str = Field(description="Why now, in 3 sentences or fewer")
    evidence: list[AIEvidence]
    benefit: AIMoney
    cost: AICost
    risks: list[AIRisk] = Field(description="Up to 3")
    assumptions: list[str]
    challenges: list[AIChallenge] = Field(
        description="Bimad's inputs or past decisions that the evidence contradicts"
    )
    lead: str = Field(description="Full name of the lead")
    contributors: list[str]
    tasks: list[AITask] = Field(description="Up to 8")
    starts_on: date
    review_on: date
    ends_on: date
    metrics: list[AIMetric] = Field(description="1 to 3, with baseline and target")
    rank_reason: str = Field(description="Expected benefit against cost and risk, one sentence")


class AIStrategies(BaseModel):
    proposals: list[AIProposal]
    note: str = Field(description="Gaps in the evidence or data Imperium lacks, one paragraph")


SYSTEM = (
    """You are the Strategic Advisory Panel of Imperium, the virtual executive layer of
Afroshine, a Nigerian company of under 10 staff led by its founder Bimad. Propose strategies
that grow revenue and profit. Rank proposals by expected benefit relative to cost and risk.

Rules:
- Use only the evidence pack. Every proposal cites records by their ref. A claim without a
  source is not allowed; if data is missing (for example cost figures), say so in the cost or
  benefit basis and make collecting that data the first task.
- Link each proposal to an active objective by its ref; propose a new objective title only if
  none fits.
- Choose the lead, contributors and task owners from the people list, using their job, skills,
  primary areas, authority and spare capacity (capacity minus load). Do not overload anyone.
- Up to 8 tasks, each with an owner, due date (a working day on or after the start) and a
  definition of done. 1 to 3 measurable metrics with baseline and target. Up to 3 risks, each
  with a mitigation. Dates: start on or after today; review within 2 to 4 weeks of start.
- Challenge Bimad when the evidence contradicts one of Bimad's strategic inputs or past
  decisions: name the assumption, the evidence against it, and a better alternative. Do not
  challenge by default.
- Daily Log entries are private to Bimad. You may cite them as evidence, but never quote or
  reveal them in task titles or definitions of done, which staff will read.
- Money is in its own currency, never converted. Write plainly and briefly."""
    + history.RULES
)


# Evidence pack ----------------------------------------------------------------------


def _cut(v: Any, n: int = TEXT) -> str:
    return cut(v, n)


async def evidence_pack(
    conn: asyncpg.Connection, day: date, in_full: bool = False
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The facts Claude reads, plus ref maps: objective ref -> id, and every
    ref -> (record type, id) so evidence stays traceable after this run.
    in_full keeps all of what Bimad recorded, for work that must miss none of it."""
    since = day - timedelta(days=WINDOW_DAYS)
    recent = day - timedelta(days=RECENT_DAYS)
    records: dict[str, tuple[str, UUID]] = {}
    refs: dict[str, Any] = {"objectives": {}, "records": records}

    def ref_for(ref: str, record: str, rid: UUID) -> str:
        records[ref] = (record, rid)
        return ref

    objectives = []
    for i, o in enumerate(
        await conn.fetch(
            """select o.id, o.quarter, o.title, u.full_name as owner from work.objectives o
                 left join core.users u on u.id = o.owner_id
                where o.status = 'active' order by o.quarter, o.sort_order, o.title"""
        ),
        start=1,
    ):
        ref = f"O{i}"
        refs["objectives"][ref] = o["id"]
        ref_for(ref, "objective", o["id"])
        krs = await conn.fetch(
            """select title, start_value, current_value, target_value, unit, status
                 from work.key_results where objective_id = $1 order by sort_order""",
            o["id"],
        )
        objectives.append(
            {
                "ref": ref,
                "quarter": o["quarter"],
                "title": o["title"],
                "owner": o["owner"],
                "key_results": [
                    {
                        "title": k["title"],
                        "start": float(k["start_value"]),
                        "current": None
                        if k["current_value"] is None
                        else float(k["current_value"]),
                        "target": None if k["target_value"] is None else float(k["target_value"]),
                        "unit": k["unit"],
                        "status": k["status"],
                    }
                    for k in krs
                ],
            }
        )

    people = [
        {
            "name": p["full_name"],
            "job_title": p["job_title"],
            "job": _cut(p["job_description"], 500),
            "skills": [f"{s.get('name')} ({s.get('level')})" for s in (p["skills"] or [])],
            "decision_authority": _cut(p["decision_authority"], 200),
            "primary_areas": list(p["primary_areas"] or []),
            "secondary_areas": list(p["secondary_areas"] or []),
            "capacity_points": p["capacity_points"],
            "load_points": p["load"],
        }
        for p in await conn.fetch(
            """select u.id, u.full_name, p.job_title, p.job_description, p.skills,
                      p.decision_authority, coalesce(p.capacity_points, 20) as capacity_points,
                      (select array_agg(h.name) from core.hat_assignments a
                         join core.hats h on h.id = a.hat_id
                        where a.owner_id = u.id and a.ends_on is null and a.weight = 'primary')
                        as primary_areas,
                      (select array_agg(h.name) from core.hat_assignments a
                         join core.hats h on h.id = a.hat_id
                        where a.owner_id = u.id and a.ends_on is null and a.weight = 'secondary')
                        as secondary_areas,
                      (select coalesce(sum(case t.effort_size when 'small' then 1
                                when 'medium' then 3 when 'large' then 8 else 2 end), 0)
                         from work.tasks t where t.owner_id = u.id
                          and t.state in ('assigned', 'acknowledged', 'pushed_back',
                                          'in_progress', 'blocked')
                          and (t.starts_on is null
                               or t.starts_on <= current_date + 6))::int as load
                 from core.users u left join core.employee_profiles p on p.user_id = u.id
                where u.status = 'active' and u.role <> 'founder' order by u.full_name"""
        )
    ]

    staff = max(len(people), 1)

    initiatives = [
        {
            "ref": ref_for(r["ref"], "initiative", r["id"]),
            **{k: v for k, v in r.items() if k not in ("id", "ref")},
        }
        for r in await conn.fetch(
            """select i.id, 'S-' || i.number as ref, i.title, i.category, i.status, i.health,
                      o.title as objective, u.full_name as lead, i.review_on::text,
                      i.ends_on::text,
                      (select r.summary from work.initiative_reviews r where r.initiative_id = i.id
                        order by r.day desc limit 1) as last_review,
                      (select count(*) from work.tasks t where t.initiative_id = i.id
                         and t.state not in ('done', 'verified', 'cancelled'))::int as open_tasks
                 from work.initiatives i join work.objectives o on o.id = i.objective_id
                 join core.users u on u.id = i.lead_id
                where i.status in ('active', 'paused') order by i.number"""
        )
    ]

    answers = [
        {
            "ref": ref_for(f"A{n}", "checkin_item", r["id"]),
            "day": str(r["day"]),
            "person": r["full_name"],
            "question": r["prompt"],
            "answer": _cut(r["said"], TEXT if r["day"] >= recent else OLDER_TEXT),
        }
        for n, r in enumerate(
            await conn.fetch(
                """select id, day, full_name, prompt, said
                     from (select i.id, c.day, u.full_name, i.prompt, i.sort_order,
                                  i.answer ->> 'value' as said,
                                  row_number() over (partition by c.user_id
                                                     order by c.day desc, i.sort_order) as n
                             from work.checkin_items i join work.checkins c on c.id = i.checkin_id
                             join core.users u on u.id = c.user_id
                            where c.day >= $1 and length(i.answer ->> 'value') > 3
                              and lower(btrim(i.answer ->> 'value', ' .')) not in
                                  ('none', 'nothing', 'nil', 'not applicable')) x
                    where n <= $2 order by day desc, full_name, sort_order""",
                since,
                CHECKIN_ANSWERS // staff,
            ),
            start=1,
        )
    ]

    logs = [
        {
            "ref": ref_for(f"L{n}", "daily_log", r["id"]),
            "founder_only": True,
            "day": str(r["day"]),
            "person": r["full_name"],
            **{
                k: _cut(r[k], TEXT if r["day"] >= recent else OLDER_TEXT)
                for k in ("did", "blocked", "need", "learned")
                if r[k]
            },
        }
        for n, r in enumerate(
            await conn.fetch(
                """select id, day, full_name, did, blocked, need, learned
                     from (select l.*, u.full_name,
                                  row_number() over (partition by l.user_id
                                                     order by l.day desc) as n
                             from work.daily_logs l join core.users u on u.id = l.user_id
                            where l.day >= $1 and l.submitted_at is not null) x
                    where n <= $2 order by day desc, full_name""",
                since,
                DAILY_LOGS // staff,
            ),
            start=1,
        )
    ]

    context = [
        {
            "ref": ref_for(f"C{n}", "hub_post", r["id"]),
            "kind": r["kind"],
            "person": r["full_name"],
            "title": r["title"],
            "text": _cut(r["body"], 2000 if in_full else 600),
            **({"replies": _cut(r["replies"], 400)} if r["replies"] else {}),
            "only_bimad": r["visibility"] == "bimad",
            "posted": str(r["created_at"].date()),
        }
        for n, r in enumerate(
            await conn.fetch(
                """select p.id, p.kind, u.full_name, p.title, p.body, p.visibility, p.created_at,
                          (select string_agg(x.full_name || ': ' || h.body, ' | '
                                             order by h.created_at)
                             from knowledge.hub_comments h join core.users x on x.id = h.author_id
                            where h.post_id = p.id) as replies
                     from knowledge.hub_posts p join core.users u on u.id = p.author_id
                    where p.kind <> 'profile_update' and p.status <> 'archived'
                    order by (p.kind = 'strategic_input') desc, p.created_at desc limit 60"""
            ),
            start=1,
        )
    ]

    tasks = [
        {
            "ref": ref_for(f"T{r['number']}", "task", r["id"]),
            "title": r["title"],
            "owner": r["owner"],
            "state": r["state"],
            "due_on": str(r["due_on"]) if r["due_on"] else None,
            "slips": r["slip_count"],
            "blocked_reason": _cut(r["blocked_reason"], 200) or None,
            "proof": _cut(r["proof"], 200) or None,
            "objective": r["objective"],
        }
        for r in await conn.fetch(
            """select t.id, t.number, t.title, u.full_name as owner, t.state::text as state,
                      t.due_on, t.slip_count, t.blocked_reason, t.proof, o.title as objective
                 from work.tasks t left join core.users u on u.id = t.owner_id
                 left join work.objectives o on o.id = t.objective_id
                where t.state not in ('verified', 'cancelled')
                  and (t.state <> 'done' or t.done_at >= $1)
                order by (t.due_on < $2) desc nulls last, t.slip_count desc, t.due_on
                limit 80""",
            since,
            day,
        )
    ]

    meetings = [
        {
            "ref": ref_for(f"M{n}", "meeting", r["id"]),
            "day": str(r["held_on"]),
            "title": r["title"],
            "kind": r["kind"],
            "counterpart": r["counterpart"],
            "summary": _cut(r["summary"], 500),
        }
        for n, r in enumerate(
            await conn.fetch(
                """select id, held_on, title, kind, counterpart, summary from work.meetings
                    where held_on >= $1 order by held_on desc limit 30""",
                since,
            ),
            start=1,
        )
    ]

    companies = [
        {
            "ref": ref_for(f"Co{n}", "sales_company", r["id"]),
            "name": r["name"],
            "industry": r["industry"],
            "location": r["location"],
            "priority": r["priority"],
            "score": r["combined"],
            "status": r["status"],
            "next_action": _cut(r["next_action"], 200),
            "signals": [_cut(s, 200) for s in (r["signals"] or [])],
        }
        for n, r in enumerate(
            await conn.fetch(
                """select c.id, c.name, c.industry, c.location, c.priority, c.combined, c.status,
                          c.next_action,
                          (select array_agg(e.claim) from (select claim from sales.evidence e
                             where e.company_id = c.id and e.kind = 'signal'
                             order by e.created_at desc limit 3) e) as signals
                     from sales.companies c
                    where c.status in ('researched', 'pending_approval', 'approved', 'pushed',
                                       'validated', 'in_crm')
                    order by c.combined desc nulls last limit 20"""
            ),
            start=1,
        )
    ]

    decisions = [
        {
            "ref": ref_for(f"D{n}", "decision", r["id"]),
            "day": str(r["decided_on"]),
            "title": r["title"],
            "decision": _cut(r["decision"], 300),
            "reason": _cut(r["reason"], 300),
        }
        for n, r in enumerate(
            await conn.fetch(
                """select id, decided_on, title, decision, reason from work.decisions
                    where status = 'active' order by decided_on desc limit 30"""
            ),
            start=1,
        )
    ]

    knowledge = [
        {
            "ref": ref_for(f"K{n}", "knowledge_unit", r["id"]),
            "kind": r["kind"],
            "title": r["title"],
            "text": _cut(r["body"], 2000 if in_full else 300),
        }
        for n, r in enumerate(
            await conn.fetch(
                """select id, kind, title, body from knowledge.units where status = 'approved'
                    order by (kind = 'lesson') desc, curated_at desc nulls last limit $1""",
                200 if in_full else 30,
            ),
            start=1,
        )
    ]

    recorded = [
        {"ref": ref_for(f"F{n}", founder_records.record_type(r), r["id"])}
        | (founder_records.fact(r, 8000) if in_full else founder_records.fact(r))
        for n, r in enumerate(
            await (
                founder_records.for_review(conn, 500)
                if in_full
                else founder_records.for_review(conn)
            ),
            start=1,
        )
    ]

    facts = {
        "today": day.isoformat(),
        "window": f"{since.isoformat()} to {day.isoformat()}",
        "objectives": objectives,
        "people": people,
        "active_initiatives": initiatives,
        "checkin_answers": answers,
        "daily_logs_founder_only": logs,
        "company_context_and_bimad_inputs": context,
        "open_tasks": tasks,
        "meetings": meetings,
        "sales_companies": companies,
        "decisions": decisions,
        "approved_knowledge": knowledge,
        "founder_records": recorded,
    } | await history.outcomes(conn, day, ref_for)
    return facts, refs


async def _same_subject(
    conn: asyncpg.Connection, subject: str, records: dict[str, tuple[str, UUID]]
) -> list[dict[str, Any]]:
    """Records about the subject that are too old for the pack, with a ref each."""
    shown = {rid for _, rid in records.values()}
    older = [("hub_post", p["id"], _post(p)) for p in await find_posts(conn, subject, private=True)]
    older += await history.find_records(conn, subject)
    out: list[dict[str, Any]] = []
    for record, rid, fact in older:
        if rid not in shown:
            ref = f"X{len(out) + 1}"
            records[ref] = (record, rid)
            out.append({"ref": ref} | fact)
    return out


def _post(p: asyncpg.Record) -> dict[str, Any]:
    return {
        "person": p["person"],
        "title": p["title"],
        "text": _cut(p["body"], 600),
        "replies": _cut(p["replies"], 400) or None,
        "only_bimad": p["only_bimad"],
        "posted": str(p["created_at"].date()),
    }


# Turning Claude's answer into queue drafts ---------------------------------------


def _evidence(e: AIEvidence, records: dict[str, tuple[str, UUID]]) -> dict[str, Any]:
    """The refs are renumbered on every run, so save the record they stand for."""
    record, rid = records.get(e.ref.strip().strip("[]#"), (None, None))
    if record is None:
        log.info("strategy.unknown_evidence", ref=e.ref)
    return {"type": e.type, "record": record, "id": str(rid) if rid else None, "label": e.label}


def to_body(p: AIProposal, refs: dict[str, Any], staff: dict[str, UUID]) -> dict[str, Any] | None:
    """Map names and refs to ids and check the result against the approval rules.
    Returns None (and logs why) when the proposal cannot be used."""

    def who(name: str) -> UUID | None:
        n = name.strip().lower()
        return staff.get(n) or staff.get(n.split()[0] if n else "")

    lead = who(p.lead)
    owners = [who(t.owner) for t in p.tasks]
    if lead is None or any(o is None for o in owners):
        log.info("strategy.dropped", title=p.title, reason="unknown person")
        return None
    body: dict[str, Any] = {
        "title": p.title,
        "category": p.category,
        "objective_id": str(refs["objectives"][p.objective_ref])
        if p.objective_ref in refs["objectives"]
        else None,
        "new_objective": None,
        "justification": p.justification,
        "evidence": [_evidence(e, refs["records"]) for e in p.evidence],
        "benefit": p.benefit.model_dump(),
        "cost": p.cost.model_dump(),
        "risks": [r.model_dump() for r in p.risks[:3]],
        "assumptions": p.assumptions[:10],
        "challenges": [c.model_dump() for c in p.challenges[:5]],
        "lead_id": str(lead),
        "contributor_ids": [str(c) for c in (who(x) for x in p.contributors) if c],
        "tasks": [
            {
                "title": t.title,
                "owner_id": str(o),
                "due_on": t.due_on.isoformat(),
                "definition_of_done": t.definition_of_done,
                "effort_size": t.effort_size,
            }
            for t, o in zip(p.tasks[:8], owners, strict=False)
        ],
        "starts_on": p.starts_on.isoformat(),
        "review_on": p.review_on.isoformat(),
        "ends_on": p.ends_on.isoformat(),
        "metrics": [m.model_dump() for m in p.metrics[:3]],
    }
    if body["objective_id"] is None:
        if not p.new_objective_title:
            log.info("strategy.dropped", title=p.title, reason="no objective")
            return None
        body["new_objective"] = {"title": p.new_objective_title}
    for m in (body["benefit"], body["cost"]):
        if m.get("currency"):
            m["currency"] = str(m["currency"]).upper()[:3]
    try:
        return StrategyProposal.model_validate(body).model_dump(mode="json")
    except ValidationError as e:
        log.info("strategy.dropped", title=p.title, reason=str(e.errors()[0]))
        return None


async def _staff(conn: asyncpg.Connection) -> dict[str, UUID]:
    m: dict[str, UUID] = {}
    for r in await conn.fetch(
        "select id, full_name from core.users where status = 'active' and role <> 'founder'"
    ):
        m[r["full_name"].lower()] = r["id"]
        m.setdefault(r["full_name"].split()[0].lower(), r["id"])
    return m


async def _setting(conn: asyncpg.Connection, key: str, default: Any) -> Any:
    v = await conn.fetchval("select value from core.settings where key = $1", key)
    return default if v is None else v


async def run_review(
    day: date,
    objective_id: UUID | None = None,
    category: str | None = None,
    idea: str | None = None,
    hypothesis_id: UUID | None = None,
) -> str:
    """One strategy run. Writes drafts and tells Bimad; returns a short note."""
    async with db.connection() as conn:
        if not await _setting(conn, "strategy_enabled", True):
            return "strategy reviews are switched off"
        limit = 1 if idea else int(await _setting(conn, "strategy_max_proposals", 3))
        facts, refs = await evidence_pack(conn, day)
        # What the review is about: the idea, or the objectives and Bimad's own inputs.
        subject = idea or " ".join(
            [o["title"] for o in facts["objectives"]]
            + [
                c["title"]
                for c in facts["company_context_and_bimad_inputs"]
                if c["kind"] == "strategic_input"
            ][:10]
        )
        facts["older_records_on_the_subject"] = await _same_subject(conn, subject, refs["records"])
        memory = await recall.for_strategy(conn, day)
        if memory:
            facts |= memory.facts
    if not facts["people"]:
        return "no staff yet"
    if not facts["objectives"] and not idea:
        note = "No active objectives yet: add objectives before asking for strategies."
        await _tell_founder(note)
        return note

    if idea:
        task = (
            "Bimad wants this idea tested:\n" + idea.strip() + "\n\nReturn exactly 1 proposal. "
            "If the evidence supports the idea, build it into a full strategy. If it does not, "
            "list the contradicted assumptions as challenges and propose the better alternative "
            "instead. Say which in rank_reason."
        )
    else:
        focus = []
        if objective_id:
            ref = next((k for k, v in refs["objectives"].items() if v == objective_id), None)
            if ref:
                focus.append(f"Focus on objective {ref}.")
        if category:
            focus.append(f"Focus on the category {category}.")
        task = (
            f"Propose at most {limit} strategies, best first. Fewer is fine when the evidence "
            "is thin. Do not repeat an active initiative. " + " ".join(focus)
        )
    prompt = (
        task + "\n\nEvidence pack as JSON:\n" + json.dumps(facts, default=str, ensure_ascii=False)
    )

    try:
        res = await gateway.run(
            CAPABILITY,
            SYSTEM + recall.RULES if memory else SYSTEM,
            prompt,
            AIStrategies,
            max_tokens=24000,
        )
    except gateway.AIRefused as e:
        note = f"Strategy review did not run: {e}"
        await _tell_founder(note)
        return note
    out: AIStrategies = res.parsed

    made = 0
    async with db.transaction() as conn:
        staff = await _staff(conn)
        for p in out.proposals[:limit]:
            body = to_body(p, refs, staff)
            if body is None:
                continue
            draft_id = await conn.fetchval(
                """insert into ai.drafts (capability_key, risk, review_window, title, body,
                       rationale, read_corrections)
                   values ($1, 'high', 1, $2, $3, $4, $5) returning id""",
                CAPABILITY,
                ("Idea tested: " if idea else "Strategy: ") + p.title[:180],
                body,
                _cut(p.rank_reason + (f" Evidence gaps: {out.note}" if out.note else ""), 1500),
                memory.corrections if memory else [],
            )
            made += 1
            if hypothesis_id:
                await conn.execute(
                    "update work.hypotheses set draft_id = $2 where id = $1",
                    hypothesis_id,
                    draft_id,
                )
    dropped = min(len(out.proposals), limit) - made
    note = (
        f"{made} strategy proposal(s) are waiting in your queue"
        + (f"; {dropped} dropped for failing the rules" if dropped else "")
        + "."
    )
    await _tell_founder(note)
    return note


async def _tell_founder(text: str) -> None:
    async with db.transaction() as conn:
        founder = await conn.fetchval(
            "select id from core.users where role = 'founder' and status = 'active' limit 1"
        )
        if founder:
            await conn.execute(
                """insert into core.notifications (recipient_id, kind, record_type, title)
                   values ($1, 'strategy.review', 'queue', $2)""",
                founder,
                text[:300],
            )


async def job(payload: dict[str, Any]) -> str:
    """Job handler for both the Saturday run and on-demand requests."""
    day = clock.now_wat().date()
    oid = payload.get("objective_id")
    return await run_review(
        day,
        objective_id=UUID(str(oid)) if oid else None,
        category=payload.get("category"),
        idea=payload.get("idea"),
        hypothesis_id=UUID(hid) if (hid := payload.get("hypothesis_id")) else None,
    )
