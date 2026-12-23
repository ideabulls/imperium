"""Verification Queue. Every AI output waits here for Bimad: approve, edit
and approve, or reject with a reason. Low-risk items can be approved in a
batch. AI starts writing drafts in Sprint 5; the queue works already."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import clock, db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.followups.router import create_followup
from app.modules.instructions.router import add_item

router = APIRouter(prefix="/queue", tags=["queue"])


class Draft(BaseModel):
    id: UUID
    capability_key: str
    subject_user_id: UUID | None
    subject_name: str | None
    risk: str
    status: str
    review_window: int
    title: str
    body: dict[str, Any]
    edited_body: dict[str, Any] | None
    rationale: str | None
    created_at: datetime


Mistake = Literal[
    "wrong_fact", "outdated_fact", "wrong_person", "wrong_priority", "not_useful", "wording"
]


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    edited_body: dict[str, Any] | None = None
    # Why it was rejected (required) or edited (optional).
    reason: str | None = Field(default=None, max_length=1000)
    # What was wrong; required whenever Bimad edits or rejects.
    mistake_type: Mistake | None = None
    repeats_mistake: bool = False


class BatchBody(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=100)


class BatchResult(BaseModel):
    approved: int


_SELECT = """select d.id, d.capability_key, d.subject_user_id, u.full_name as subject_name,
                    d.risk::text as risk, d.status::text as status, d.review_window, d.title,
                    d.body, d.edited_body, d.rationale, d.created_at
               from ai.drafts d left join core.users u on u.id = d.subject_user_id"""


async def _apply(
    conn: asyncpg.Connection, d: asyncpg.Record, body: dict[str, Any], by: UUID
) -> None:
    """What an approved draft does, by capability."""
    cap = d["capability_key"]
    if cap == "instruction.item":
        day = date.fromisoformat(str(body.get("day") or clock.now_wat().date()))
        await add_item(
            conn,
            UUID(str(body["user_id"])),
            day,
            str(body.get("kind", "guidance")),
            str(body["text"]),
            by,
            task_id=UUID(str(body["task_id"])) if body.get("task_id") else None,
            source="ai",
            draft_id=d["id"],
        )
    elif cap in ("email.special", "email.exception"):
        from app.modules.instructions.special import create

        await create(
            conn,
            [UUID(str(u)) for u in body["user_ids"]],
            str(body["subject"]),
            str(body["text"]),
            by,
            source="ai",
            draft_id=d["id"],
            task_id=UUID(tid) if (tid := body.get("task_id")) else None,
        )
    elif cap == "ask.answer":
        from app.modules.brain.ask import apply_answer

        await apply_answer(conn, d["id"], body, by)
    elif cap == "sales.prospect":
        from app.modules.sales.engine import apply_approval

        await apply_approval(conn, body)
    elif cap == "strategy.propose":
        from app.modules.strategy.service import apply_strategy

        await apply_strategy(conn, d["id"], body, by)
        return
    elif cap == "followup.question":
        await create_followup(
            conn, UUID(str(body["user_id"])), str(body["question"]), by, draft_id=d["id"]
        )
    elif cap == "task.from_log":
        from app.modules.dailylog.engine import create_suggested_task

        task_id, number = await create_suggested_task(
            conn,
            UUID(str(body["user_id"])),
            str(body["title"]),
            by,
            body.get("due_on"),
            draft_id=d["id"],
            initiative_id=UUID(iid) if (iid := body.get("initiative_id")) else None,
        )
        if body.get("log_id"):
            from app.modules.dailylog.engine import record_outcome

            await record_outcome(
                conn, body["log_id"], "task", f"Task #{number}: {body['title']}", task_id
            )
        return
    if body.get("log_id"):
        from app.modules.dailylog.engine import record_outcome

        kind = {"instruction.item": "instruction", "followup.question": "followup"}.get(cap)
        if kind:
            text = str(body.get("text") or body.get("question") or "")
            await record_outcome(conn, body["log_id"], kind, text)


@router.get("", response_model=list[Draft])
async def pending(_: Founder) -> list[Draft]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            _SELECT
            + " where d.status = 'draft' order by d.review_window, u.full_name, d.created_at"
        )
    return [Draft(**dict(r)) for r in rows]


async def _decide(
    conn: asyncpg.Connection, draft_id: UUID, body: Decision, user: Any, request: Request
) -> None:
    d = await conn.fetchrow("select * from ai.drafts where id = $1 for update", draft_id)
    if d is None:
        raise ApiError(404, "not_found", "No such draft")
    if d["status"] != "draft":
        raise ApiError(409, "decided", "This draft was already decided")
    edited = body.edited_body if body.edited_body != d["body"] else None
    corrected = body.decision == "reject" or edited is not None
    if corrected and body.mistake_type is None:
        raise ApiError(
            422, "missing", "Choose what was wrong (reload the page if you don't see the choices)"
        )
    if body.decision == "reject":
        if not (body.reason and body.reason.strip()):
            raise ApiError(422, "missing", "Please give a reason for rejecting")
        status = "rejected"
        if d["capability_key"] == "ask.answer":
            from app.modules.brain.ask import reject_answer

            await reject_answer(conn, d["body"])
        elif d["capability_key"] == "sales.prospect":
            from app.modules.sales.engine import apply_rejection

            await apply_rejection(conn, d["body"], body.reason)
    else:
        status = "edited_approved" if edited else "approved"
        await _apply(conn, d, edited or d["body"], user.id)
    await conn.execute(
        """update ai.drafts set status = $2::ai.draft_status, edited_body = $3,
                  reject_reason = $4, decided_by = $5, decided_at = now(),
                  mistake_type = $6, repeats_mistake = $7, correction_note = $8
            where id = $1""",
        draft_id,
        status,
        edited,
        body.reason if body.decision == "reject" else None,
        user.id,
        body.mistake_type if corrected else None,
        corrected and body.repeats_mistake,
        ((body.reason or "").strip() or None) if edited else None,
    )
    await write_audit(
        conn,
        user.actor(request),
        f"draft.{status}",
        "draft",
        draft_id,
        before={"body": d["body"]},
        after={
            "body": edited,
            "reason": body.reason,
            "mistake_type": body.mistake_type if corrected else None,
        },
    )


@router.post("/{draft_id}/decide", response_model=Draft)
async def decide(draft_id: UUID, body: Decision, user: Founder, request: Request) -> Draft:
    async with db.transaction() as conn:
        await _decide(conn, draft_id, body, user, request)
        r = await conn.fetchrow(_SELECT + " where d.id = $1", draft_id)
    return Draft(**dict(r))


@router.post("/batch-approve", response_model=BatchResult)
async def batch_approve(body: BatchBody, user: Founder, request: Request) -> BatchResult:
    async with db.transaction() as conn:
        risky = await conn.fetchval(
            "select count(*) from ai.drafts where id = any($1) and risk <> 'low'", body.ids
        )
        if risky:
            raise ApiError(409, "not_low_risk", "Only low-risk drafts can be approved in a batch")
        for i in body.ids:
            await _decide(conn, i, Decision(decision="approve"), user, request)
    return BatchResult(approved=len(body.ids))
