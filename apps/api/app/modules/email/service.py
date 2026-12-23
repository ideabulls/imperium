"""The saved Zoho connection and the sending of one email. Every email and
every attempt is written down before Zoho is called, so nothing can go out
without a trace."""

import base64
import hashlib
from datetime import timedelta
from html import escape
from uuid import UUID

import structlog
from cryptography.fernet import Fernet, InvalidToken

from app.core import clock, db
from app.core.audit import Actor, write_audit
from app.core.config import get_settings
from app.core.errors import ApiError
from app.modules.email import zoho
from app.modules.email.zoho import ZohoError

log = structlog.get_logger()


def missing_settings() -> list[str]:
    s = get_settings()
    names = ("zoho_client_id", "zoho_client_secret", "zoho_token_key")
    return [n.upper() for n in names if not (getattr(s, n) or "").strip()]


def client() -> tuple[str, str]:
    s = get_settings()
    if missing := missing_settings():
        raise ApiError(409, "not_configured", f"Add {', '.join(missing)} in Render first")
    return (s.zoho_client_id or "").strip(), (s.zoho_client_secret or "").strip()


def _box() -> Fernet:
    # Any long random text works as the key; Fernet needs exactly 32 bytes.
    raw = (get_settings().zoho_token_key or "").strip()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def seal(token: str) -> str:
    return _box().encrypt(token.encode()).decode()


def unseal(value: str) -> str:
    try:
        return _box().decrypt(value.encode()).decode()
    except InvalidToken as e:
        raise ZohoError(
            "reconnect", "The saved permission can't be read because ZOHO_TOKEN_KEY changed"
        ) from e


async def access_token(renew: bool = False) -> tuple[str, str, str]:
    """(region, account id, access token), renewing the token when it is about
    to expire. The row lock means two sends never renew it at the same time."""
    cid, secret = client()
    async with db.transaction() as conn:
        c = await conn.fetchrow("select * from ops.email_connection for update")
        if c["refresh_token_enc"] is None:
            raise ApiError(409, "not_connected", "Connect Zoho first")
        if (
            not renew
            and c["access_token_enc"]
            and c["access_expires_at"] > clock.now_wat() + timedelta(minutes=2)
        ):
            return c["region"], c["account_id"], unseal(c["access_token_enc"])
        t = await zoho.refresh(c["region"], cid, secret, unseal(c["refresh_token_enc"]))
        await conn.execute(
            """update ops.email_connection
                  set access_token_enc = $1, access_expires_at = $2""",
            seal(t.access),
            clock.now_wat() + timedelta(seconds=t.expires_in),
        )
        return c["region"], c["account_id"], t.access


async def deliver(message_id: UUID, actor: Actor) -> str:
    """One attempt to send an email that is marked 'sending'. Returns its new status."""
    async with db.transaction() as conn:
        m = await conn.fetchrow(
            "select to_address, subject, body_html from ops.email_messages where id = $1",
            message_id,
        )
        attempt = await conn.fetchval(
            """insert into ops.email_attempts (message_id, attempt)
               select $1, coalesce(max(attempt), 0) + 1 from ops.email_attempts
                where message_id = $1 returning id""",
            message_id,
        )
    zoho_id: str | None = None
    problem: ZohoError | None = None
    try:
        sender = get_settings().email_from
        region, account, token = await access_token()
        try:
            zoho_id = await zoho.send(
                region, account, token, sender, m["to_address"], m["subject"], m["body_html"]
            )
        except ZohoError as e:
            if e.kind != "reconnect":
                raise
            # Zoho refused the token, so nothing was sent: renew it once and try again.
            region, account, token = await access_token(renew=True)
            zoho_id = await zoho.send(
                region, account, token, sender, m["to_address"], m["subject"], m["body_html"]
            )
    except ZohoError as e:
        problem = e
    except ApiError as e:  # disconnected in the meantime
        problem = ZohoError("refused", e.message)
    status = "sent" if problem is None else "failed"
    if problem and problem.kind == "unconfirmed":
        status = "unconfirmed"
    result = "sent" if problem is None else problem.kind.replace("reconnect", "refused")
    async with db.transaction() as conn:
        await conn.execute(
            """update ops.email_attempts
                  set result = $2, http_status = $3, error = $4, finished_at = now()
                where id = $1""",
            attempt,
            result,
            problem.status if problem else None,
            problem.message if problem else None,
        )
        await conn.execute(
            """update ops.email_messages
                  set status = $2, zoho_message_id = $3, last_error = $4,
                      sent_at = case when $2 = 'sent' then now() end
                where id = $1""",
            message_id,
            status,
            zoho_id,
            problem.message if problem else None,
        )
        if problem and problem.kind == "reconnect":
            await conn.execute(
                "update ops.email_connection set needs_reconnect = true, last_error = $1",
                problem.message,
            )
        elif problem is None:
            await conn.execute(
                "update ops.email_connection set needs_reconnect = false, last_error = null"
            )
        await write_audit(
            conn,
            actor,
            f"email.{status}",
            "email",
            message_id,
            after={"error": problem.message} if problem else None,
        )
    log.info("email.attempt", id=str(message_id), status=status)
    return status


def render(name: str, paragraphs: list[str], button: str, path: str) -> str:
    """The one layout every email uses. All text is escaped here."""
    url = escape(get_settings().web_base_url.rstrip("/") + path, quote=True)
    body = "".join(f'<p style="margin:0 0 14px">{escape(p)}</p>' for p in paragraphs)
    return (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.55;'
        'color:#1b2333;max-width:560px">'
        f'<p style="margin:0 0 14px">Hello {escape(name)},</p>{body}'
        f'<p style="margin:22px 0"><a href="{url}" style="background:#1f4fd8;color:#ffffff;'
        "padding:11px 20px;border-radius:6px;text-decoration:none;font-weight:bold;"
        f'display:inline-block">{escape(button)}</a></p>'
        '<p style="margin:22px 0 0;color:#5b6478;font-size:13px">Imperium, for Afroshine Global'
        "<br>Please answer in Imperium. Replies to this address are not read.</p></div>"
    )
