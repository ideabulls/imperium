"""Strategy-to-execution: turning an approved strategy into an initiative,
its key results, its tasks and a Decision Log entry, in one transaction."""

from typing import Any
from uuid import UUID

import asyncpg
from pydantic import ValidationError

from app.core import clock
from app.core.errors import ApiError
from app.modules.objectives.router import quarter_of
from app.modules.strategy.schemas import StrategyProposal

CATEGORY_LABEL = {
    "new_business": "New business strategy",
    "growth_opportunity": "Growth opportunity",
    "operational_improvement": "Operational improvement",
    "revenue_improvement": "Revenue improvement",
    "cost_reduction": "Cost reduction",
    "customer_acquisition": "Customer acquisition",
    "strategic_partnership": "Strategic partnership",
    "corrective_action": "Corrective action",
}


def parse(body: dict[str, Any]) -> StrategyProposal:
    try:
        return StrategyProposal.model_validate(body)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        raise ApiError(
            422, "invalid_strategy", f"Strategy cannot be approved: {where} {first['msg']}"
        ) from e


async def _active_staff(conn: asyncpg.Connection, ids: list[UUID]) -> None:
    ids = list(dict.fromkeys(ids))
    n = await conn.fetchval(
        """select count(*) from core.users
            where id = any($1::uuid[]) and status = 'active' and role <> 'founder'""",
        ids,
    )
    if n != len(ids):
        raise ApiError(
            422, "invalid_owner", "Lead, contributors and task owners must be active staff"
        )


async def apply_strategy(
    conn: asyncpg.Connection, draft_id: UUID, body: dict[str, Any], by: UUID
) -> UUID:
    """Create everything an approved strategy needs. Returns the initiative id."""
    p = parse(body)
    await _active_staff(conn, [p.lead_id, *p.contributor_ids, *[t.owner_id for t in p.tasks]])
    today = clock.now_wat().date()

    if p.objective_id:
        ok = await conn.fetchval(
            "select 1 from work.objectives where id = $1 and status = 'active'", p.objective_id
        )
        if not ok:
            raise ApiError(422, "invalid_objective", "The strategy's objective is not active")
        objective_id = p.objective_id
    else:
        assert p.new_objective is not None
        objective_id = await conn.fetchval(
            """insert into work.objectives (quarter, title, description, owner_id, created_by)
               values ($1, $2, 'Created with an approved strategy', $3, $4) returning id""",
            quarter_of(p.starts_on),
            p.new_objective.title.strip(),
            p.lead_id,
            by,
        )

    challenge_note = "; ".join(f"{c.assumption} (evidence: {c.evidence})" for c in p.challenges)
    decision_id = await conn.fetchval(
        """insert into work.decisions (title, decision, reason, decided_on, status, objective_id,
               revisit_on, confirmed_by, confirmed_at, created_by)
           values ($1, $2, $3, $4, 'active', $5, $6, $7, now(), $7) returning id""",
        f"Strategy approved: {p.title}"[:200],
        f"Run '{p.title}' from {p.starts_on} to {p.ends_on}, led by the named lead."
        + (f" Approved despite challenges: {challenge_note}" if challenge_note else ""),
        p.justification,
        today,
        objective_id,
        p.review_on,
        by,
    )

    ini = await conn.fetchrow(
        """insert into work.initiatives (title, category, objective_id, lead_id, contributor_ids,
               justification, benefit_amount, benefit_currency, benefit_basis, cost_amount,
               cost_currency, cost_staff_days, cost_basis, risks, assumptions, challenges,
               evidence, starts_on, review_on, ends_on, source_draft_id, decision_id, created_by)
           values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17,
                   $18, $19, $20, $21, $22, $23)
           returning id, number""",
        p.title.strip(),
        p.category,
        objective_id,
        p.lead_id,
        p.contributor_ids,
        p.justification,
        p.benefit.amount,
        p.benefit.currency,
        p.benefit.basis,
        p.cost.amount,
        p.cost.currency,
        p.cost.staff_days,
        p.cost.basis,
        [r.model_dump() for r in p.risks],
        p.assumptions,
        [c.model_dump() for c in p.challenges],
        [e.model_dump() for e in p.evidence],
        p.starts_on,
        p.review_on,
        p.ends_on,
        draft_id,
        decision_id,
        by,
    )
    iid: UUID = ini["id"]
    number = ini["number"]
    await conn.execute(
        "update work.decisions set initiative_id = $2 where id = $1", decision_id, iid
    )

    for i, m in enumerate(p.metrics):
        await conn.execute(
            """insert into work.key_results (objective_id, title, start_value, current_value,
                   target_value, unit, sort_order, initiative_id, updated_by)
               values ($1, $2, $3, $3, $4, $5, $6, $7, $8)""",
            objective_id,
            m.title.strip(),
            m.baseline,
            m.target,
            m.unit,
            100 + i,
            iid,
            by,
        )

    hours = await conn.fetchval(
        "select (value #>> '{}')::numeric from core.settings where key = 'task_ack_working_hours'"
    )
    for t in p.tasks:
        ack_due = await conn.fetchval(
            "select core.add_working_hours(now(), $1, $2)", hours or 2, t.owner_id
        )
        r = await conn.fetchrow(
            """insert into work.tasks (title, description, definition_of_done, owner_id,
                   effort_size, due_on, original_due_on, state, assigned_at, ack_due_at,
                   created_by, source, objective_id, initiative_id, source_draft_id)
               values ($1, $2, $3, $4, $5::work.effort_size, $6, $6, 'assigned', now(), $7, $8,
                       'ai', $9, $10, $11)
               returning id, number""",
            t.title.strip(),
            f"Part of strategy S-{number}: {p.title}",
            t.definition_of_done,
            t.owner_id,
            t.effort_size,
            t.due_on,
            ack_due,
            by,
            objective_id,
            iid,
            draft_id,
        )
        await conn.execute(
            """insert into work.task_events (task_id, actor_id, kind, to_state, note)
               values ($1, $2, 'created', 'assigned', $3)""",
            r["id"],
            by,
            f"From approved strategy S-{number}",
        )
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
               values ($1, 'task.assigned', 'task', $2, $3)""",
            t.owner_id,
            r["id"],
            f"New task #{r['number']} (strategy S-{number}): {t.title[:100]}",
        )

    for u in dict.fromkeys([p.lead_id, *p.contributor_ids]):
        await conn.execute(
            """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
               values ($1, 'strategy.assigned', 'initiative', $2, $3)""",
            u,
            iid,
            f"{'You lead' if u == p.lead_id else 'You are part of'} strategy S-{number}: "
            f"{p.title[:100]}",
        )
    return iid
