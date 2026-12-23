"""Zoho Mail, stage 1: connecting, the mailbox check, the test email, and what
happens when Zoho refuses, is slow or can't be reached. A stand-in plays Zoho."""

import json
import logging
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.logging import HideQuery
from app.modules.email import zoho
from tests.test_auth_users import founder_session, h
from tests.test_dailylog import sql
from tests.test_hats_availability import staff

E = "/api/v1/email"
MAILBOX = "imperium@afroshineglobal.com"


class FakeZoho:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.main_address = MAILBOX
        self.good_tokens = {"access-1"}
        self.refresh_answer: dict[str, Any] = {"access_token": "access-2", "expires_in": 3600}
        self.on_send: Callable[[httpx.Request], httpx.Response | None] = lambda r: None

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.requests.append(r)
        path = r.url.path
        if path == "/oauth/v2/token":
            form = parse_qs(r.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                return httpx.Response(
                    200,
                    json={
                        "access_token": "access-1",
                        "refresh_token": "refresh-1",
                        "expires_in": 3600,
                    },
                )
            if "access_token" in self.refresh_answer:
                self.good_tokens = {self.refresh_answer["access_token"]}
            return httpx.Response(200, json=self.refresh_answer)
        if path == "/oauth/v2/token/revoke":
            return httpx.Response(200, json={"status": "success"})
        if r.headers["authorization"].removeprefix("Zoho-oauthtoken ") not in self.good_tokens:
            return httpx.Response(401, json={"data": {"errorCode": "INVALID_OAUTHTOKEN"}})
        if path == "/api/accounts":
            return httpx.Response(
                200,
                json={
                    "status": {"code": 200},
                    "data": [
                        {"accountId": "9", "type": "IMAP_ACCOUNT", "primaryEmailAddress": MAILBOX},
                        {
                            "accountId": "77",
                            "type": "ZOHO_ACCOUNT",
                            "primaryEmailAddress": self.main_address,
                            # an alias must not be enough
                            "emailAddress": [{"mailId": MAILBOX, "isAlias": True}],
                        },
                    ],
                },
            )
        assert path == "/api/accounts/77/messages"
        special = self.on_send(r)
        if special is not None:
            return special
        self.sent.append(json.loads(r.content))
        return httpx.Response(200, json={"status": {"code": 200}, "data": {"messageId": "m-1"}})


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeZoho]:
    monkeypatch.setenv("ZOHO_CLIENT_ID", "client-id")
    monkeypatch.setenv("ZOHO_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("ZOHO_TOKEN_KEY", "a long random key for tests")
    get_settings.cache_clear()
    f = FakeZoho()
    monkeypatch.setattr(zoho, "transport", httpx.MockTransport(f))
    yield f
    get_settings.cache_clear()


def start(api: TestClient, token: str, region: str = "us") -> str:
    r = api.post(f"{E}/connect", headers=h(token), json={"region": region})
    assert r.status_code == 200, r.text
    return parse_qs(urlparse(r.json()["url"]).query)["state"][0]


def come_back(api: TestClient, state: str, **extra: str) -> str:
    q = {"state": state, "code": "one-time", "accounts-server": "https://accounts.zoho.com"}
    r = api.get(f"{E}/zoho/callback", params={**q, **extra}, follow_redirects=False)
    assert r.status_code == 303
    base, _, result = r.headers["location"].partition("/settings?email=")
    assert base == get_settings().web_base_url
    return result


def connected(api: TestClient) -> str:
    f: str = founder_session(api)["access_token"]
    assert come_back(api, start(api, f)) == "connected"
    return f


def status(api: TestClient, token: str) -> dict[str, Any]:
    r: dict[str, Any] = api.get(f"{E}/status", headers=h(token)).json()
    return r


def allow_another(database: str) -> None:
    sql(
        database,
        lambda c: c.execute(
            "update ops.email_messages set created_at = created_at - interval '2 minutes'"
        ),
    )


def test_off_until_configured(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    s = status(api, f)
    assert s["state"] == "not_configured"
    assert s["missing"] == ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_TOKEN_KEY"]
    for path, body in (("connect", {"region": "us"}), ("test", None)):
        r = api.post(f"{E}/{path}", headers=h(f), json=body)
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_configured"


def test_only_bimad(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    _, queen = staff(api, f, "Queen", is_coordinator=True)
    assert api.get(f"{E}/status", headers=h(queen)).status_code == 403
    for path in ("connect", "disconnect", "test"):
        assert api.post(f"{E}/{path}", headers=h(queen), json={"region": "us"}).status_code == 403
    assert api.post(f"{E}/test").status_code == 401
    assert fake.sent == []


def test_authorize_address(api: TestClient, fake: FakeZoho) -> None:
    f = founder_session(api)["access_token"]
    url = api.post(f"{E}/connect", headers=h(f), json={"region": "eu"}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://accounts.zoho.eu/oauth/v2/auth?")
    assert q["scope"] == ["ZohoMail.messages.CREATE,ZohoMail.accounts.READ"]
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    assert "client-secret" not in url
    bad = api.post(f"{E}/connect", headers=h(f), json={"region": "https://evil.example"})
    assert bad.status_code == 422


def test_connect_and_send(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    s = status(api, f)
    assert s["state"] == "connected" and s["mailbox"] == MAILBOX and "zoho.com" in s["region"]
    r = api.post(f"{E}/test", headers=h(f))
    assert r.status_code == 200 and r.json()["status"] == "sent" and r.json()["attempts"] == 1
    [mail] = fake.sent
    assert mail["fromAddress"] == MAILBOX and mail["toAddress"] == s["test_goes_to"]
    assert f'href="{get_settings().web_base_url}/settings"' in mail["content"]

    # Double click: the second press sends nothing.
    again = api.post(f"{E}/test", headers=h(f))
    assert again.status_code == 409 and len(fake.sent) == 1

    # Tokens are encrypted at rest and appear in no answer, export or audit record.
    row = sql(database, lambda c: c.fetchrow("select * from ops.email_connection"))
    assert row["account_id"] == "77"
    audit = sql(database, lambda c: c.fetch("select action, after::text from audit.events"))
    assert {"email.connected", "email.test_requested", "email.sent"} <= {a["action"] for a in audit}
    export = api.get("/api/v1/export", headers=h(f)).text
    assert "Imperium test email" in export
    for text in (str(dict(row)), str(audit), export, json.dumps(status(api, f))):
        for secret in ("access-1", "refresh-1", "client-secret"):
            assert secret not in text


def test_state_is_single_use_and_expires(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = founder_session(api)["access_token"]
    assert come_back(api, "") == "expired"
    assert come_back(api, "forged") == "expired"
    state = start(api, f)
    assert come_back(api, "forged") == "expired"  # and the real one still works
    assert come_back(api, state) == "connected"
    assert come_back(api, state) == "expired"
    old = start(api, f)
    sql(
        database,
        lambda c: c.execute(
            "update ops.email_connection set state_expires_at = now() - interval '1 second'"
        ),
    )
    calls = len(fake.requests)
    assert come_back(api, old) == "expired"
    assert len(fake.requests) == calls  # nothing went to Zoho


def test_unknown_region_never_gets_the_secret(api: TestClient, fake: FakeZoho) -> None:
    f = founder_session(api)["access_token"]
    for server in ("https://evil.example", "https://accounts.zoho.com.evil.example"):
        assert come_back(api, start(api, f), **{"accounts-server": server}) == "region"
    assert fake.requests == [] and status(api, f)["state"] == "not_connected"


def test_zoho_names_the_real_region(api: TestClient, fake: FakeZoho) -> None:
    f = founder_session(api)["access_token"]
    server = {"accounts-server": "https://accounts.zoho.in"}
    assert come_back(api, start(api, f, "us"), **server) == "connected"
    assert {r.url.host for r in fake.requests} == {"accounts.zoho.in", "mail.zoho.in"}


def test_wrong_mailbox_is_refused(api: TestClient, fake: FakeZoho) -> None:
    f = founder_session(api)["access_token"]
    fake.main_address = "someone@afroshineglobal.com"
    assert come_back(api, start(api, f)) == "wrong_mailbox"
    assert status(api, f)["state"] == "not_connected"
    assert fake.requests[-1].url.path == "/oauth/v2/token/revoke"


def test_declined(api: TestClient, fake: FakeZoho) -> None:
    f = founder_session(api)["access_token"]
    assert come_back(api, start(api, f), error="access_denied") == "declined"
    assert fake.requests == []


def test_expired_token_is_renewed_once(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    fake.good_tokens = set()  # Zoho dropped the saved access token early
    r = api.post(f"{E}/test", headers=h(f)).json()
    assert r["status"] == "sent" and len(fake.sent) == 1


def test_withdrawn_permission_asks_to_reconnect(
    api: TestClient, fake: FakeZoho, database: str
) -> None:
    f = connected(api)
    fake.good_tokens = set()
    fake.refresh_answer = {"error": "invalid_code"}
    r = api.post(f"{E}/test", headers=h(f)).json()
    assert r["status"] == "failed" and "permission" in r["last_error"]
    assert status(api, f)["state"] == "reconnect"
    fake.good_tokens = {"access-1"}
    assert come_back(api, start(api, f)) == "connected"
    assert status(api, f)["state"] == "connected"


def _raise(e: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def go(_: httpx.Request) -> httpx.Response:
        raise e

    return go


@pytest.mark.parametrize(
    ("answer", "expected", "result"),
    [
        (_raise(httpx.ConnectError("x")), "failed", "temporary"),
        (_raise(httpx.ReadTimeout("x")), "unconfirmed", "unconfirmed"),
        (lambda _: httpx.Response(502, text="<html>"), "unconfirmed", "unconfirmed"),
        (lambda _: httpx.Response(200, text="<html>"), "unconfirmed", "unconfirmed"),
        (lambda _: httpx.Response(500, json={"status": {"code": 500}}), "failed", "temporary"),
        (lambda _: httpx.Response(429, json={}), "failed", "temporary"),
        (
            lambda _: httpx.Response(
                400,
                json={"status": {"code": 400, "description": "Bad"}, "data": {"moreInfo": "why"}},
            ),
            "failed",
            "refused",
        ),
    ],
)
def test_failures(
    api: TestClient,
    fake: FakeZoho,
    database: str,
    answer: Callable[[httpx.Request], httpx.Response],
    expected: str,
    result: str,
) -> None:
    f = connected(api)
    fake.on_send = answer
    r = api.post(f"{E}/test", headers=h(f)).json()
    assert r["status"] == expected and r["last_error"]
    a = sql(database, lambda c: c.fetchrow("select * from ops.email_attempts"))
    assert a["result"] == result and a["finished_at"] is not None
    # An unconfirmed email blocks a quick repeat; a failed one can be tried again.
    fake.on_send = lambda _: None
    again = api.post(f"{E}/test", headers=h(f))
    assert again.status_code == (409 if expected == "unconfirmed" else 200)
    allow_another(database)
    assert api.post(f"{E}/test", headers=h(f)).json()["status"] == "sent"


def test_interrupted_send_shows_as_not_confirmed(
    api: TestClient, fake: FakeZoho, database: str
) -> None:
    f = connected(api)
    api.post(f"{E}/test", headers=h(f))
    sql(
        database,
        lambda c: c.execute(
            """update ops.email_messages
                  set status = 'sending', next_attempt_at = now() - interval '6 minutes'"""
        ),
    )
    assert status(api, f)["recent"][0]["status"] == "unconfirmed"


def test_disconnect(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    assert api.post(f"{E}/disconnect", headers=h(f)).json() == {"revoked": True}
    row = sql(database, lambda c: c.fetchrow("select * from ops.email_connection"))
    assert [k for k, v in dict(row).items() if v not in (None, False)] == ["id"]
    assert api.post(f"{E}/test", headers=h(f)).json()["error"]["code"] == "not_connected"
    assert api.post(f"{E}/disconnect", headers=h(f)).status_code == 409


def test_nothing_is_sent_by_the_scheduler(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    staff(api, f, "Abdul")
    r = api.post("/internal/tick", headers={"x-tick-secret": "test-tick-secret"})
    assert r.status_code == 200 and fake.sent == []


def test_access_log_hides_the_code() -> None:
    args = ("1.2.3.4", "GET", "/api/v1/email/zoho/callback?code=secret&state=x", "1.1", 303)
    rec = logging.LogRecord("uvicorn.access", 20, "", 0, '%s "%s %s HTTP/%s" %d', args, None)
    HideQuery().filter(rec)
    assert "secret" not in rec.getMessage() and "/zoho/callback" in rec.getMessage()
