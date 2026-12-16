"""Who is calling, and what they may do. Role comes from the database row,
never from the token, so a role change takes effect on the next request."""

import ipaddress
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from app.core import db
from app.core.audit import Actor
from app.core.errors import ApiError
from app.core.tokens import TokenClaims, TokenVerifier


def client_ip(request: Request) -> str | None:
    """The caller's address, or None when it is not a real IP (as in tests)."""
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    auth_user_id: UUID
    full_name: str
    email: str
    role: str
    status: str
    aal: str
    must_change_password: bool
    two_factor_enabled: bool
    is_coordinator: bool
    is_knowledge_curator: bool
    is_backup_approver: bool
    access_token: str

    @property
    def is_founder(self) -> bool:
        return self.role == "founder"

    def actor(self, request: Request) -> Actor:
        return Actor(
            type="user",
            id=self.id,
            role=self.role,
            ip=client_ip(request),
            device=request.headers.get("user-agent", "")[:200],
            request_id=getattr(request.state, "request_id", None),
        )


USER_COLUMNS = """
  id, auth_user_id, full_name, work_email, role::text as role, status::text as status,
  must_change_password, two_factor_enabled, is_coordinator, is_knowledge_curator,
  is_backup_approver
"""


def _verifier(request: Request) -> TokenVerifier:
    v: TokenVerifier = request.app.state.token_verifier
    return v


def _bearer(request: Request) -> str:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        raise ApiError(401, "unauthenticated", "Sign in to continue")
    return h[7:].strip()


async def _load(request: Request) -> CurrentUser:
    token = _bearer(request)
    claims: TokenClaims = _verifier(request).verify(token)
    async with db.connection() as conn:
        row = await conn.fetchrow(
            f"select {USER_COLUMNS} from core.users where auth_user_id = $1::uuid", claims.sub
        )
    if row is None or row["status"] != "active":
        raise ApiError(403, "account_inactive", "This account is not active. Ask Bimad.")
    return CurrentUser(
        id=row["id"],
        auth_user_id=row["auth_user_id"],
        full_name=row["full_name"],
        email=row["work_email"],
        role=row["role"],
        status=row["status"],
        aal=claims.aal,
        must_change_password=row["must_change_password"],
        two_factor_enabled=row["two_factor_enabled"],
        is_coordinator=row["is_coordinator"],
        is_knowledge_curator=row["is_knowledge_curator"],
        is_backup_approver=row["is_backup_approver"],
        access_token=token,
    )


async def any_session(request: Request) -> CurrentUser:
    """Signed in, even if a password change or two-factor step is still due."""
    return await _load(request)


async def signed_in(user: Annotated[CurrentUser, Depends(any_session)]) -> CurrentUser:
    """Signed in and set up: password changed, and two-factor passed for the founder."""
    if user.must_change_password:
        raise ApiError(403, "password_change_required", "Change your temporary password first")
    if user.is_founder and user.aal != "aal2":
        raise ApiError(403, "mfa_required", "Enter your authenticator code first")
    return user


async def founder(user: Annotated[CurrentUser, Depends(signed_in)]) -> CurrentUser:
    if not user.is_founder:
        raise ApiError(403, "forbidden", "Only Bimad can do this")
    return user


async def coordinator_or_founder(user: Annotated[CurrentUser, Depends(signed_in)]) -> CurrentUser:
    if not (user.is_founder or user.is_coordinator):
        raise ApiError(403, "forbidden", "Only Bimad or the coordinator can do this")
    return user


AnySession = Annotated[CurrentUser, Depends(any_session)]
SignedIn = Annotated[CurrentUser, Depends(signed_in)]
Founder = Annotated[CurrentUser, Depends(founder)]
CoordinatorOrFounder = Annotated[CurrentUser, Depends(coordinator_or_founder)]
