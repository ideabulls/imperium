"""Supabase Auth, used only from the API service.

The browser never talks to Supabase Auth for sign-in, so lockout, login
logging and the forced password change cannot be skipped. No email is sent:
users are created already confirmed, and passwords are set by the API.
"""

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.errors import ApiError


@dataclass
class AuthSession:
    access_token: str
    refresh_token: str
    expires_in: int
    auth_user_id: str
    factors: list[dict[str, Any]] = field(default_factory=list)


class AuthProvider(Protocol):
    async def create_user(self, email: str, password: str) -> str: ...
    async def sign_in(self, email: str, password: str) -> AuthSession | None: ...
    async def refresh(self, refresh_token: str) -> AuthSession | None: ...
    async def sign_out(self, access_token: str) -> None: ...
    async def set_password(self, auth_user_id: str, password: str) -> None: ...
    async def set_banned(self, auth_user_id: str, banned: bool) -> None: ...
    async def mfa_enroll(self, access_token: str) -> dict[str, Any]: ...
    async def mfa_verify(self, access_token: str, factor_id: str, code: str) -> AuthSession: ...


def _session(body: dict[str, Any]) -> AuthSession:
    user = body.get("user") or {}
    return AuthSession(
        access_token=body["access_token"],
        refresh_token=body["refresh_token"],
        expires_in=int(body.get("expires_in", 3600)),
        auth_user_id=user.get("id", ""),
        factors=user.get("factors") or [],
    )


def _svg_data_uri(qr: str | None) -> str | None:
    """Supabase returns the QR code as an SVG data URI with raw markup, which
    some browsers will not draw; return it base64-encoded instead."""
    if not qr:
        return None
    import base64

    prefix, _, svg = qr.partition(",")
    if "base64" in prefix or not svg.lstrip().startswith("<"):
        return qr
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


class SupabaseAuth:
    def __init__(self, url: str, secret_key: str) -> None:
        self._base = url.rstrip("/") + "/auth/v1"
        self._key = secret_key
        self._http = httpx.AsyncClient(timeout=15)

    def _headers(self, access_token: str | None = None) -> dict[str, str]:
        h = {"apikey": self._key, "content-type": "application/json"}
        if access_token:
            h["authorization"] = f"Bearer {access_token}"
        return h

    async def _fail(self, r: httpx.Response, what: str) -> None:
        if r.is_success:
            return
        try:
            msg = r.json().get("msg") or r.json().get("message") or r.text
        except ValueError:
            msg = r.text
        if r.status_code == 422 and "already" in str(msg).lower():
            raise ApiError(409, "email_taken", "An account with this email already exists")
        raise ApiError(502, "auth_provider_error", f"{what} failed: {msg}")

    async def create_user(self, email: str, password: str) -> str:
        r = await self._http.post(
            f"{self._base}/admin/users",
            headers=self._headers(),
            json={"email": email, "password": password, "email_confirm": True},
        )
        await self._fail(r, "Creating the sign-in account")
        return str(r.json()["id"])

    async def sign_in(self, email: str, password: str) -> AuthSession | None:
        r = await self._http.post(
            f"{self._base}/token?grant_type=password",
            headers=self._headers(),
            json={"email": email, "password": password},
        )
        if r.status_code in (400, 401):
            return None
        await self._fail(r, "Sign-in")
        return _session(r.json())

    async def refresh(self, refresh_token: str) -> AuthSession | None:
        r = await self._http.post(
            f"{self._base}/token?grant_type=refresh_token",
            headers=self._headers(),
            json={"refresh_token": refresh_token},
        )
        if r.status_code in (400, 401):
            return None
        await self._fail(r, "Session refresh")
        return _session(r.json())

    async def sign_out(self, access_token: str) -> None:
        await self._http.post(
            f"{self._base}/logout?scope=global", headers=self._headers(access_token)
        )

    async def set_password(self, auth_user_id: str, password: str) -> None:
        r = await self._http.put(
            f"{self._base}/admin/users/{auth_user_id}",
            headers=self._headers(),
            json={"password": password},
        )
        await self._fail(r, "Setting the password")

    async def set_banned(self, auth_user_id: str, banned: bool) -> None:
        r = await self._http.put(
            f"{self._base}/admin/users/{auth_user_id}",
            headers=self._headers(),
            json={"ban_duration": "876000h" if banned else "none"},
        )
        await self._fail(r, "Changing account access")

    async def mfa_enroll(self, access_token: str) -> dict[str, Any]:
        h = self._headers(access_token)
        # Remove any earlier unverified attempt (for example after a page reload),
        # so enrolment can always start again.
        u = await self._http.get(f"{self._base}/user", headers=h)
        if u.is_success:
            for f in u.json().get("factors") or []:
                if f.get("status") != "verified":
                    await self._http.delete(f"{self._base}/factors/{f['id']}", headers=h)
        r = await self._http.post(
            f"{self._base}/factors",
            headers=h,
            json={"factor_type": "totp", "friendly_name": f"Imperium {int(time.time())}"},
        )
        await self._fail(r, "Two-factor enrolment")
        body = r.json()
        totp = body.get("totp") or {}
        return {
            "factor_id": body["id"],
            "qr_code": totp.get("qr_code"),
            "secret": totp.get("secret"),
        }

    async def mfa_verify(self, access_token: str, factor_id: str, code: str) -> AuthSession:
        h = self._headers(access_token)
        c = await self._http.post(f"{self._base}/factors/{factor_id}/challenge", headers=h)
        await self._fail(c, "Two-factor challenge")
        r = await self._http.post(
            f"{self._base}/factors/{factor_id}/verify",
            headers=h,
            json={"challenge_id": c.json()["id"], "code": code},
        )
        if r.status_code in (400, 422):
            raise ApiError(400, "invalid_code", "That code is not valid. Try the newest one.")
        await self._fail(r, "Two-factor verification")
        return _session(r.json())
