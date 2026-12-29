"""In-app notifications, and the devices each person receives them on."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import SignedIn
from app.modules.notifications import push, webpush

router = APIRouter(prefix="/notifications", tags=["notifications"])


class Notification(BaseModel):
    id: UUID
    kind: str
    record_type: str | None
    record_id: UUID | None
    title: str
    read_at: datetime | None
    created_at: datetime


class Inbox(BaseModel):
    unread: int
    items: list[Notification]


class ReadBody(BaseModel):
    ids: list[UUID] | None = None  # None marks everything read


@router.get("", response_model=Inbox)
async def inbox(user: SignedIn) -> Inbox:
    async with db.connection() as conn:
        unread = await conn.fetchval(
            "select count(*) from core.notifications where recipient_id = $1 and read_at is null",
            user.id,
        )
        rows = await conn.fetch(
            """select id, kind, record_type, record_id, title, read_at, created_at
                 from core.notifications where recipient_id = $1
                order by created_at desc limit 40""",
            user.id,
        )
    return Inbox(unread=unread, items=[Notification(**dict(r)) for r in rows])


@router.get("/{notification_id}", response_model=Notification)
async def one(notification_id: UUID, user: SignedIn) -> Notification:
    async with db.connection() as conn:
        r = await conn.fetchrow(
            """select id, kind, record_type, record_id, title, read_at, created_at
                 from core.notifications where id = $1 and recipient_id = $2""",
            notification_id,
            user.id,
        )
    if r is None:
        raise ApiError(404, "not_found", "No such alert")
    return Notification(**dict(r))


@router.post("/read", status_code=204)
async def mark_read(body: ReadBody, user: SignedIn) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            """update core.notifications set read_at = now()
                where recipient_id = $1 and read_at is null
                  and ($2::uuid[] is null or id = any($2))""",
            user.id,
            body.ids,
        )


devices_router = APIRouter(prefix="/push", tags=["notifications"])
MAX_DEVICES = 10


class PushStatus(BaseModel):
    configured: bool
    public_key: str | None


class Device(BaseModel):
    endpoint: str = Field(max_length=2000)
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=60)
    label: str = Field(min_length=1, max_length=60)


class DeviceRef(BaseModel):
    endpoint: str = Field(max_length=2000)


class TestResult(BaseModel):
    sent: bool
    error: str | None


@devices_router.get("", response_model=PushStatus)
async def push_status(user: SignedIn) -> PushStatus:
    on = webpush.configured()
    return PushStatus(configured=on, public_key=webpush.public_key() if on else None)


@devices_router.post("/devices", status_code=204)
async def add_device(body: Device, user: SignedIn, request: Request) -> None:
    """Sent when alerts are switched on, and again each time the app opens, so a
    shared phone always belongs to whoever signed in last."""
    if not webpush.valid_endpoint(body.endpoint) or not webpush.valid_keys(body.p256dh, body.auth):
        raise ApiError(422, "bad_device", "This browser's alert address is not supported")
    async with db.transaction() as conn:
        owner = await conn.fetchval(
            "select user_id from core.push_devices where endpoint = $1 for update", body.endpoint
        )
        device_id = await conn.fetchval(
            """insert into core.push_devices as d (user_id, endpoint, p256dh, auth, label)
               values ($1, $2, $3, $4, $5)
               on conflict (endpoint) do update
                 set user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth,
                     label = excluded.label,
                     created_at = case when d.user_id = excluded.user_id then d.created_at
                                       else now() end
               returning id""",
            user.id,
            body.endpoint,
            body.p256dh,
            body.auth,
            body.label,
        )
        if owner == user.id:
            return
        await conn.execute(
            """delete from core.push_devices where id in (
                 select id from core.push_devices where user_id = $1
                  order by created_at desc, id offset $2)""",
            user.id,
            MAX_DEVICES,
        )
        await write_audit(
            conn,
            user.actor(request),
            "push.device_added",
            "push_device",
            device_id,
            after={"label": body.label},
        )


@devices_router.post("/devices/remove", status_code=204)
async def remove_device(body: DeviceRef, user: SignedIn, request: Request) -> None:
    async with db.transaction() as conn:
        r = await conn.fetchrow(
            """delete from core.push_devices where endpoint = $1 and user_id = $2
               returning id, label""",
            body.endpoint,
            user.id,
        )
        if r:
            await write_audit(
                conn,
                user.actor(request),
                "push.device_removed",
                "push_device",
                r["id"],
                before={"label": r["label"]},
            )


@devices_router.post("/test", response_model=TestResult)
async def send_test(body: DeviceRef, user: SignedIn) -> TestResult:
    """A test alert to the device it was asked from, at any hour."""
    if not webpush.configured():
        raise ApiError(409, "not_configured", "Phone alerts are not set up on the server yet")
    async with db.connection() as conn:
        d = await conn.fetchrow(
            "select * from core.push_devices where endpoint = $1 and user_id = $2",
            body.endpoint,
            user.id,
        )
    if d is None:
        raise ApiError(404, "not_found", "Switch alerts on for this device first")
    r = await push.deliver(
        d, {"body": "Alerts work on this device", "url": "/open", "tag": "imperium-test"}
    )
    return TestResult(sent=r.ok, error=None if r.ok else r.error)
