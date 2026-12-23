"""Email settings, for Bimad only: connect Zoho, disconnect, send a test or a
sample to Bimad, switch automatic emails on and off, and send a failed one again."""

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.core import clock, db
from app.core.audit import Actor, write_audit
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.email import outbox, service, zoho
from app.modules.email.zoho import REGIONS, ZohoError

router = APIRouter(prefix="/email", tags=["email"])
log = structlog.get_logger()

STATE_MINUTES = 10
TEST_WAIT_SECONDS = 60

# A send that never finished (the service stopped half-way) may have gone out.
_LIST = """select m.id, m.category, m.to_address, m.subject,
                  case when m.status = 'sending'
                        and m.next_attempt_at < now() - interval '5 minutes'
                       then 'unconfirmed' else m.status end as status,
                  m.last_error, m.created_at, m.sent_at,
                  (select count(*) from ops.email_attempts a where a.message_id = m.id)::int
                    as attempts
             from ops.email_messages m"""


class EmailRow(BaseModel):
    id: UUID
    category: str
    to_address: str
    subject: str
    status: str
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None
    attempts: int


class RegionOption(BaseModel):
    key: str
    label: str


class Switch(BaseModel):
    key: str
    is_on: bool
    on_since: datetime | None
    only_user_id: UUID | None


class SwitchBody(BaseModel):
    is_on: bool
    only_user_id: UUID | None = None  # 'automatic' only: a trial with one person


class TestBody(BaseModel):
    sample: (
        Literal[
            "daily_instructions",
            "special_instructions",
            "new_tasks",
            "task_reminders",
            "overdue_tasks",
            "escalations",
            "missed_checkins",
            "chairman_brief",
            "weekly_report",
            "weekly_ideas",
        ]
        | None
    ) = None


class EmailStatus(BaseModel):
    state: str  # not_configured, not_connected, connected, reconnect
    missing: list[str]
    mailbox: str
    region: str | None
    connected_at: datetime | None
    last_error: str | None
    test_goes_to: str
    regions: list[RegionOption]
    recent: list[EmailRow]
    switches: list[Switch]


class ConnectBody(BaseModel):
    region: str


class ConnectResult(BaseModel):
    url: str


class DisconnectResult(BaseModel):
    revoked: bool


@router.get("/status", response_model=EmailStatus)
async def status(user: Founder) -> EmailStatus:
    async with db.connection() as conn:
        c = await conn.fetchrow(
            """select region, connected_at, needs_reconnect, last_error,
                      refresh_token_enc is not null as connected from ops.email_connection"""
        )
        rows = await conn.fetch(_LIST + " order by m.created_at desc limit 20")
        switches = await conn.fetch("select * from ops.email_switches order by key")
    missing = service.missing_settings()
    if missing:
        state = "not_configured"
    elif not c["connected"]:
        state = "not_connected"
    else:
        state = "reconnect" if c["needs_reconnect"] else "connected"
    return EmailStatus(
        state=state,
        missing=missing,
        mailbox=get_settings().email_from,
        region=REGIONS[c["region"]].label if c["region"] else None,
        connected_at=c["connected_at"],
        last_error=c["last_error"],
        test_goes_to=user.email,
        regions=[RegionOption(key=k, label=r.label) for k, r in REGIONS.items()],
        recent=[EmailRow(**dict(r)) for r in rows],
        switches=[Switch(**outbox.as_dict(r)) for r in switches],
    )


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


@router.post("/connect", response_model=ConnectResult)
async def connect(body: ConnectBody, user: Founder, request: Request) -> ConnectResult:
    client_id, _ = service.client()
    if body.region not in REGIONS:
        raise ApiError(422, "invalid", "Choose one of the listed Zoho regions")
    state = secrets.token_urlsafe(32)
    async with db.transaction() as conn:
        await conn.execute(
            """update ops.email_connection
                  set state_hash = $1, state_region = $2, state_user_id = $3,
                      state_expires_at = $4""",
            _hash(state),
            body.region,
            user.id,
            clock.now_wat() + timedelta(minutes=STATE_MINUTES),
        )
        await write_audit(
            conn,
            user.actor(request),
            "email.connect_started",
            "email_connection",
            after={"region": body.region},
        )
    return ConnectResult(
        url=zoho.authorize_url(body.region, client_id, get_settings().zoho_redirect_uri, state)
    )


