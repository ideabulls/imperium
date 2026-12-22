"""What Imperium learned this week, and seven measures of whether it improves.

Every figure is counted from the records with SQL; no AI is used, so nothing in
the report can be invented. A measure without enough records says "Insufficient
Evidence" and shows no figure. There is no overall score, on purpose."""

from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

import asyncpg

from app.core import clock, db
from app.modules.dailylog.engine import is_nothing
from app.modules.learning import memory, recall

ROLLING_DAYS = 30
MIN_COMPARABLE = 5
MIN_FINISHED = 10

MISTAKE = {
    "wrong_fact": "wrong fact",
    "outdated_fact": "outdated fact",
    "wrong_person": "wrong person or area",
    "wrong_priority": "wrong priority or timing",
    "not_useful": "not useful",
    "wording": "wording only",
}
SHARE = {"none": "none of it", "partly": "part of it", "mainly": "most of it"}

Line = dict[str, Any]


def week_start_of(d: date) -> date:
    """The Saturday that starts the learning week holding this day."""
    return d - timedelta(days=(d.weekday() - 5) % 7)


def last_full_week(today: date) -> date:
    return week_start_of(today) - timedelta(days=7)


def _midnight(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=clock.WAT)


def _cut(s: Any, n: int = 400) -> str:
    t = " ".join(str(s or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _line(text: str, detail: str | None = None, href: str | None = None, **extra: Any) -> Line:
    return {"text": text, "detail": detail or None, "href": href, **extra}


def _uuids(values: Any) -> list[UUID]:
    out = []
    for v in values or []:
        try:
            out.append(UUID(str(v)))
        except ValueError:
            continue
    return out


# The nine sections --------------------------------------------------------------


async def _approved(conn: asyncpg.Connection, a: datetime, b: datetime) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await conn.fetch(
        """select u.id, u.kind, u.title, u.body, u.what_happened, u.do_next_time,
                  case when exists (select 1 from knowledge.gaps g where g.unit_id = u.id)
                         then 'knowledge gap'
                       when u.source_post_id is not null then 'staff post'
                       else 'other' end as source
             from knowledge.units u
            where u.approved_at >= $1 and u.approved_at < $2
              and u.status in ('approved', 'retired')
            order by u.approved_at""",
        a,
        b,
    )
    return rows


async def _experiences(conn: asyncpg.Connection, a: datetime, b: datetime) -> list[Line]:
    posts = await conn.fetch(
        """select p.title, p.body, u.full_name from knowledge.hub_posts p
             join core.users u on u.id = p.author_id
            where p.kind = 'experience' and p.status <> 'archived'
              and p.created_at >= $1 and p.created_at < $2 order by p.created_at""",
        a,
        b,
    )
    logs = await conn.fetch(
        """select l.day, l.learned, u.full_name from work.daily_logs l
             join core.users u on u.id = l.user_id
            where l.submitted_at >= $1 and l.submitted_at < $2 order by l.day, u.full_name""",
        a,
        b,
    )
    return [
        _line(f"{p['full_name']}: {p['title']}", _cut(p["body"]), "/context") for p in posts
    ] + [
        _line(
            f"{x['full_name']} learned: {_cut(x['learned'], 200)}",
            f"Daily Log, {x['day']:%d %b}",
            "/logs",
        )
        for x in logs
        if not is_nothing(x["learned"])
    ]


def _main_text(body: dict[str, Any] | None) -> str:
    b = body or {}
    return _cut(b.get("answer") or b.get("text") or b.get("title") or b.get("question"))


def change_of(d: asyncpg.Record) -> str:
    """The old and new text, or the fields that changed in a strategy."""
    old, new = d["body"] or {}, d["edited_body"]
    if new is None:
        return f"Imperium wrote: {_main_text(old) or d['title']}"
    if _main_text(old) != _main_text(new):
        return f"Imperium wrote: {_main_text(old)}\nYou changed it to: {_main_text(new)}"
    fields = [k.replace("_", " ") for k in new if new[k] != old.get(k)]
    return f"Imperium wrote: {_main_text(old)}\nYou changed: {', '.join(fields)}"


_CORRECTIONS = """
select d.id, d.title, d.capability_key, d.status::text as status, d.body, d.edited_body,
       d.mistake_type, d.repeats_mistake, coalesce(d.reject_reason, d.correction_note) as reason,
       u.full_name
  from ai.drafts d left join core.users u on u.id = d.subject_user_id
 where d.status in ('edited_approved', 'rejected') and d.decided_at >= $1 and d.decided_at < $2
 order by d.decided_at"""


def _correction(d: asyncpg.Record) -> Line:
    done = "Rejected" if d["status"] == "rejected" else "Edited"
    who = f" for {d['full_name']}" if d["full_name"] else ""
    kind = MISTAKE.get(d["mistake_type"] or "", "type of mistake not recorded")
    why = f". {d['reason']}" if d["reason"] else ""
    return _line(f"{done}: {d['title']}{who} ({kind}){why}", change_of(d))


async def _knowledge_used(conn: asyncpg.Connection, a: datetime, b: datetime) -> list[Line]:
    reused = await conn.fetch(
        """select question, answer from knowledge.questions
            where mode = 'library' and answered_at >= $1 and answered_at < $2
            order by answered_at""",
        a,
        b,
    )
    out = [
        _line(f"Approved answer used again: {_cut(q['question'], 200)}", _cut(q["answer"]))
        for q in reused
    ]
    answers = await conn.fetch(
        """select body from ai.drafts where capability_key = 'ask.answer'
              and status in ('approved', 'edited_approved')
              and decided_at >= $1 and decided_at < $2 order by decided_at""",
        a,
        b,
    )
    strategies = await conn.fetch(
        """select id, number, title, evidence from work.initiatives
            where created_at >= $1 and created_at < $2 order by number""",
        a,
        b,
    )
    uses: list[tuple[str, str | None, list[UUID]]] = [
        (
            f"Answer to: {_cut(x['body'].get('question'), 200)}",
            None,
            _uuids(x["body"].get("used_ids")),
        )
        for x in answers
    ] + [
        (
            f"Strategy S-{s['number']}: {s['title']}",
            f"/strategy?id={s['id']}",
            _uuids(
                e.get("id")
                for e in s["evidence"]
                if e.get("record") in ("knowledge_unit", "decision")
            ),
        )
        for s in strategies
    ]
    proposals = await conn.fetch(
        """select d.title, d.body, d.edited_body, d.used_ids, u.full_name
             from ai.drafts d left join core.users u on u.id = d.subject_user_id
            where d.used_ids <> '{}' and d.status in ('approved', 'edited_approved')
              and d.decided_at >= $1 and d.decided_at < $2 order by d.decided_at""",
        a,
        b,
    )
    uses += [
        (
            f"{p['title']} for {p['full_name']}: "
            + _cut(_main_text(p["edited_body"] or p["body"]), 200),
            None,
            list(p["used_ids"]),
        )
        for p in proposals
    ]
    every = list({i for _, _, ids in uses for i in ids})
    titles = {
        r["id"]: r["title"]
        for r in await conn.fetch(
            """select id, title from knowledge.units where id = any($1::uuid[])
               union all select id, 'Decision: ' || title from work.decisions
                where id = any($1::uuid[])
               union all select id, 'Shared: ' || title from knowledge.hub_posts
                where id = any($1::uuid[])""",
            every,
        )
    }
    for text, href, ids in uses:
        known = [titles[i] for i in ids if i in titles]
        if known:
            out.append(_line(text, "Used: " + "; ".join(known), href))
    return out


async def _open_gaps(conn: asyncpg.Connection, b: datetime) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await conn.fetch(
        """select id, question, created_at from knowledge.gaps
            where created_at < $1 and (closed_at is null or closed_at >= $1)
            order by created_at""",
        b,
    )
    return rows


# The seven measures ---------------------------------------------------------------


def _measure(
    value: str, detail: str, number: float | None, records: list[Line], need: str | None = None
) -> dict[str, Any]:
    """`need` says what is missing; the measure is then Insufficient Evidence."""
    return {
        "status": "insufficient" if need else "ok",
        "value": "Insufficient Evidence" if need else value,
        "number": None if need else number,
        "need": need,
        "detail": detail,
        "records": records,
    }


def _tally(values: list[str]) -> str:
    return ", ".join(f"{values.count(v)} {v}" for v in dict.fromkeys(values))


async def _growth(
    conn: asyncpg.Connection, a: datetime, b: datetime, units: list[asyncpg.Record]
) -> dict[str, Any]:
    retired = await conn.fetch(
        """select u.title from audit.events e join knowledge.units u on u.id = e.record_id
            where e.action = 'knowledge.retire' and e.occurred_at >= $1 and e.occurred_at < $2""",
        a,
        b,
    )
    net = len(units) - len(retired)
    detail = f"{len(units)} approved, {len(retired)} retired"
    if units:
        detail += f". By type: {_tally([u['kind'] for u in units])}"
        detail += f". From: {_tally([u['source'] for u in units])}"
    return _measure(
        f"{net:+d}" if net else "0",
        detail,
        net,
        [_line(f"Approved: {u['title']} ({u['kind']})", _cut(u["body"]), "/brain") for u in units]
        + [_line(f"Retired: {r['title']}", None, "/brain") for r in retired],
    )


async def _coverage(
    conn: asyncpg.Connection,
    a: datetime,
    b: datetime,
    gaps: list[asyncpg.Record],
    check: tuple[int, int, list[Line]] | None,
) -> dict[str, Any]:
    """`check` is this week's search check, or None for a week it did not cover."""
    g = await conn.fetchrow(
        """select count(*) filter (where created_at >= $1 and created_at < $2) as opened,
                  count(*) filter (where status = 'filled' and closed_at >= $1
                                     and closed_at < $2) as filled,
                  percentile_cont(0.5) within group (
                    order by extract(epoch from closed_at - created_at) / 86400)
                    filter (where status = 'filled' and closed_at < $2) as days
             from knowledge.gaps""",
        a,
        b,
    )
    detail = f"Gaps: {g['opened']} opened, {g['filled']} filled, {len(gaps)} still open"
    if g["days"] is not None:
        detail += f". Typical time to fill: {g['days']:.0f} days"
    found, asked, questions = check or (0, 0, [])
    if check is None:
        need = "The search check did not run for this week"
    elif asked < memory.SIZES["fact"]:
        need = f"{asked} of {memory.SIZES['fact']} test facts approved so far"
    else:
        need = None
    return _measure(
        f"{found} of {asked}",
        f"Test facts Imperium knows now. {detail}" if not need else detail,
        round(100 * found / asked, 1) if asked else None,
        [_line(q["question"], q["state"], "/brain?tab=test") for q in questions]
        + [
            _line(
                f"Gap: {_cut(x['question'], 200)}",
                f"Open since {x['created_at'].astimezone(clock.WAT):%d %b %Y}",
                "/brain",
            )
            for x in gaps
        ],
        need=need,
    )


MARKS = {
    "correct": "correct",
    "incorrect": "incorrect",
    "unsupported": "unsupported",
    "outdated": "outdated",
    "retrieval_failure": "record not found",
    "coverage_gap": "nobody shared it",
    "useful": "useful",
    "partly_useful": "partly useful",
    "not_useful": "not useful",
}


async def _accuracy(conn: asyncpg.Connection, b: datetime) -> dict[str, Any]:
    """The facts of the newest full run, once Bimad has marked every one."""
    rows = [r for r in await memory.last_run(conn, b) if r["kind"] == "fact"]
    if not rows:
        return _measure("", "", None, [], need="No full memory test yet")
    label = rows[0]["run_label"]
    when = f"{rows[0]['run_started_at'].astimezone(clock.WAT):%d %b %Y}"
    n, marked = len(rows), sum(r["mark"] is not None for r in rows)
    good = sum(r["mark"] == "correct" for r in rows)
    detail = f"{label} test, {when}"
    if marked == n:
        detail += f": {_tally([MARKS[r['mark']] for r in rows])}"
        first = await memory.first_questions(conn)
        new = [r for r in rows if r["question_id"] not in first]
        if new:
            fresh = sum(r["mark"] == "correct" for r in new)
            detail += (
                f". First questions: {good - fresh} of {n - len(new)}, "
                f"replacements: {fresh} of {len(new)}"
            )
    return _measure(
        f"{good} of {n}",
        detail,
        round(100 * good / n, 1),
        [
            _line(
                f"{r['question']}: {MARKS[r['mark']] if r['mark'] else 'not marked yet'}",
                f"Expected: {r['expected_answer']}\n"
                f"Imperium: {_cut(r['answer']) or 'did not know'}\n"
                f"Known from: {r['record_title'] or 'nowhere'}",
                "/brain?tab=test",
            )
            for r in rows
        ],
        need=None if marked == n else f"{marked} of {n} answers marked so far",
    )


async def _advice(conn: asyncpg.Connection, b: datetime) -> dict[str, Any]:
    """How useful Bimad found the advice on real problems in the newest full run."""
    rows = [r for r in await memory.last_run(conn, b) if r["kind"] == "problem"]
    if not rows:
        return _measure("", "", None, [], need="No full memory test yet")
    n, marked = len(rows), sum(r["mark"] is not None for r in rows)
    good = sum(r["mark"] == "useful" for r in rows)
    when = f"{rows[0]['run_started_at'].astimezone(clock.WAT):%d %b %Y}"
    detail = f"{rows[0]['run_label']} test, {when}"
    if marked == n:
        detail += f": {_tally([MARKS[r['mark']] for r in rows])}. Marked by Bimad"
    return _measure(
        f"{good} of {n} useful",
        detail,
        round(100 * good / n, 1),
        [
            _line(
                f"{r['question']}: {MARKS[r['mark']] if r['mark'] else 'not marked yet'}",
                _cut(r["answer"]),
                "/brain?tab=test",
            )
            for r in rows
        ],
        need=None if marked == n else f"{marked} of {n} answers marked so far",
    )


async def _corrections(conn: asyncpg.Connection, b: datetime) -> dict[str, Any]:
    """A comparable situation: a draft of the same kind for the same person as one
    Bimad corrected before. It is a repeat only when Bimad marks it as one."""
    rows = await conn.fetch(
        """select d.id, d.title, d.capability_key, d.status::text as status, d.body,
                  d.edited_body, d.mistake_type, d.repeats_mistake,
                  exists (select 1 from ai.drafts p
                           where p.id = any(d.read_corrections)
                             and p.capability_key = d.capability_key
                             and p.subject_user_id is not distinct from d.subject_user_id
                             and p.mistake_type <> 'wording') as had_read,
                  coalesce(d.reject_reason, d.correction_note) as reason, u.full_name
             from ai.drafts d left join core.users u on u.id = d.subject_user_id
            where d.status in ('approved', 'edited_approved', 'rejected')
              and d.decided_at >= $1 and d.decided_at < $2
              and ((d.repeats_mistake and d.mistake_type <> 'wording') or exists (
                select 1 from ai.drafts p
                 where p.capability_key = d.capability_key
                   and p.subject_user_id is not distinct from d.subject_user_id
                   and p.mistake_type <> 'wording' and p.decided_at < d.created_at))
            order by d.decided_at""",
        b - timedelta(days=ROLLING_DAYS),
        b,
    )
    repeats = [r for r in rows if r["repeats_mistake"] and r["mistake_type"] != "wording"]
    n = len(rows)
    good = n - len(repeats)
    begins = await recall.start_date(conn)
    if _midnight(begins) >= b:
        reading = f"Imperium starts reading past corrections on {begins:%d %b %Y}."
    else:
        read = [r for r in rows if r["had_read"]]
        again = sum(r in repeats for r in read)
        reading = (
            f"In {len(read)} of them Imperium had read the earlier correction, "
            f"and {again} of those repeated it."
        )
    return _measure(
        f"{good} of {n}",
        f"{n} comparable situations in {ROLLING_DAYS} days, {len(repeats)} repeated a mistake. "
        + reading,
        round(100 * good / n, 1) if n else None,
        [_correction(r) for r in repeats],
        need=f"{n} of {MIN_COMPARABLE} comparable situations so far"
        if n < MIN_COMPARABLE
        else None,
    )


async def _decisions(conn: asyncpg.Connection, b: datetime) -> dict[str, Any]:
    """Finished recommendations. A strategy counts once, when it closes; its
    tasks do not count again. "Too early" waits until Bimad settles it."""
    a = b - timedelta(days=ROLLING_DAYS)
    tasks = await conn.fetch(
        """select t.id, t.number, t.title, t.state::text as state, t.helped
             from work.tasks t
            where t.source_draft_id is not null and t.initiative_id is null
              and ((t.state = 'verified' and t.helped in ('yes', 'no')
                    and t.verified_at >= $1 and t.verified_at < $2)
                or (t.state = 'cancelled' and exists (select 1 from work.task_events e
                      where e.task_id = t.id and e.kind = 'cancel'
                        and e.created_at >= $1 and e.created_at < $2)))
            order by t.number""",
        a,
        b,
    )
    strategies = await conn.fetch(
        """select id, number, title, status from work.initiatives
            where closed_at >= $1 and closed_at < $2 order by number""",
        a,
        b,
    )
    verdict = {"yes": "helped", "no": "did not help", None: "cancelled"}
    records = [
        _line(f"#{t['number']} {t['title']}: {verdict[t['helped']]}", None, f"/tasks/{t['id']}")
        for t in tasks
    ] + [
        _line(f"S-{s['number']} {s['title']}: {s['status']}", None, f"/strategy?id={s['id']}")
        for s in strategies
    ]
    good = sum(t["helped"] == "yes" for t in tasks) + sum(
        s["status"] == "succeeded" for s in strategies
    )
    n = len(records)
    return _measure(
        f"{good} of {n}",
        f"{good} useful out of {n} finished recommendations in {ROLLING_DAYS} days",
        round(100 * good / n, 1) if n else None,
        records,
        need=f"{n} of {MIN_FINISHED} finished recommendations so far" if n < MIN_FINISHED else None,
    )


def _money(amount: Any, currency: str | None) -> str:
    return f"{currency} {amount:,.0f}" if amount is not None else "not recorded"


async def _impact(conn: asyncpg.Connection, b: datetime) -> dict[str, Any]:
    """Observed, estimated and plausibly due stay side by side and are never
    added together, and neither are different currencies."""
    rows = await conn.fetch(
        """select i.id, i.number, i.title, i.benefit_amount, i.benefit_currency,
                  i.actual_benefit_amount, i.actual_benefit_currency, i.actual_benefit_evidence,
                  i.imperium_share,
                  (select string_agg(k.title || ' '
                            || coalesce(trim_scale(k.start_value)::text, '?') || ' to '
                            || coalesce(trim_scale(k.current_value)::text, '?'), '; '
                            order by k.sort_order)
                     from work.key_results k where k.initiative_id = i.id) as observed
             from work.initiatives i where i.closed_at < $1 order by i.closed_at desc""",
        b,
    )
    actual = [r for r in rows if r["actual_benefit_amount"] is not None]
    records = [
        _line(
            f"S-{r['number']} {r['title']}: actual "
            f"{_money(r['actual_benefit_amount'], r['actual_benefit_currency'])}",
            f"Observed: {r['observed'] or 'no measure'}\n"
            f"Estimated: {_money(r['benefit_amount'], r['benefit_currency'])}\n"
            f"Due to Imperium: {SHARE.get(r['imperium_share'] or '', 'not recorded')}\n"
            f"Shown by: {r['actual_benefit_evidence'] or 'nothing recorded'}",
            f"/strategy?id={r['id']}",
        )
        for r in rows
    ]
    credited = sum(r["imperium_share"] in ("partly", "mainly") for r in actual)
    return _measure(
        f"{len(actual)} with an actual figure",
        f"{len(rows)} closed strategies, {credited} of the figures due partly or mainly to "
        "Imperium. Each figure is listed on its own and never added up.",
        len(actual),
        records,
        need=None if actual else "No closed strategy with an actual figure yet",
    )


# Building the report ------------------------------------------------------------


async def _agreement(conn: asyncpg.Connection, a: datetime, b: datetime) -> dict[str, int]:
    r = await conn.fetchrow(
        """select count(*) filter (where status = 'approved')::int as unchanged,
                  count(*) filter (where status = 'edited_approved')::int as edited,
                  count(*) filter (where status = 'rejected')::int as rejected
             from ai.drafts where decided_at >= $1 and decided_at < $2""",
        a,
        b,
    )
    return dict(r)


async def build(conn: asyncpg.Connection, start: date) -> None:
    """Count one week, Saturday to Friday, and store it. Safe to run again."""
    end = start + timedelta(days=7)
    a, b = _midnight(start), _midnight(end)
    units = await _approved(conn, a, b)
    corrections = await conn.fetch(_CORRECTIONS, a, b)
    gaps = await _open_gaps(conn, b)
    filled = await conn.fetch(
        """select g.question, u.title from knowledge.gaps g
             left join knowledge.units u on u.id = g.unit_id
            where g.status = 'filled' and g.closed_at >= $1 and g.closed_at < $2
            order by g.closed_at""",
        a,
        b,
    )
    asked = {
        r["question"]
        for r in await conn.fetch(
            "select question from work.followups where status in ('pending', 'asked')"
        )
    }
    # The search check sees the records as they are now, so an older week keeps the
    # result it already has.
    check = None
    if start >= last_full_week(clock.now_wat().date()):
        check = await memory.coverage(conn)
    missing = [q for q in check[2] if not q["found"]] if check else []
    wanted = [_cut(g["question"], 500) for g in gaps]
    wanted += [q["question"] for q in missing]
    ask = [q for q in dict.fromkeys(wanted) if q not in asked][:5]
    sections: list[tuple[str, str, list[Line]]] = [
        (
            "facts",
            "New verified facts",
            [
                _line(f"{u['title']} ({u['kind']})", _cut(u["body"]), "/brain")
                for u in units
                if u["kind"] != "lesson"
            ],
        ),
        ("experiences", "New employee experiences", await _experiences(conn, a, b)),
        (
            "lessons",
            "New lessons learned",
            [
                _line(u["title"], _cut(u["do_next_time"] or u["body"]), "/brain")
                for u in units
                if u["kind"] == "lesson"
            ],
        ),
        (
            "gaps_filled",
            "Knowledge gaps resolved",
            [
                _line(
                    _cut(g["question"], 200),
                    f"Filled by: {g['title']}" if g["title"] else "Closed without a linked item",
                    "/brain",
                )
                for g in filled
            ],
        ),
        ("corrections", "Your corrections", [_correction(d) for d in corrections]),
        ("used", "Previous knowledge used", await _knowledge_used(conn, a, b)),
        (
            "repeats",
            "Repeated mistakes",
            [_correction(d) for d in corrections if d["repeats_mistake"]],
        ),
        (
            "gaps_open",
            "Remaining knowledge gaps",
            [
                _line(
                    _cut(g["question"], 200),
                    f"Open since {g['created_at'].astimezone(clock.WAT):%d %b %Y}",
                    "/brain",
                )
                for g in gaps[:10]
            ]
            + [
                _line(f"Test fact: {q['question']}", q["state"], "/brain?tab=test") for q in missing
            ],
        ),
        ("ask", "Questions to ask next week", [_line(q) for q in ask]),
    ]
    measures = {
        "growth": await _growth(conn, a, b, units),
        "coverage": await _coverage(conn, a, b, gaps, check),
        "accuracy": await _accuracy(conn, b),
        "advice": await _advice(conn, b),
        "corrections": await _corrections(conn, b),
        "decisions": await _decisions(conn, b),
        "impact": await _impact(conn, b),
    }
    if check is None:
        old = await conn.fetchval(
            "select measures -> 'coverage' from work.learning_reports where week_start = $1", start
        )
        measures["coverage"] = old or measures["coverage"]
    await conn.execute(
        """insert into work.learning_reports
               (week_start, sections, measures, agreement, partial, generated_at)
           values ($1, $2, $3, $4, $5, now())
           on conflict (week_start) do update set sections = excluded.sections,
               measures = excluded.measures, agreement = excluded.agreement,
               partial = excluded.partial, generated_at = now()""",
        start,
        [{"key": k, "title": t, "items": items} for k, t, items in sections],
        measures,
        await _agreement(conn, a, b),
        clock.now_wat() < b,
    )


async def job(day: date) -> str:
    """Saturday 07:30: the week that ended last night."""
    start = last_full_week(day)
    async with db.transaction() as conn:
        await build(conn, start)
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, title)
               select id, 'report.learning', 'learning_report',
                      'What Imperium learned this week is ready'
                 from core.users where role = 'founder' and status = 'active'""",
        )
    return f"learning report {start}"
