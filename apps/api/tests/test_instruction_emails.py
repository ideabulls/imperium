"""Zoho Mail, stage 2: Daily Instructions and special instructions by email.
A stand-in plays Zoho, and the clock is set to a working day."""

# ruff: noqa: F401, F811 (the shared Zoho fixture is imported)

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import clock
from app.modules.email import outbox
from tests.test_auth_users import h
from tests.test_dailylog import sql
from tests.test_email import E, FakeZoho, connected, fake, status
from tests.test_hats_availability import staff

I = "/api/v1/instructions"  # noqa: E741
TICK = {"x-tick-secret": "test-tick-secret"}
DAY = "2026-12-23"  # a Wednesday


@pytest.fixture(autouse=True)
def at(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    from app.modules.tasks import router as tasks

    def move(hour: int, day: str = DAY) -> None:
        now = datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=clock.WAT)
        monkeypatch.setattr(clock, "now_wat", lambda: now)
        monkeypatch.setattr(tasks, "now_wat", lambda: now)  # it holds its own reference

    move(11)
    # Only email is under test here, not the day's scheduled jobs.
    from app.jobs import runner

    async def nothing(*_: Any) -> int:
        return 0

    monkeypatch.setattr(runner, "enqueue_due", nothing)
    return move


def tick(api: TestClient) -> None:
    assert api.post("/internal/tick", headers=TICK).status_code == 200


def turn(api: TestClient, f: str, key: str, on: bool = True, only: str | None = None) -> Any:
    return api.put(f"{E}/switches/{key}", headers=h(f), json={"is_on": on, "only_user_id": only})


def all_on(api: TestClient, f: str) -> None:
    for key in ("automatic", "daily_instructions", "special_instructions"):
        assert turn(api, f, key).status_code == 200


def add(api: TestClient, f: str, who: str, text: str, kind: str = "focus") -> None:
    r = api.post(
        f"{I}/items", headers=h(f), json={"user_id": who, "text": text, "kind": kind, "day": DAY}
    )
    assert r.status_code == 201, r.text


def release(api: TestClient, f: str) -> None:
    assert api.post(f"{I}/release?day={DAY}", headers=h(f)).status_code == 200


def special(api: TestClient, f: str, who: list[str], draft: bool = False, **x: str) -> Any:
    body = {"user_ids": who, "subject": "Client visit", "text": "Call the client.", "draft": draft}
    return api.post(f"{I}/special", headers=h(f), json={**body, **x})


def mails(database: str) -> list[Any]:
    rows: list[Any] = sql(
        database,
        lambda c: c.fetch(
            "select * from ops.email_messages where category <> 'test' order by created_at"
        ),
    )
    return rows


def due_now(database: str) -> None:
    sql(database, lambda c: c.execute("update ops.email_messages set next_attempt_at = now()"))


def told(database: str) -> list[str]:
    rows = sql(
        database,
        lambda c: c.fetch("select title from core.notifications where kind = 'email.problem'"),
    )
    return [r["title"] for r in rows]