def _back(result: str) -> RedirectResponse:
    """To the Settings screen. Only fixed words travel in the address."""
    base = get_settings().web_base_url.rstrip("/")
    return RedirectResponse(f"{base}/settings?{urlencode({'email': result})}", status_code=303)


@router.get("/zoho/callback", include_in_schema=False)
async def callback(request: Request) -> RedirectResponse:
    """Zoho sends Bimad's browser here. There is no Imperium session on this
    address, so the single-use state is what proves Bimad started it."""
    q = request.query_params
    state = q.get("state", "")
    async with db.transaction() as conn:
        c = await conn.fetchrow(
            """with old as (select * from ops.email_connection for update)
               update ops.email_connection e
                  set state_hash = null, state_region = null, state_user_id = null,
                      state_expires_at = null
                 from old where old.state_hash = $1
               returning old.state_region, old.state_user_id, old.state_expires_at""",
            _hash(state),
        )
    if not state or c is None or c["state_expires_at"] < clock.now_wat():
        return _back("expired")
    if q.get("error") or not q.get("code"):
        return _back("declined")
    region = c["state_region"]
    if server := q.get("accounts-server"):
        # Zoho names the region the account really lives in.
        found = zoho.region_of(server)
        if found is None:
            log.warning("email.unknown_region")
            return _back("region")
        region = found

    s = get_settings()
    actor = Actor(type="user", id=c["state_user_id"], role="founder")
    t: zoho.Tokens | None = None
    try:
        client_id, secret = service.client()
        t = await zoho.exchange_code(region, client_id, secret, s.zoho_redirect_uri, q["code"])
        if t.refresh is None:
            raise ZohoError("refused", "Zoho did not give a lasting permission")
        account = await zoho.find_mailbox(region, t.access, s.email_from)
    except (ZohoError, ApiError) as e:
        if t and t.refresh:
            await zoho.revoke(region, t.refresh)
        async with db.transaction() as conn:
            await conn.execute("update ops.email_connection set last_error = $1", e.message)
            await write_audit(
                conn, actor, "email.connect_failed", "email_connection", after={"error": e.message}
            )
        return _back("failed")
    if account is None:
        await zoho.revoke(region, t.refresh)
        async with db.transaction() as conn:
            await write_audit(conn, actor, "email.wrong_mailbox", "email_connection")
        return _back("wrong_mailbox")
    async with db.transaction() as conn:
        await conn.execute(
            """update ops.email_connection
                  set region = $1, mailbox = $2, account_id = $3, refresh_token_enc = $4,
                      access_token_enc = $5, access_expires_at = $6, connected_by = $7,
                      connected_at = now(), needs_reconnect = false, last_error = null""",
            region,
            s.email_from,
            account,
            service.seal(t.refresh),
            service.seal(t.access),
            clock.now_wat() + timedelta(seconds=t.expires_in),
            c["state_user_id"],
        )
        await write_audit(
            conn,
            actor,
            "email.connected",
            "email_connection",
            after={"mailbox": s.email_from, "region": region},
        )
    return _back("connected")


@router.post("/disconnect", response_model=DisconnectResult)
async def disconnect(user: Founder, request: Request) -> DisconnectResult:
    async with db.transaction() as conn:
        c = await conn.fetchrow(
            """with old as (select * from ops.email_connection for update)
               update ops.email_connection e
                  set region = null, mailbox = null, account_id = null, refresh_token_enc = null,
                      access_token_enc = null, access_expires_at = null, connected_by = null,
                      connected_at = null, needs_reconnect = false, last_error = null,
                      state_hash = null, state_region = null, state_user_id = null,
                      state_expires_at = null
                 from old returning old.region, old.refresh_token_enc"""
        )
        if c["refresh_token_enc"] is None:
            raise ApiError(409, "not_connected", "Zoho is not connected")
        await write_audit(conn, user.actor(request), "email.disconnected", "email_connection")
    try:
        revoked = await zoho.revoke(c["region"], service.unseal(c["refresh_token_enc"]))
    except ZohoError:
        revoked = False
    return DisconnectResult(revoked=revoked)


