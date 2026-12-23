"""The delay form on a task: reason, current progress, revised deadline and
assistance required. The new date is a proposal; the due date moves only when
Bimad accepts it. Everything lives in the task's history."""

from datetime import date
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder, SignedIn
from app.modules.tasks.router import (
    TaskDetail,
    _can_see,
    _detail,
    _event,
    _founder_id,
    _load,
    _notify,
    _today,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])

LATE = ("assigned", "acknowledged", "in_progress", "blocked")


class DelayBody(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    progress: str = Field(min_length=3, max_length=1000)
    revised_due_on: date
    assistance: str | None = Field(default=None, max_length=1000)


class DelayDecision(BaseModel):
    accept: bool
    note: str | None = Field(default=None, max_length=1000)


async def open_proposal(conn: asyncpg.Connection, task_id: UUID) -> asyncpg.Record | None:
    """The person's latest delay answer, if Bimad has not decided on its date yet."""
    return await conn.fetchrow(
        """select e.* from work.task_events e
            where e.task_id = $1 and e.kind = 'delay'
              and not exists (select 1 from work.task_events x
                               where x.task_id = e.task_id and x.created_at > e.created_at
                                 and (x.kind in ('delay', 'delay_declined', 'due_changed',
                                                 'reassigned')
                                      or x.data -> 'after' ? 'due_on'))
            order by e.created_at desc limit 1""",
        task_id,
    )


@router.post("/{task_id}/delay", response_model=TaskDetail)
async def explain(task_id: UUID, body: DelayBody, user: SignedIn, request: Request) -> TaskDetail:
    reason, progress = body.reason.strip(), body.progress.strip()
    help_ = (body.assistance or "").strip()
    async with db.transaction() as conn:
        t = await _load(conn, task_id, lock=True)
        if t["owner_id"] != user.id:
            if not _can_see(user, t):
                raise ApiError(404, "not_found", "No such task")
            raise ApiError(403, "forbidden", "Only the owner can explain a delay")
        if t["state"] not in LATE or t["due_on"] is None:
            raise ApiError(409, "wrong_state", "This task has no due date to move")
        if len(reason) < 3 or len(progress) < 3:
            raise ApiError(422, "missing", "Please give the reason and the current progress")
        if body.revised_due_on < _today() or body.revised_due_on <= t["due_on"]:
            raise ApiError(422, "invalid", "Choose a new date that is still ahead")
        note = (
            f"Reason: {reason}\nProgress: {progress}\n"
            f"New date asked for: {body.revised_due_on:%d %b %Y}\n"
            f"Help needed: {help_ or 'none'}"
        )
        await _event(
            conn,
            task_id,
            user.id,
            "delay",
            note=note,
            data={
                "reason": reason,
                "progress": progress,
                "revised_due_on": body.revised_due_on.isoformat(),
                "assistance": help_ or None,
            },
        )
        # The question Imperium put in the check-in, if the form was not filled in at first.
        answer = {"value": note}
        for f in await conn.fetch(
            """update work.followups set status = 'answered', answer = $2, answered_at = now()
                where task_id = $1 and user_id = $3 and created_by is null
                  and draft_id is null and status in ('pending', 'asked')
               returning checkin_item_id""",
            task_id,
            answer,
            user.id,
        ):
            await conn.execute(
                """update work.checkin_items set answer = $2, answered_at = now()
                    where id = $1 and answer is null""",
                f["checkin_item_id"],
                answer,
            )
        await _notify(
            conn,
            await _founder_id(conn),
            "task.delay",
            task_id,
            f"{user.full_name} explained the delay on task #{t['number']} and asks for "
            f"{body.revised_due_on:%d %b}",
        )
        await write_audit(
            conn, user.actor(request), "task.delay", "task", task_id, after={"note": note}
        )
        return await _detail(conn, task_id, user)


@router.post("/{task_id}/delay/decide", response_model=TaskDetail)
async def decide(task_id: UUID, body: DelayDecision, user: Founder, request: Request) -> TaskDetail:
    note = (body.note or "").strip() or None
    async with db.transaction() as conn:
        t = await _load(conn, task_id, lock=True)
        p = await open_proposal(conn, task_id)
        if p is None or t["state"] not in LATE:
            raise ApiError(409, "nothing_open", "There is no new date waiting for a decision")
        if not body.accept and not note:
            raise ApiError(422, "missing", "Say what you expect instead")
        before: dict[str, Any] = {"due_on": str(t["due_on"])}
        if body.accept:
            new = date.fromisoformat(p["data"]["revised_due_on"])
            if new < _today():
                raise ApiError(409, "past", "That date has passed. Ask for a new one.")
            await conn.execute(
                "update work.tasks set due_on = $2, slip_count = slip_count + 1 where id = $1",
                task_id,
                new,
            )
            after: dict[str, Any] = {"due_on": str(new)}
            kind, told = "due_changed", f"Bimad accepted {new:%d %b} for task #{t['number']}"
        else:
            after = {"note": note}
            kind = "delay_declined"
            told = f"Bimad did not accept the new date for task #{t['number']}: {note}"
        await _event(
            conn, task_id, user.id, kind, note=note, data={"before": before, "after": after}
        )
        await _notify(conn, t["owner_id"], "task.changed", task_id, told[:400])
        await write_audit(
            conn, user.actor(request), f"task.{kind}", "task", task_id, before=before, after=after
        )
        return await _detail(conn, task_id, user)
