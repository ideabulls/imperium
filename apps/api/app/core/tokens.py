"""Verify Supabase access tokens. Production uses the project's public keys
(JWKS); tests use a shared secret."""

from dataclasses import dataclass
from typing import Any, Protocol

import jwt

from app.core.errors import ApiError


@dataclass(frozen=True)
class TokenClaims:
    sub: str
    aal: str  # aal1 = password only, aal2 = password plus authenticator code
    session_id: str | None


class TokenVerifier(Protocol):
    def verify(self, token: str) -> TokenClaims: ...


def _claims(payload: dict[str, Any]) -> TokenClaims:
    return TokenClaims(
        sub=str(payload["sub"]),
        aal=str(payload.get("aal", "aal1")),
        session_id=payload.get("session_id"),
    )


class JwksVerifier:
    def __init__(self, jwks_url: str, issuer: str) -> None:
        self._jwks = jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=600)
        self._issuer = issuer

    def verify(self, token: str) -> TokenClaims:
        try:
            key = self._jwks.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                key.key,
                algorithms=["ES256", "RS256"],
                audience="authenticated",
                issuer=self._issuer,
            )
        except jwt.PyJWTError as e:
            raise ApiError(401, "unauthenticated", "Session is not valid; sign in again") from e
        return _claims(payload)


class SharedSecretVerifier:
    def __init__(self, secret: str) -> None:
        self._secret = secret

    def verify(self, token: str) -> TokenClaims:
        try:
            payload = jwt.decode(
                token, self._secret, algorithms=["HS256"], audience="authenticated"
            )
        except jwt.PyJWTError as e:
            raise ApiError(401, "unauthenticated", "Session is not valid; sign in again") from e
        return _claims(payload)
