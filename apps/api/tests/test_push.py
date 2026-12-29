"""Phone alerts: the Web Push protocol, whose devices get what, and when.
A stand-in plays Google's and Apple's push services."""

# ruff: noqa: F401, F811 (shared fixtures are imported)

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.modules.notifications import push, webpush
from app.modules.notifications.webpush import b64, unb64
from tests.test_auth_users import founder_session, h
from tests.test_dailylog import sql as run_sql
from tests.test_hats_availability import staff
from tests.test_instruction_emails import DAY, at, tick

P = "/api/v1/push"


def sql(database: str, query: str, *args: Any) -> list[Any]:
    return list(run_sql(database, lambda c: c.fetch(query, *args)))


def test_encryption_matches_the_standard() -> None:
    """The worked example of RFC 8291, appendix A."""
    sender = ec.derive_private_key(
        int.from_bytes(unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
        ec.SECP256R1(),
    )
    out = webpush.encrypt(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg",
        salt=unb64("DGv6ra1nlYgDCS1FRnbzlw"),
        sender=sender,
    )
    assert b64(out) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIg"
        "Dll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVB"
        "St2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://web.push.apple.com/abc", True),
        ("https://updates.push.services.mozilla.com/wpush/v2/abc", True),
        ("https://wns2-par02p.notify.windows.com/w/?token=a", True),
        ("http://fcm.googleapis.com/abc", False),
        ("https://fcm.googleapis.com:8443/abc", False),
        ("https://fcm.googleapis.com@evil.example/abc", False),
        ("https://evil.example/fcm.googleapis.com", False),
        ("https://evilpush.apple.com/abc", False),
        ("https://169.254.169.254/latest", False),
    ],
)
def test_only_real_push_services(url: str, ok: bool) -> None:
    assert webpush.valid_endpoint(url) is ok


class Phone:
    """A browser that can read what is sent to it."""

    def __init__(self, name: str, host: str = "fcm.googleapis.com") -> None:
        self.endpoint = f"https://{host}/{name}"
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"

    @property
    def body(self) -> dict[str, str]:
        return {
            "endpoint": self.endpoint,
            "p256dh": b64(webpush._point(self.key.public_key())),
            "auth": b64(self.auth),
            "label": "Android phone",
        }

    def read(self, data: bytes) -> Any:
        salt, theirs, box = data[:16], data[21:86], data[86:]
        mine = webpush._point(self.key.public_key())
        shared = self.key.exchange(
            ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs)
        )
        ikm = webpush._hkdf(shared, self.auth, b"WebPush: info\0" + mine + theirs, 32)
        key = webpush._hkdf(ikm, salt, b"Content-Encoding: aes128gcm\0", 16)
        nonce = webpush._hkdf(ikm, salt, b"Content-Encoding: nonce\0", 12)
        return json.loads(AESGCM(key).decrypt(nonce, box, None).rstrip(b"\x02"))


class PushService:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 201

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.requests.append(r)
        return httpx.Response(self.status)

    def got(self, phone: Phone) -> list[Any]:
        return [phone.read(r.content) for r in self.requests if str(r.url) == phone.endpoint]


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Iterator[PushService]:
    monkeypatch.setenv("WEB_PUSH_KEY", "a long random text for tests")
    get_settings.cache_clear()
    s = PushService()
    monkeypatch.setattr(webpush, "transport", httpx.MockTransport(s))
    # Sent by the scheduler run only, so each test says when. wake() has its own test.
    monkeypatch.setattr(push, "wake", lambda: None)
    yield s


def switch_on(api: TestClient, tok: str, phone: Phone) -> None:
    r = api.post(f"{P}/devices", headers=h(tok), json=phone.body)
    assert r.status_code == 204, r.text


def alert(database: str, who: str, kind: str = "task.assigned", title: str = "Secret deal") -> str:
    rows = sql(
        database,
        """insert into core.notifications (recipient_id, kind, title)
           values ($1::uuid, $2, $3) returning id""",
        who,
        kind,
        title,
    )
    return str(rows[0]["id"])


def founder_id(database: str) -> str:
    return str(sql(database, "select id from core.users where role = 'founder'")[0]["id"])


def test_off_without_a_key(api: TestClient, database: str) -> None:
    f = founder_session(api)["access_token"]
    assert api.get(P, headers=h(f)).json() == {"configured": False, "public_key": None}
    phone = Phone("a")
    assert api.post(f"{P}/test", headers=h(f), json={"endpoint": phone.endpoint}).status_code == 409


