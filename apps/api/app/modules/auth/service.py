from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg

from app.core import db
from app.core.audit import SYSTEM, Actor, write_audit
from app.core.auth_provider import AuthProvider, AuthSession
from app.core.errors import ApiError
from app.core.passwords import check_new_password
from app.core.security import USER_COLUMNS, CurrentUser
from app.modules.auth.schemas import Me, NextStep, Session

LOCKOUT_FAILURES = 5
LOCKOUT_WINDOW = timedelta(minutes=15)


def me_from_row(row: asyncpg.Record | dict[str, Any]) -> Me:
    return Me(
        id=row["id"],
        full_name=row["full_name"],
        email=row["work_email"],
        role=row["role"],
        is_coordinator=row["is_coordinator"],
        is_knowledge_curator=row["is_knowledge_curator"],
        is_backup_approver=row["is_backup_approver"],
        must_change_password=row["must_change_password"],
        two_factor_enabled=row["two_factor_enabled"],
    )


def me_from_user(u: CurrentUser) -> Me:
    return Me(
        id=u.id,
        full_name=u.full_name,
        email=u.email,
        role=u.role,
        is_coordinator=u.is_coordinator,
        is_knowledge_curator=u.is_knowledge_curator,
        is_backup_approver=u.is_backup_approver,
        must_change_password=u.must_change_password,
        two_factor_enabled=u.two_factor_enabled,
    )


def next_step(me: Me, aal: str, factors: list[dict[str, Any]]) -> NextStep:
    if me.must_change_password:
        return "change_password"
    if me.role == "founder" and aal != "aal2":
        verified = [f for f in factors if f.get("status") == "verified"]
        return "mfa_verify" if verified else "mfa_enroll"
    return "done"


def verified_factor(factors: list[dict[str, Any]]) -> str | None:
    for f in factors:
        if f.get("status") == "verified":
            return str(f["id"])
    return None


def _aal_of(session: AuthSession, verifier: Any) -> str:
    aal: str = verifier.verify(session.access_token).aal
    return aal


async def needs_setup() -> bool:
    async with db.connection() as conn:
        n = await conn.fetchval(
            "select count(*) from core.users where role = 'founder' and status <> 'deactivated'"
        )
    return int(n) == 0


async def setup_founder(
    auth: AuthProvider, verifier: Any, full_name: str, email: str, password: str, actor: Actor
) -> Session:
    """First run only: creates Bimad's founder account. Closed once a founder exists."""
    check_new_password(password)
    if not await needs_setup():
        raise ApiError(409, "already_set_up", "Imperium is already set up. Sign in instead.")
    auth_id = await auth.create_user(email.lower(), password)
    async with db.transaction() as conn:
        # The unique index on active founders makes a race here fail safely.
        row = await conn.fetchrow(
            f"""insert into core.users (auth_user_id, full_name, work_email, role, status,
                  must_change_password)
                values ($1::uuid, $2, $3, 'founder', 'active', false)
                returning {USER_COLUMNS}""",
            auth_id,
            full_name.strip(),
            email.lower(),
        )
        assert row is not None
        await write_audit(
            conn,
            actor,
            "setup.founder_created",
            "user",
            row["id"],
            after={"full_name": row["full_name"], "email": row["work_email"]},
        )
    return await sign_in(auth, verifier, email, password, actor)


async def _failures_since_last_success(conn: asyncpg.Connection, email: str) -> int:
    since = datetime.now(UTC) - LOCKOUT_WINDOW
    n = await conn.fetchval(
        """select count(*) from core.login_events
            where lower(email_tried) = $1 and created_at > $2 and result = 'failure'
              and created_at > coalesce((select max(created_at) from core.login_events
                                          where lower(email_tried) = $1 and result = 'success'),
                                        '-infinity')""",
        email,
        since,
    )
    return int(n)


