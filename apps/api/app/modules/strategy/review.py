"""The weekly review of running strategies (capability strategy.review), Saturday 07:45.

Health follows from the numbers by a fixed rule, so it can be shown to the lead. Claude
then says why, checks the assumptions the strategy was approved on, and advises Bimad to
continue, adjust or stop. Only Bimad reads that; a corrective task waits in the queue."""

import json
from datetime import date
from typing import Any, Literal
from uuid import UUID

import asyncpg
import structlog
from pydantic import BaseModel, Field

from app.ai import gateway
from app.core import clock, db
from app.modules.strategy import history
from app.modules.strategy.engine import _setting, _staff, evidence_pack
from app.modules.strategy.history import cut
from app.modules.strategy.note import _with_ref, clean_ref, sources
from app.modules.strategy.questions import quotes_private

log = structlog.get_logger()

CAPABILITY = "strategy.review"


class AICheck(BaseModel):
    assumption: str
    now: Literal["holds", "doubtful", "wrong"]
    why: str


class AITask(BaseModel):
    person: str = Field(description="Full name from the people list")
    title: str = Field(description="One concrete corrective task, at most 150 characters")
    due_on: str = Field(description="YYYY-MM-DD")
    why: str


class AIReview(BaseModel):
    ref: str = Field(description="The strategy's ref, e.g. S-3")
    summary: str = Field(description="What is really happening and why, 2 to 4 sentences")
    advice: Literal["continue", "adjust", "stop"]
    assumptions: list[AICheck] = Field(description="Only assumptions the records say something on")
    refs: list[str] = Field(description="Refs of the records this rests on")
    task: AITask | None = Field(description="Only when one task would clearly help, else null")


class AIReviews(BaseModel):
    reviews: list[AIReview]


SYSTEM = """You review the running strategies of Afroshine, a Nigerian company of under 10 staff,
for its founder Bimad, once a week. Return one review per strategy in strategies_to_review.

- Compare the success measures with where they should be by now, and look in check-ins, Daily Logs,
  meetings, tasks and shared posts for the reason behind the numbers. health was set by a rule from
  the numbers: explain it, or say what it misses.
- Check the assumptions the strategy was approved on. Say which ones the records now contradict.
- A measure nobody updates is unknown, not zero. Say so.
- continue: it works or it is too early to tell. adjust: the goal is right, the way is not. stop:
  the evidence speaks against the idea itself. Do not keep a strategy alive because work went in.
- Suggest a task only if it would change the outcome and no open task covers it. The person will
  read its title, so put nothing in it from a Daily Log, a check-in or a private post of others.

Records are what people reported, not proven facts. Use only what is given, give the refs, and
never invent names, figures or dates. No judgement of anyone's character. Do not write refs in the
text."""


def health(i: dict[str, Any], day: date) -> tuple[str, list[str]]:
    """The rule: how far the measures are compared with how much of the time has passed."""
    span = (i["ends_on"] - i["starts_on"]).days or 1
    passed = round(min(max((day - i["starts_on"]).days / span, 0), 1), 4)
    done = []
    for m in i["measures"]:
        way = (m["target"] or 0) - m["start"]
        if m["now"] is not None and way:
            done.append(min(max((m["now"] - m["start"]) / way, 0), 1))
    reasons = []
    level = 0
    if done:
        share = round(sum(done) / len(done), 4)
        reasons.append(f"{share:.0%} of the way to the targets after {passed:.0%} of the time")
        # In the first quarter of the time results are not due yet.
        if passed >= 0.25 and share < round(0.75 * passed, 4):
            level = 2 if passed >= 0.5 and share < 0.4 * passed else 1
    elif passed >= 0.25:
        reasons.append(f"No measure was updated after {passed:.0%} of the time")
        level = 1
    if i["overdue_tasks"]:
        n = i["overdue_tasks"]
        reasons.append(f"{n} task{'s are' if n > 1 else ' is'} overdue")
        level = max(level, 1)
    if day > i["ends_on"]:
        reasons.append("The end date has passed")
        level = max(level, 1)
    return ("on_track", "at_risk", "failing")[level], reasons


async def _running(conn: asyncpg.Connection, day: date) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        """select i.id, i.number, i.title, i.lead_id, i.contributor_ids, i.starts_on, i.ends_on,
                  i.justification, i.assumptions, i.risks,
                  (select count(*) from work.tasks t where t.initiative_id = i.id and t.due_on < $1
                      and t.state not in ('done', 'verified', 'cancelled'))::int as overdue_tasks,
                  (select summary from work.initiative_reviews r where r.initiative_id = i.id
                      and r.day < $1 order by r.day desc limit 1) as last_review,
                  (select coalesce(json_agg(json_build_object('title', k.title, 'unit', k.unit,
                            'start', k.start_value,
                            -- unknown until someone reports a value (created with the strategy)
                            'now', case when k.updated_at > i.created_at then k.current_value end,
                            'target', k.target_value) order by k.sort_order), '[]')
                     from work.key_results k where k.initiative_id = i.id) as measures
             from work.initiatives i where i.status = 'active' order by i.number""",
        day,
    )
    return [dict(r) for r in rows]