@router.post("/test", response_model=EmailRow)
async def send_test(user: Founder, request: Request, body: TestBody | None = None) -> EmailRow:
    """One email to the address on Bimad's own account; no other can be given."""
    service.client()
    now = clock.now_wat()
    mid = uuid4()
    if body and body.sample:
        mail = outbox.sample(body.sample, user.full_name)
        subject, html = mail.subject, mail.html
    else:
        subject = f"Imperium test email, {now:%d %b %Y %H:%M}"
        html = service.render(
            user.full_name,
            [
                "This is a test. Imperium can now send email from this address through Zoho Mail.",
                f"You asked for it on {now:%A %d %B %Y at %H:%M} (West Africa Time). "
                "It went only to you.",
                "Please check that this email is in your inbox and not in spam, and that the "
                "button opens Imperium.",
            ],
            "Open Imperium",
            "/settings",
        )
    async with db.transaction() as conn:
        # The lock makes a double click wait, and then see the first email.
        c = await conn.fetchrow("select refresh_token_enc from ops.email_connection for update")
        if c["refresh_token_enc"] is None:
            raise ApiError(409, "not_connected", "Connect Zoho first")
        if await conn.fetchval(
            """select 1 from ops.email_messages
                where category = 'test' and status <> 'failed'
                  and created_at > now() - make_interval(secs => $1)""",
            TEST_WAIT_SECONDS,
        ):
            raise ApiError(409, "just_sent", "A test email was just sent. Wait a minute first.")
        await conn.execute(
            """insert into ops.email_messages (id, category, dedupe_key, recipient_id, to_address,
                   subject, body_html, status, created_by)
               values ($1, 'test', $2, $3, $4, $5, $6, 'sending', $3)""",
            mid,
            f"test:{mid}",
            user.id,
            user.email,
            subject,
            html,
        )
        await write_audit(conn, user.actor(request), "email.test_requested", "email", mid)
    await service.deliver(mid, user.actor(request))
    return await _row(mid)


async def _row(message_id: UUID) -> EmailRow:
    async with db.connection() as conn:
        r = await conn.fetchrow(_LIST + " where m.id = $1", message_id)
    if r is None:
        raise ApiError(404, "not_found", "No such email")
    return EmailRow(**dict(r))


@router.post("/messages/{message_id}/resend", response_model=EmailRow)
async def resend(message_id: UUID, user: Founder, request: Request) -> EmailRow:
    await _row(message_id)
    if not await outbox.ready():
        raise ApiError(409, "not_connected", "Connect Zoho first")
    await outbox.close_stuck()
    if not await outbox.resend(message_id, user.actor(request)):
        raise ApiError(409, "not_failed", "Only a failed or unconfirmed email can be sent again")
    return await _row(message_id)


@router.put("/switches/{key}", response_model=Switch)
async def switch(key: str, body: SwitchBody, user: Founder, request: Request) -> Switch:
    """Turning something on never emails what happened before that moment."""
    only = body.only_user_id if key == outbox.AUTOMATIC else None
    if body.is_on and not await outbox.ready():
        raise ApiError(409, "not_connected", "Connect Zoho first")
    async with db.transaction() as conn:
        old = await conn.fetchrow("select * from ops.email_switches where key = $1 for update", key)
        if old is None:
            raise ApiError(404, "not_found", "No such switch")
        if only and not await conn.fetchval(
            "select 1 from core.users where id = $1 and status = 'active'",
            only,
        ):
            raise ApiError(422, "invalid_user", "Choose an active person")
        new = await conn.fetchrow(
            """update ops.email_switches
                  set is_on = $2, only_user_id = $3, changed_by = $4, changed_at = now(),
                      on_since = case when not $2 then null
                                      when is_on and only_user_id is not distinct from $3
                                      then on_since else now() end
                where key = $1 returning *""",
            key,
            body.is_on,
            only,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "email.switch_changed",
            "email_switch",
            before={"key": key, "on": old["is_on"], "only": str(old["only_user_id"] or "")},
            after={"key": key, "on": new["is_on"], "only": str(new["only_user_id"] or "")},
        )
    return Switch(**outbox.as_dict(new))