def test_everything_starts_off(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    assert {s["key"]: s["is_on"] for s in status(api, f)["switches"]} == {
        "automatic": False,
        "daily_instructions": False,
        "special_instructions": False,
        "new_tasks": False,
        "task_reminders": False,
        "overdue_tasks": False,
        "escalations": False,
        "missed_checkins": False,
        "chairman_brief": False,
        "weekly_report": False,
        "weekly_ideas": False,
    }
    add(api, f, queen, "Before")
    release(api, f)
    assert special(api, f, [queen]).status_code == 201
    tick(api)
    # one switch without the other sends nothing
    turn(api, f, "daily_instructions")
    add(api, f, queen, "Still before")
    tick(api)
    turn(api, f, "daily_instructions", False)
    turn(api, f, "automatic")
    add(api, f, queen, "Still before 2")
    tick(api)
    # and turning everything on does not send what happened earlier
    all_on(api, f)
    tick(api)
    assert fake.sent == [] and mails(database) == []
    assert turn(api, qt, "automatic").status_code == 403
    assert turn(api, f, "other").status_code == 404


def test_release_sends_the_exact_text_once(
    api: TestClient,
    fake: FakeZoho,
    database: str,
) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    joy, _ = staff(api, f, "Joy")
    all_on(api, f)
    add(api, f, queen, "Confirm <the> invoice & call back\nbefore noon")
    add(api, f, joy, "Plan the event")
    tick(api)
    assert fake.sent == []  # not released, so not approved
    release(api, f)
    tick(api)
    tick(api)
    assert sorted(m["toAddress"] for m in fake.sent) == ["joy@example.com", "queen@example.com"]
    q = next(m for m in fake.sent if m["toAddress"].startswith("queen"))
    assert q["subject"] == "Your Daily Instructions, Wednesday 23 December 2026"
    assert "Confirm &lt;the&gt; invoice &amp; call back<br>before noon" in q["content"]
    assert f'/instructions?day={DAY}"' in q["content"] and "Plan the event" not in q["content"]
    # Three additions between two runs go out as one email, marked.
    for n in range(3):
        add(api, f, queen, f"Extra {n}", "guidance")
    tick(api)
    tick(api)
    assert len(fake.sent) == 3
    assert fake.sent[2]["subject"].startswith("Added to your Daily Instructions")
    assert fake.sent[2]["content"].count("(added later)") == 3
    assert [m["status"] for m in mails(database)] == ["sent"] * 3


def test_two_runs_at_once_send_one(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    all_on(api, f)
    add(api, f, queen, "Once")
    release(api, f)

    async def both() -> None:
        await asyncio.gather(*(outbox.run() for _ in range(4)))

    assert api.portal is not None
    api.portal.call(both)
    assert len(fake.sent) == 1


def test_waits_for_working_hours_and_leave(
    api: TestClient,
    fake: FakeZoho,
    database: str,
    at: Callable[..., None],
) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    all_on(api, f)
    at(20)
    add(api, f, queen, "First")
    release(api, f)
    tick(api)
    add(api, f, queen, "Second")
    tick(api)
    at(11, "2026-12-26")  # Saturday
    tick(api)
    assert fake.sent == [] and mails(database) == []
    sql(
        database,
        lambda c: c.execute(
            """insert into core.leave_entries (user_id, kind, starts_on, ends_on, created_by)
               select $1::uuid, 'annual', '2026-12-24', '2026-12-24', id
                 from core.users where role = 'founder'""",
            queen,
        ),
    )
    at(9, "2026-12-24")
    tick(api)
    assert fake.sent == []
    at(9, "2026-12-29")
    tick(api)
    [m] = fake.sent
    assert "First" in m["content"] and "Second" in m["content"]
    assert m["subject"].startswith("Your Daily Instructions, Wednesday 23")


def test_trial_with_one_person(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    joy, _ = staff(api, f, "Joy")
    all_on(api, f)
    assert turn(api, f, "automatic", only=str(uuid4())).status_code == 422
    assert turn(api, f, "automatic", only=joy).json()["only_user_id"] == joy
    special(api, f, [queen, joy])
    tick(api)
    assert [m["toAddress"] for m in fake.sent] == ["joy@example.com"]
    turn(api, f, "automatic")  # now everyone, but not for what is past
    tick(api)
    assert len(fake.sent) == 1
    special(api, f, [queen, joy])
    tick(api)
    assert len(fake.sent) == 3


def test_retries_then_gives_up(
    api: TestClient,
    fake: FakeZoho,
    database: str,
) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    all_on(api, f)
    fake.on_send = lambda r: httpx.Response(429, json={"status": {"description": "Too many"}})
    special(api, f, [queen])
    waits = []
    for _ in range(4):
        tick(api)
        tick(api)  # not due yet, so nothing happens
        [m] = mails(database)
        assert m["status"] == "waiting"
        waits.append(
            sql(
                database,
                lambda c: c.fetchval(
                    """select round(extract(epoch from next_attempt_at - now()) / 60)::int
                         from ops.email_messages where category <> 'test'"""
                ),
            )
        )
        due_now(database)
    assert waits == [2, 10, 30, 120] and told(database) == []
    tick(api)
    [m] = mails(database)
    assert m["status"] == "failed"
    [title] = told(database)
    assert "was not sent to queen@example.com" in title
    # Bimad sends it again, once, and it works.
    fake.on_send = lambda r: None
    r = api.post(f"{E}/messages/{m['id']}/resend", headers=h(f))
    assert r.json()["status"] == "sent" and r.json()["attempts"] == 6 and len(fake.sent) == 1
    assert api.post(f"{E}/messages/{m['id']}/resend", headers=h(f)).status_code == 409
    assert api.post(f"{E}/messages/{uuid4()}/resend", headers=h(f)).status_code == 404


def test_refused_and_unconfirmed_are_not_retried(
    api: TestClient,
    fake: FakeZoho,
    database: str,
) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    all_on(api, f)
    calls: list[str] = []

    def refuse(r: httpx.Request) -> httpx.Response:
        calls.append("refused")
        return httpx.Response(400, json={"status": {"description": "Bad"}})

    def silent(r: httpx.Request) -> httpx.Response:
        calls.append("silent")
        raise httpx.ReadTimeout("slow")

    for answer in (refuse, silent):
        fake.on_send = answer
        special(api, f, [queen])
        tick(api)
        due_now(database)
        tick(api)
    assert calls == ["refused", "silent"]
    assert [m["status"] for m in mails(database)] == ["failed", "unconfirmed"]
    assert ["was not" in t or "may not" in t for t in told(database)] == [True, True]


def test_lost_permission_keeps_emails(
    api: TestClient,
    fake: FakeZoho,
    database: str,
) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    all_on(api, f)
    good = fake.refresh_answer
    fake.good_tokens, fake.refresh_answer = set(), {"error": "invalid_grant"}
    special(api, f, [queen])
    special(api, f, [queen])
    tick(api)
    tick(api)
    assert [m["status"] for m in mails(database)] == ["waiting", "waiting"]
    assert told(database) == ["Email has stopped: connect Zoho again in Settings"]
    assert status(api, f)["state"] == "reconnect"
    fake.good_tokens, fake.refresh_answer = {"access-1"}, good
    from tests.test_email import come_back, start

    assert come_back(api, start(api, f)) == "connected"
    due_now(database)
    tick(api)
    assert len(fake.sent) == 2


def test_waiting_email_is_checked_again(
    api: TestClient,
    fake: FakeZoho,
    database: str,
) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    joy, _ = staff(api, f, "Joy")
    all_on(api, f)
    fake.on_send = lambda r: httpx.Response(429, json={})
    special(api, f, [queen])
    tick(api)
    turn(api, f, "special_instructions", False)
    fake.on_send = lambda r: None
    due_now(database)
    tick(api)
    turn(api, f, "special_instructions")
    special(api, f, [joy])
    sql(
        database,
        lambda c: c.execute(
            """update core.notifications set created_at = now() - interval '6 days';
               update ops.email_switches set on_since = now() - interval '9 days'"""
        ),
    )
    tick(api)
    assert fake.sent == []
    rows = mails(database)
    assert [m["status"] for m in rows] == ["skipped", "skipped"]
    assert "switched off" in rows[0]["last_error"] and "too long" in rows[1]["last_error"]


def test_restart_while_sending(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    all_on(api, f)
    fake.on_send = lambda r: httpx.Response(429, json={})
    special(api, f, [queen])
    tick(api)
    fake.on_send = lambda r: None
    sql(
        database,
        lambda c: c.execute(
            """update ops.email_messages
                  set status = 'sending', next_attempt_at = now() - interval '6 minutes'"""
        ),
    )
    tick(api)
    assert mails(database)[0]["status"] == "unconfirmed" and fake.sent == []
    assert len(told(database)) == 1


def test_special_in_bimads_words(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    joy, jt = staff(api, f, "Joy")
    all_on(api, f)
    assert special(api, qt, [joy]).status_code == 403
    assert special(api, f, [str(uuid4())]).status_code == 422
    assert special(api, f, [queen]).json() == {"draft_id": None, "sent_to": 1}
    tick(api)
    assert fake.sent[0]["subject"] == "Special instruction: Client visit"
    assert "Call the client." in fake.sent[0]["content"]
    [mine] = api.get(f"{I}/special", headers=h(qt)).json()
    assert mine["text"] == "Call the client." and mine["read_at"] is None
    assert api.get(f"{I}/special", headers=h(jt)).json() == []
    path = f"{I}/special/{mine['id']}/read"
    assert api.post(path, headers=h(jt)).status_code == 404
    assert api.post(path, headers=h(qt)).json()["read_at"]
    assert api.get(f"{I}/special", headers=h(f)).json()[0]["read_at"]


def test_claude_words_wait_for_approval(
    api: TestClient,
    fake: FakeZoho,
    database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ai import gateway
    from app.modules.instructions.special import Wording

    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    joy, _ = staff(api, f, "Joy")
    all_on(api, f)
    # Claude is off in tests: nothing is saved, and Bimad is told what to do.
    r = special(api, f, [queen], draft=True)
    assert r.status_code == 409 and "own words" in r.json()["error"]["message"]

    prompts: list[str] = []

    async def fake_run(cap: str, system: str, prompt: str, schema: Any, **k: Any) -> Any:
        assert cap == "email.special"
        prompts.append(prompt)
        return gateway.AIResult(Wording(text="Please call the client."), "m", 1, None)

    monkeypatch.setattr(gateway, "run", fake_run)
    a = special(api, f, [queen, joy], draft=True).json()["draft_id"]
    b = special(api, f, [queen], draft=True).json()["draft_id"]
    assert "Joy, Queen" in prompts[0] and "Call the client." in prompts[0]
    tick(api)
    assert fake.sent == [] and api.get(f"{I}/special", headers=h(qt)).json() == []

    q = "/api/v1/queue"
    batch = api.post(f"{q}/batch-approve", headers=h(f), json={"ids": [a]})
    assert batch.status_code == 409
    body = {
        **{d["id"]: d["body"] for d in api.get(q, headers=h(f)).json()}[a],
        "text": "Call them today.",
    }
    ok = api.post(
        f"{q}/{a}/decide",
        headers=h(f),
        json={"decision": "approve", "edited_body": body, "mistake_type": "wording"},
    )
    assert ok.status_code == 200, ok.text
    no = {"decision": "reject", "reason": "Not needed", "mistake_type": "not_useful"}
    assert api.post(f"{q}/{b}/decide", headers=h(f), json=no).status_code == 200
    tick(api)
    assert len(fake.sent) == 2  # the approved one, to both; nothing for the rejected one
    assert all("Call them today." in m["content"] for m in fake.sent)
    assert len(prompts) == 2  # sending makes no Claude call


def test_samples_go_only_to_bimad(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    staff(api, f, "Queen")
    me = status(api, f)["test_goes_to"]
    for kind in ("daily_instructions", "special_instructions"):
        r = api.post(f"{E}/test", headers=h(f), json={"sample": kind})
        assert r.status_code == 200 and r.json()["status"] == "sent"
        sql(
            database,
            lambda c: c.execute(
                "update ops.email_messages set created_at = now() - interval '2 minutes'"
            ),
        )
    assert [m["toAddress"] for m in fake.sent] == [me, me]
    assert all(m["subject"].startswith("Sample: ") for m in fake.sent)
    assert api.post(f"{E}/test", headers=h(f), json={"sample": "x"}).status_code == 422


def test_an_older_day_can_be_read(api: TestClient, fake: FakeZoho, at: Callable[..., None]) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    add(api, f, queen, "Late release")
    release(api, f)
    at(9, "2026-12-24")
    assert api.get(f"{I}/today", headers=h(qt)).json()["sheet"] is None
    r = api.post(f"{I}/today/read?day={DAY}", headers=h(qt))
    assert r.status_code == 200 and r.json()["sheet"]["read_at"]
