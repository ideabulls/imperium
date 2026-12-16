"""In-memory stand-in for Supabase Auth, issuing HS256 tokens."""

import time
import uuid
from typing import Any

import jwt

from app.core.auth_provider import AuthSession
from app.core.errors import ApiError

JWT_SECRET = "test-jwt-secret-for-imperium-tests-only"
TOTP_CODE = "123456"


class FakeAuth:
    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}  # auth id -> {email, password, banned, factor}

    def _token(self, uid: str, aal: str) -> str:
        return jwt.encode(
            {"sub": uid, "aal": aal, "aud": "authenticated", "exp": int(time.time()) + 3600},
            JWT_SECRET,
            algorithm="HS256",
        )

    def _session(self, uid: str, aal: str) -> AuthSession:
        u = self.users[uid]
        factors = [{"id": u["factor"], "status": "verified"}] if u.get("factor_verified") else []
        return AuthSession(self._token(uid, aal), f"refresh-{uid}-{aal}", 3600, uid, factors)

    async def create_user(self, email: str, password: str) -> str:
        if any(u["email"] == email for u in self.users.values()):
            raise ApiError(409, "email_taken", "An account with this email already exists")
        uid = str(uuid.uuid4())
        self.users[uid] = {"email": email, "password": password, "banned": False}
        return uid

    async def sign_in(self, email: str, password: str) -> AuthSession | None:
        for uid, u in self.users.items():
            if u["email"] == email and u["password"] == password and not u["banned"]:
                return self._session(uid, "aal1")
        return None

    async def refresh(self, refresh_token: str) -> AuthSession | None:
        _, uid, aal = (
            refresh_token.rsplit("-", 2)[0],
            *refresh_token.split("-", 1)[1].rsplit("-", 1),
        )
        return self._session(uid, aal) if uid in self.users else None

    async def sign_out(self, access_token: str) -> None:
        return None

    async def set_password(self, auth_user_id: str, password: str) -> None:
        self.users[auth_user_id]["password"] = password

    async def set_banned(self, auth_user_id: str, banned: bool) -> None:
        self.users[auth_user_id]["banned"] = banned

    async def mfa_enroll(self, access_token: str) -> dict[str, Any]:
        uid = jwt.decode(access_token, JWT_SECRET, algorithms=["HS256"], audience="authenticated")[
            "sub"
        ]
        self.users[uid]["factor"] = f"factor-{uid}"
        return {"factor_id": f"factor-{uid}", "qr_code": "<svg/>", "secret": "SECRET"}

    async def mfa_verify(self, access_token: str, factor_id: str, code: str) -> AuthSession:
        uid = jwt.decode(access_token, JWT_SECRET, algorithms=["HS256"], audience="authenticated")[
            "sub"
        ]
        if code != TOTP_CODE or self.users[uid].get("factor") != factor_id:
            raise ApiError(400, "invalid_code", "That code is not valid. Try the newest one.")
        self.users[uid]["factor_verified"] = True
        return self._session(uid, "aal2")
