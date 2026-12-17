"""Shared helpers for the Corporate Brain."""

from uuid import UUID

import asyncpg

from app.core.errors import ApiError
from app.core.security import CurrentUser


def can_curate(user: CurrentUser) -> bool:
    return user.is_founder or user.is_knowledge_curator


def need_curator(user: CurrentUser) -> None:
    if not can_curate(user):
        raise ApiError(403, "forbidden", "Only the knowledge curator or Bimad can do this")


async def notify(
    conn: asyncpg.Connection,
    to: UUID | None,
    kind: str,
    record_type: str,
    record_id: UUID,
    title: str,
) -> None:
    if to is None:
        return
    await conn.execute(
        """insert into core.notifications (recipient_id, kind, record_type, record_id, title)
           values ($1, $2, $3, $4, $5)""",
        to,
        kind,
        record_type,
        record_id,
        title,
    )


async def founder_id(conn: asyncpg.Connection) -> UUID | None:
    v: UUID | None = await conn.fetchval(
        "select id from core.users where role = 'founder' and status = 'active' limit 1"
    )
    return v


async def curator_ids(conn: asyncpg.Connection) -> list[UUID]:
    rows = await conn.fetch(
        """select id from core.users where status = 'active' and is_knowledge_curator
            and role <> 'founder'"""
    )
    return [r["id"] for r in rows]
