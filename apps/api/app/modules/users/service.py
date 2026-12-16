import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import asyncpg

from app.core import db
from app.core.audit import Actor, write_audit
from app.core.auth_provider import AuthProvider
from app.core.errors import ApiError
from app.core.passwords import temporary_password
from app.modules.users.schemas import CreateUserBody, TemporaryPassword, UpdateUserBody, UserOut

COLS = """id, full_name, work_email, role::text as role, status::text as status,
  is_coordinator, is_knowledge_curator, is_backup_approver, must_change_password,
  two_factor_enabled, last_active_at, created_at, auth_user_id"""

_AUDITED = (
    "full_name",
    "status",
    "is_coordinator",
    "is_knowledge_curator",
    "is_backup_approver",
    "must_change_password",
)


def _out(r: asyncpg.Record) -> UserOut:
    return UserOut(
        id=r["id"],
        full_name=r["full_name"],
        email=r["work_email"],
        role=r["role"],
        status=r["status"],
        is_coordinator=r["is_coordinator"],
        is_knowledge_curator=r["is_knowledge_curator"],
        is_backup_approver=r["is_backup_approver"],
        must_change_password=r["must_change_password"],
        two_factor_enabled=r["two_factor_enabled"],
        last_active_at=r["last_active_at"],
        created_at=r["created_at"],
    )


def _snap(r: asyncpg.Record) -> dict[str, Any]:
    return {k: r[k] for k in _AUDITED}


async def list_users() -> list[UserOut]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            f"select {COLS} from core.users order by (role = 'founder') desc, full_name"
        )
    return [_out(r) for r in rows]


async def _get(conn: asyncpg.Connection, user_id: UUID) -> asyncpg.Record:
    r = await conn.fetchrow(f"select {COLS} from core.users where id = $1 for update", user_id)
    if r is None:
        raise ApiError(404, "not_found", "No such user")
    return r


async def _link(conn: asyncpg.Connection, user_id: UUID, kind: str, pw: str, by: UUID) -> None:
    await conn.execute(
        """insert into core.account_links
             (user_id, kind, method, secret_hash, expires_at, issued_by)
           values ($1, $2::core.account_link_kind, 'temp_password', $3, $4, $5)""",
        user_id,
        kind,
        hashlib.sha256(pw.encode()).hexdigest(),
        datetime.now(UTC) + timedelta(days=7),
        by,
    )


async def create_user(auth: AuthProvider, body: CreateUserBody, actor: Actor) -> TemporaryPassword:
    email = str(body.email).lower()
    async with db.connection() as conn:
        if await conn.fetchval("select 1 from core.users where lower(work_email) = $1", email):
            raise ApiError(409, "email_taken", "An account with this email already exists")
    pw = temporary_password()
    auth_id = await auth.create_user(email, pw)
    assert actor.id is not None
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            f"""insert into core.users (auth_user_id, full_name, work_email, role, status,
                  is_coordinator, is_knowledge_curator, is_backup_approver,
                  must_change_password, created_by)
                values ($1::uuid, $2, $3, $4::core.user_role, 'active', $5, $6, $7, true, $8)
                returning {COLS}""",
            auth_id,
            body.full_name.strip(),
            email,
            body.role,
            body.is_coordinator,
            body.is_knowledge_curator,
            body.is_backup_approver,
            actor.id,
        )
        assert r is not None
        await _link(conn, r["id"], "first_sign_in", pw, actor.id)
        await write_audit(
            conn,
            actor,
            "user.created",
            "user",
            r["id"],
            after={**_snap(r), "email": email, "role": body.role},
        )
    return TemporaryPassword(user=_out(r), temporary_password=pw)


async def update_user(user_id: UUID, body: UpdateUserBody, actor: Actor) -> UserOut:
    changes = body.model_dump(exclude_none=True)
    async with db.transaction() as conn:
        before = await _get(conn, user_id)
        if not changes:
            return _out(before)
        sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(changes))
        r = await conn.fetchrow(
            f"update core.users set {sets} where id = $1 returning {COLS}",
            user_id,
            *changes.values(),
        )
        assert r is not None
        await write_audit(
            conn, actor, "user.updated", "user", user_id, before=_snap(before), after=_snap(r)
        )
    return _out(r)


async def reset_password(auth: AuthProvider, user_id: UUID, actor: Actor) -> TemporaryPassword:
    assert actor.id is not None
    async with db.connection() as conn:
        target = await conn.fetchrow(f"select {COLS} from core.users where id = $1", user_id)
    if target is None:
        raise ApiError(404, "not_found", "No such user")
    if target["role"] == "founder":
        raise ApiError(400, "not_allowed", "The founder changes their own password")
    pw = temporary_password()
    await auth.set_password(str(target["auth_user_id"]), pw)
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            f"update core.users set must_change_password = true where id = $1 returning {COLS}",
            user_id,
        )
        assert r is not None
        await _link(conn, user_id, "reset", pw, actor.id)
        await write_audit(conn, actor, "user.password_reset", "user", user_id)
    return TemporaryPassword(user=_out(r), temporary_password=pw)


async def set_active(auth: AuthProvider, user_id: UUID, active: bool, actor: Actor) -> UserOut:
    async with db.connection() as conn:
        target = await conn.fetchrow(f"select {COLS} from core.users where id = $1", user_id)
    if target is None:
        raise ApiError(404, "not_found", "No such user")
    if target["role"] == "founder":
        raise ApiError(400, "not_allowed", "The founder account cannot be deactivated")
    await auth.set_banned(str(target["auth_user_id"]), banned=not active)
    async with db.transaction() as conn:
        before = await _get(conn, user_id)
        r = await conn.fetchrow(
            f"""update core.users
                   set status = $2::core.user_status,
                       deactivated_at = case when $2 = 'deactivated' then now() end,
                       deactivated_by = case when $2 = 'deactivated' then $3::uuid end
                 where id = $1 returning {COLS}""",
            user_id,
            "active" if active else "deactivated",
            actor.id,
        )
        assert r is not None
        await write_audit(
            conn,
            actor,
            "user.reactivated" if active else "user.deactivated",
            "user",
            user_id,
            before=_snap(before),
            after=_snap(r),
        )
    return _out(r)
