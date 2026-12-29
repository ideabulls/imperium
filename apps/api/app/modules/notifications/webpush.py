"""The Web Push protocol: encrypts a message for one browser (RFC 8291) and
signs the request (RFC 8292, VAPID). Knows nothing about Imperium's alerts."""

import base64
import json
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

CURVE = ec.SECP256R1()
# Order of the P-256 group: a private key is a number from 1 to ORDER - 1.
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
# The API posts to an address the browser reports, so only real push services are accepted.
HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com")
HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com", ".push.services.mozilla.com")
TTL_SECONDS = 12 * 3600
JWT_SECONDS = 12 * 3600

transport: httpx.AsyncBaseTransport | None = None  # replaced in tests
_tokens: dict[tuple[str, str], tuple[str, float]] = {}


@dataclass(frozen=True)
class Result:
    ok: bool
    gone: bool = False  # the browser no longer accepts alerts
    retry: bool = False
    error: str | None = None


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hkdf(key: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(key)


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def configured() -> bool:
    return bool((get_settings().web_push_key or "").strip())


def server_key() -> ec.EllipticCurvePrivateKey:
    """The signing key, worked out from the long random text in WEB_PUSH_KEY, so
    the host can generate it and nobody has to make a key pair by hand."""
    raw = (get_settings().web_push_key or "").strip()
    seed = _hkdf(raw.encode(), b"", b"imperium web push vapid v1", 48)
    return ec.derive_private_key(int.from_bytes(seed, "big") % (ORDER - 1) + 1, CURVE)


def public_key() -> str:
    return b64(_point(server_key().public_key()))


def valid_endpoint(url: str) -> bool:
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return False
    host = u.hostname or ""
    return (
        u.scheme == "https"
        and port in (None, 443)
        and u.username is None
        and (host in HOSTS or host.endswith(HOST_SUFFIXES))
    )


def valid_keys(p256dh: str, auth: str) -> bool:
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(CURVE, unb64(p256dh))
        return len(unb64(auth)) == 16
    except ValueError:
        return False


def encrypt(
    message: bytes,
    p256dh: str,
    auth: str,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    salt = salt or os.urandom(16)
    sender = sender or ec.generate_private_key(CURVE)
    theirs = unb64(p256dh)
    ours = _point(sender.public_key())
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, theirs))
    ikm = _hkdf(shared, unb64(auth), b"WebPush: info\0" + theirs + ours, 32)
    key = _hkdf(ikm, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _hkdf(ikm, salt, b"Content-Encoding: nonce\0", 12)
    header = salt + (4096).to_bytes(4, "big") + bytes([len(ours)]) + ours
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)


def _authorization(endpoint: str) -> str:
    u = urlsplit(endpoint)
    origin, public = f"{u.scheme}://{u.netloc}", public_key()
    token, until = _tokens.get((origin, public), ("", 0.0))
    # Apple asks that a token is reused for at least an hour.
    if until < time.time() + 3600:
        until = time.time() + JWT_SECONDS
        token = jwt.encode(
            {"aud": origin, "exp": int(until), "sub": get_settings().web_base_url},
            server_key(),
            algorithm="ES256",
        )
        _tokens[(origin, public)] = (token, until)
    return f"vapid t={token}, k={public}"


async def send(endpoint: str, p256dh: str, auth: str, message: dict[str, Any]) -> Result:
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), p256dh, auth)
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as c:
            r = await c.post(
                endpoint,
                content=body,
                headers={
                    "authorization": _authorization(endpoint),
                    "content-encoding": "aes128gcm",
                    "content-type": "application/octet-stream",
                    "ttl": str(TTL_SECONDS),
                    "urgency": "high",
                },
            )
    except httpx.HTTPError as e:
        return Result(ok=False, retry=True, error=type(e).__name__)
    if r.is_success:
        return Result(ok=True)
    return Result(
        ok=False,
        gone=r.status_code in (404, 410),
        retry=r.status_code == 429 or r.status_code >= 500,
        error=f"{r.status_code} {r.text[:200]}".strip(),
    )