async def sign_in(
    auth: AuthProvider, verifier: Any, email: str, password: str, actor: Actor
) -> Session:
    email = email.lower().strip()
    # Errors are raised only after each transaction commits, so failed and
    # locked attempts stay recorded.
    locked = False
    async with db.transaction() as conn:
        if await _failures_since_last_success(conn, email) >= LOCKOUT_FAILURES:
            locked = True
            await conn.execute(
                "insert into core.login_events (email_tried, result, ip_address, device) "
                "values ($1, 'locked', $2::inet, $3)",
                email,
                actor.ip,
                actor.device,
            )
    if locked:
        raise ApiError(
            423, "account_locked", "Too many attempts. Try again in 15 minutes, or ask Bimad."
        )
    session = await auth.sign_in(email, password)
    failure: ApiError | None = None
    async with db.transaction() as conn:
        row = None
        if session is not None:
            row = await conn.fetchrow(
                f"select {USER_COLUMNS} from core.users where auth_user_id = $1::uuid",
                session.auth_user_id,
            )
        if session is None or row is None or row["status"] != "active":
            await conn.execute(
                "insert into core.login_events (user_id, email_tried, result, ip_address, device) "
                "values ($1, $2, 'failure', $3::inet, $4)",
                row["id"] if row else None,
                email,
                actor.ip,
                actor.device,
            )
            await write_audit(
                conn, SYSTEM, "auth.sign_in_failed", "login", None, after={"email": email}
            )
            if row is not None and row["status"] != "active":
                failure = ApiError(
                    403, "account_inactive", "This account is not active. Ask Bimad."
                )
            else:
                failure = ApiError(401, "invalid_credentials", "Email or password is not right")
        else:
            await conn.execute(
                "insert into core.login_events (user_id, email_tried, result, ip_address, device) "
                "values ($1, $2, 'success', $3::inet, $4)",
                row["id"],
                email,
                actor.ip,
                actor.device,
            )
            await conn.execute(
                "update core.users set last_active_at = now() where id = $1", row["id"]
            )
            user_actor = Actor(
                "user", row["id"], row["role"], actor.ip, actor.device, actor.request_id
            )
            await write_audit(conn, user_actor, "auth.sign_in", "user", row["id"])
    if failure is not None or session is None or row is None:
        raise failure or ApiError(401, "invalid_credentials", "Email or password is not right")
    me = me_from_row(row)
    return Session(
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_in=session.expires_in,
        next_step=next_step(me, _aal_of(session, verifier), session.factors),
        mfa_factor_id=verified_factor(session.factors),
        user=me,
    )


async def refresh(auth: AuthProvider, verifier: Any, refresh_token: str) -> Session:
    session = await auth.refresh(refresh_token)
    if session is None:
        raise ApiError(401, "unauthenticated", "Session ended; sign in again")
    async with db.connection() as conn:
        row = await conn.fetchrow(
            f"select {USER_COLUMNS} from core.users where auth_user_id = $1::uuid",
            session.auth_user_id,
        )
    if row is None or row["status"] != "active":
        raise ApiError(403, "account_inactive", "This account is not active. Ask Bimad.")
    me = me_from_row(row)
    return Session(
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_in=session.expires_in,
        next_step=next_step(me, _aal_of(session, verifier), session.factors),
        mfa_factor_id=verified_factor(session.factors),
        user=me,
    )


async def change_password(
    auth: AuthProvider, user: CurrentUser, current: str, new: str, actor: Actor
) -> None:
    check_new_password(new)
    if current == new:
        raise ApiError(422, "weak_password", "Choose a password different from the current one")
    if await auth.sign_in(user.email, current) is None:
        raise ApiError(400, "invalid_credentials", "Current password is not right")
    await auth.set_password(str(user.auth_user_id), new)
    async with db.transaction() as conn:
        await conn.execute(
            "update core.users set must_change_password = false where id = $1", user.id
        )
        await write_audit(conn, actor, "auth.password_changed", "user", user.id)


async def mfa_verified(user: CurrentUser, actor: Actor) -> None:
    async with db.transaction() as conn:
        if not user.two_factor_enabled:
            await conn.execute(
                "update core.users set two_factor_enabled = true where id = $1", user.id
            )
            await write_audit(conn, actor, "auth.two_factor_enabled", "user", user.id)