async def run(day: date) -> str:
    async with db.transaction() as conn:
        if not await _setting(conn, "strategy_enabled", True):
            return "strategy is switched off"
        running = await _running(conn, day)
        if not running:
            return "no running strategies"
        for i in running:
            i["health"], i["reasons"] = health(i, day)
            await conn.execute(
                "update work.initiatives set health = $2 where id = $1", i["id"], i["health"]
            )
            await conn.execute(
                """insert into work.initiative_reviews (initiative_id, day, health, reasons)
                   values ($1, $2, $3, $4)
                   on conflict (initiative_id, day) do update set health = excluded.health,
                     reasons = excluded.reasons""",
                i["id"],
                day,
                i["health"],
                i["reasons"],
            )
    try:
        said, tasks = await _judge(day, running)
        note = f"{said} reviewed, {tasks} tasks proposed"
    except gateway.AIRefused as e:
        said, note = 0, f"by rule only: {e}"
    bad = [i for i in running if i["health"] != "on_track"]
    async with db.transaction() as conn:
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, title)
               select id, 'strategy.monitor', 'strategy', $1 from core.users
                where role = 'founder' and status = 'active'""",
            f"Weekly strategy review: {len(running)} running, {len(bad)} behind",
        )
    return note


async def _judge(day: date, running: list[dict[str, Any]]) -> tuple[int, int]:
    async with db.connection() as conn:
        facts, refs = await evidence_pack(conn, day)
        staff = await _staff(conn)
    records = refs["records"]
    by_ref = {f"S-{i['number']}": i for i in running}
    facts["strategies_to_review"] = [
        {
            "ref": ref,
            "title": i["title"],
            "why_it_was_approved": cut(i["justification"], 600),
            "starts_on": i["starts_on"],
            "ends_on": i["ends_on"],
            "measures": i["measures"],
            "health": i["health"],
            "health_because": i["reasons"],
            "assumptions": i["assumptions"],
            "risks": i["risks"],
            "last_review": i["last_review"],
        }
        for ref, i in by_ref.items()
    ]
    res = await gateway.run(
        CAPABILITY,
        SYSTEM + history.RULES,
        "The company as JSON:\n" + json.dumps(facts, default=str, ensure_ascii=False),
        AIReviews,
        max_tokens=16000,
    )
    known = sources(facts, records)
    private = list(_with_ref(facts))
    said = tasks = 0
    async with db.transaction() as conn:
        for r in res.parsed.reviews:
            i = by_ref.pop(clean_ref(r.ref), None)
            if i is None:
                continue
            used = {known[x]["id"]: known[x] for x in map(clean_ref, r.refs) if x in known}
            await conn.execute(
                """update work.initiative_reviews set summary = $3, advice = $4, assumptions = $5,
                          sources = $6 where initiative_id = $1 and day = $2""",
                i["id"],
                day,
                cut(r.summary, 2000),
                r.advice,
                [a.model_dump() for a in r.assumptions[:5]],
                list(used.values()),
            )
            said += 1
            if r.task and await _propose_task(conn, day, i, r.task, staff, private):
                tasks += 1
    return said, tasks


async def _propose_task(
    conn: asyncpg.Connection,
    day: date,
    i: dict[str, Any],
    t: AITask,
    staff: dict[str, UUID],
    facts: list[dict[str, Any]],
) -> bool:
    uid = staff.get(t.person.strip().lower())
    title = cut(t.title, 200)
    if uid is None or len(title) < 3:
        return False
    name = next((n for n, u in staff.items() if u == uid and " " in n), t.person)
    others = [f for f in facts if str(f.get("person", "")).lower() not in (name, t.person.lower())]
    if quotes_private(title, t.person, others):
        log.info("review.private_task_dropped", initiative=str(i["id"]))
        return False
    try:
        due = max(date.fromisoformat(t.due_on), day)
    except ValueError:
        return False
    # Last week's proposal for the same strategy, if Bimad never decided it, is out of date.
    await conn.execute(
        """delete from ai.drafts where status = 'draft' and capability_key = 'task.from_log'
             and body ->> 'source' = 'review' and body ->> 'initiative_id' = $1""",
        str(i["id"]),
    )
    await conn.execute(
        """insert into ai.drafts (capability_key, subject_user_id, risk, review_window, title,
               body, rationale)
           values ('task.from_log', $1, 'medium', 1, $2, $3, $4)""",
        uid,
        f"Corrective task for S-{i['number']}",
        {
            "user_id": str(uid),
            "title": title,
            "due_on": due.isoformat(),
            "source": "review",
            "initiative_id": str(i["id"]),
        },
        cut(t.why, 1000),
    )
    return True


async def job(payload: dict[str, Any]) -> str:
    return await run(clock.now_wat().date())
