"""In-app notifications. No email and no push in V1: staff see them in the
app, which they open every 2 hours."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.core import db
from app.core.security import SignedIn

router = APIRouter(prefix="/notifications", tags=["notifications"])


class Notification(BaseModel):
    id: UUID
    kind: str
    record_type: str | None
    record_id: UUID | None
    title: str
    read_at: datetime | None
    created_at: datetime


class Inbox(BaseModel):
    unread: int
    items: list[Notification]


class ReadBody(BaseModel):
    ids: list[UUID] | None = None  # None marks everything read


@router.get("", response_model=Inbox)
async def inbox(user: SignedIn) -> Inbox:
    async with db.connection() as conn:
        unread = await conn.fetchval(
            "select count(*) from core.notifications where recipient_id = $1 and read_at is null",
            user.id,
        )
        rows = await conn.fetch(
            """select id, kind, record_type, record_id, title, read_at, created_at
                 from core.notifications where recipient_id = $1
                order by created_at desc limit 40""",
            user.id,
        )
    return Inbox(unread=unread, items=[Notification(**dict(r)) for r in rows])


@router.post("/read", status_code=204)
async def mark_read(body: ReadBody, user: SignedIn) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            """update core.notifications set read_at = now()
                where recipient_id = $1 and read_at is null
                  and ($2::uuid[] is null or id = any($2))""",
            user.id,
            body.ids,
        )