def test_alert_reaches_the_phone_without_private_words(
    service: PushService, api: TestClient, database: str
) -> None:
    f = founder_session(api)["access_token"]
    abdul, a = staff(api, f, "Abdul")
    phone, other = Phone("abdul"), Phone("joy")
    _, j = staff(api, f, "Joy")
    alert(database, abdul, title="Before the phone was added")
    switch_on(api, a, phone)
    switch_on(api, j, other)
    n = alert(database, abdul)
    tick(api)
    assert service.got(phone) == [
        {"body": "You have a new task", "url": f"/open?alert={n}", "tag": n, "unread": 2}
    ]
    assert service.got(other) == []
    tick(api)  # never twice
    assert len(service.requests) == 1

    # The request is signed with the key the browser was given.
    r = service.requests[0]
    public = api.get(P, headers=h(a)).json()["public_key"]
    token, k = r.headers["authorization"].removeprefix("vapid t=").split(", k=")
    assert k == public
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(public))
    claims = jwt.decode(token, key, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"].startswith("https://")
    assert r.headers["content-encoding"] == "aes128gcm" and int(r.headers["ttl"]) > 0

    # Only its own person can open the alert.
    assert api.get(f"/api/v1/notifications/{n}", headers=h(a)).json()["title"] == "Secret deal"
    assert api.get(f"/api/v1/notifications/{n}", headers=h(j)).status_code == 404


def test_no_alert_text_repeats_a_title() -> None:
    assert push.text_for("task.anything_new") == "There is news on a task"
    assert push.text_for("a.kind.nobody.wrote.a.text.for") == push.OTHER


def test_staff_alerts_wait_for_working_hours(
    service: PushService, api: TestClient, database: str, at: Callable[..., None]
) -> None:
    f = founder_session(api)["access_token"]
    abdul, a = staff(api, f, "Abdul")
    phone, bimad = Phone("abdul"), Phone("bimad", "web.push.apple.com")
    switch_on(api, a, phone)
    switch_on(api, f, bimad)
    at(21)
    for _ in range(4):
        alert(database, abdul)
    alert(database, founder_id(database), "escalation")
    tick(api)
    assert service.got(phone) == []
    assert [m["body"] for m in service.got(bimad)] == ["A problem needs your attention"]
    at(8, "2026-12-24")
    tick(api)
    # What waited overnight arrives as one.
    assert [m["body"] for m in service.got(phone)] == ["You have 4 new alerts"]


def test_read_alerts_and_inactive_people(
    service: PushService, api: TestClient, database: str
) -> None:
    f = founder_session(api)["access_token"]
    abdul, a = staff(api, f, "Abdul")
    switch_on(api, a, Phone("abdul"))
    alert(database, abdul)
    assert api.post("/api/v1/notifications/read", headers=h(a), json={}).status_code == 204
    tick(api)
    alert(database, abdul)
    assert api.post(f"/api/v1/users/{abdul}/deactivate", headers=h(f)).status_code == 200
    tick(api)
    assert service.requests == []


def test_dead_and_failing_devices(service: PushService, api: TestClient, database: str) -> None:
    f = founder_session(api)["access_token"]
    abdul, a = staff(api, f, "Abdul")
    phone = Phone("abdul")
    switch_on(api, a, phone)
    alert(database, abdul)
    service.status = 503
    tick(api)
    assert sql(database, "select last_error from core.push_devices")[0]["last_error"] == "503"
    service.status = 201
    tick(api)  # tried again
    assert len(service.requests) == 2
    service.status = 410
    alert(database, abdul)
    tick(api)
    assert sql(database, "select 1 from core.push_devices") == []


def test_shared_phone_belongs_to_the_last_person(
    service: PushService, api: TestClient, database: str
) -> None:
    f = founder_session(api)["access_token"]
    abdul, a = staff(api, f, "Abdul")
    joy, j = staff(api, f, "Joy")
    phone = Phone("shared")
    switch_on(api, a, phone)
    switch_on(api, a, phone)  # the app opening again changes nothing
    n = alert(database, abdul)
    switch_on(api, j, phone)
    tick(api)
    assert service.requests == []
    # Abdul can neither remove it nor test it now.
    ref = {"endpoint": phone.endpoint}
    assert api.post(f"{P}/devices/remove", headers=h(a), json=ref).status_code == 204
    assert api.post(f"{P}/test", headers=h(a), json=ref).status_code == 404
    assert api.post(f"{P}/test", headers=h(j), json=ref).json() == {"sent": True, "error": None}
    assert api.post(f"{P}/devices/remove", headers=h(j), json=ref).status_code == 204
    assert sql(database, "select 1 from core.push_devices") == []
    events = sql(
        database, "select action from audit.events where action like 'push.%' order by seq"
    )
    assert [e["action"] for e in events] == [
        "push.device_added",
        "push.device_added",
        "push.device_removed",
    ]
    assert n


def test_bad_devices_are_refused(service: PushService, api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    good = Phone("x").body
    for bad in (
        {"endpoint": "https://evil.example/x"},
        {"p256dh": "AAAA"},
        {"auth": "AAAA"},
        {"p256dh": "é"},
    ):
        r = api.post(f"{P}/devices", headers=h(f), json={**good, **bad})
        assert r.status_code == 422, bad


def test_a_change_sends_at_once(
    monkeypatch: pytest.MonkeyPatch, api: TestClient, database: str
) -> None:
    """Without waiting for the scheduler: assigning a task alerts its owner."""
    monkeypatch.setenv("WEB_PUSH_KEY", "a long random text for tests")
    get_settings.cache_clear()
    s = PushService()
    monkeypatch.setattr(webpush, "transport", httpx.MockTransport(s))
    f = founder_session(api)["access_token"]
    abdul, a = staff(api, f, "Abdul")
    phone = Phone("abdul")
    switch_on(api, a, phone)
    r = api.post("/api/v1/tasks", headers=h(f), json={"title": "Send quote", "owner_id": abdul})
    assert r.status_code == 201, r.text

    async def finish() -> None:
        assert push._running is not None
        await push._running

    assert api.portal is not None
    api.portal.call(finish)
    assert [m["body"] for m in s.got(phone)] == ["You have a new task"]
