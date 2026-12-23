"""Zoho Mail, stage 3: tasks, reminders, overdue tasks, escalations and missed
check-ins by email, the delay form, and Claude's exceptions."""

# ruff: noqa: F401, F811 (shared fixtures are imported)

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.jobs import handlers
from app.modules.email import outbox
from app.modules.escalations.engine import evaluate
from tests.test_auth_users import h
from tests.test_dailylog import sql
from tests.test_email import E, FakeZoho, connected, fake, status
from tests.test_hats_availability import staff
from tests.test_instruction_emails import DAY, at, due_now, mails, tick, turn

T = "/api/v1/tasks"
KINDS = ("new_tasks", "task_reminders", "overdue_tasks", "escalations", "missed_checkins")


def on(api: TestClient, f: str, *keys: str) -> None:
    for key in ("automatic", *(keys or KINDS)):
        assert turn(api, f, key).status_code == 200


def task(api: TestClient, f: str, who: str, title: str = "Send quote", **x: Any) -> Any:
    r = api.post(T, headers=h(f), json={"title": title, "owner_id": who, **x})
    assert r.status_code == 201, r.text
    return r.json()


def act(api: TestClient, tok: str, t: Any, action: str, **x: Any) -> Any:
    r = api.post(f"{T}/{t['id']}/actions", headers=h(tok), json={"action": action, **x})
    assert r.status_code == 200, r.text
    return r.json()


def late_eval(api: TestClient, day: str) -> None:
    assert api.portal is not None
    api.portal.call(evaluate, date.fromisoformat(day))


def job(api: TestClient, kind: str, day: str) -> str:
    assert api.portal is not None
    return str(api.portal.call(handlers.HANDLERS[kind], {"day": day}))


def to(fake: FakeZoho, name: str) -> list[Any]:
    return [m for m in fake.sent if m["toAddress"].startswith(name)]


def delay(api: TestClient, tok: str, t: Any, new: str = "2026-12-30", **x: Any) -> Any:
    body = {"reason": "The supplier is late", "progress": "Half done", "revised_due_on": new}
    return api.post(f"{T}/{t['id']}/delay", headers=h(tok), json={**body, **x})


def test_off_sends_nothing(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    turn(api, f, "automatic")
    task(api, f, queen, due_on="2026-12-24")
    late_eval(api, "2026-12-29")
    assert job(api, "reminders.due_soon", DAY) == "switched off"
    tick(api)
    on(api, f)
    tick(api)
    assert fake.sent == [] and mails(database) == []


def test_new_tasks_join_and_drop_when_answered(api: TestClient, fake: FakeZoho) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    joy, _ = staff(api, f, "Joy")
    on(api, f)
    a = task(api, f, queen, "Send <the> quote", due_on="2026-12-30", definition_of_done="Sent")
    b = task(api, f, queen, "Book the hall")
    act(api, qt, task(api, f, queen, "Already taken"), "acknowledge")
    task(api, f, joy, "Plan")
    tick(api)
    tick(api)
    [q] = to(fake, "queen")
    assert q["subject"] == "2 new tasks for you"
    assert "Send &lt;the&gt; quote" in q["content"] and "Already taken" not in q["content"]
    assert f"/tasks/{a['id']}" in q["content"] and f"/tasks/{b['id']}" in q["content"]
    [j] = to(fake, "joy")
    assert j["subject"].startswith("New task: Task #") and "No due date." in j["content"]
    assert len(fake.sent) == 2


def test_waiting_email_is_dropped_when_done(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    on(api, f)
    fake.on_send = lambda r: httpx.Response(429, json={})
    t = task(api, f, queen)
    tick(api)
    act(api, qt, t, "acknowledge")
    fake.on_send = lambda r: None
    due_now(database)
    tick(api)
    [m] = mails(database)
    assert fake.sent == [] and (m["status"], m["last_error"]) == ("skipped", "No longer needed")


def test_overdue_once_then_the_delay_form(
    api: TestClient, fake: FakeZoho, database: str, at: Callable[..., None]
) -> None:
    f = connected(api)
    abdul, bt = staff(api, f, "Abdul")
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    on(api, f, "overdue_tasks", "escalations")
    t = task(api, f, abdul, due_on="2026-12-23")
    act(api, bt, t, "acknowledge")
    at(9, "2026-12-24")
    late_eval(api, "2026-12-24")
    tick(api)
    [m] = fake.sent
    assert m["toAddress"].startswith("abdul") and m["subject"].startswith("Overdue: Task #")
    assert f'/tasks/{t["id"]}?answer=delay"' in m["content"]
    # The next steps go to the coordinator, then Bimad, and not to Abdul again.
    at(9, "2026-12-25")
    late_eval(api, "2026-12-25")
    tick(api)
    assert [x["toAddress"].split("@")[0] for x in fake.sent] == ["abdul", "queen"]
    at(9, "2026-12-28")
    late_eval(api, "2026-12-28")
    tick(api)
    assert len(fake.sent) >= 3 and len(to(fake, "abdul")) == 1
    boss = [x for x in fake.sent if x["toAddress"] == status(api, f)["test_goes_to"]]
    assert len(boss) == 1 and "Person: Abdul." in boss[0]["content"]

    # Not answered, so the next check-in asks, once.
    at(7, "2026-12-29")
    sql(
        database,
        lambda c: c.execute(
            """update ops.email_messages set sent_at = '2026-12-24 09:00+01' where sent_at
               is not null; update work.escalations set opened_at = now() - interval '1 hour'"""
        ),
    )
    assert "1 questions added" in job(api, "checkin.build", "2026-12-29")
    items = api.get("/api/v1/checkins/today", headers=h(bt)).json()["items"]
    assert [i["kind"] for i in items if "what new date" in i["prompt"]] == ["follow_up"]

    # Only the owner answers, and only with a date still ahead.
    assert delay(api, qt, t).status_code == 403
    assert delay(api, bt, t, new="2026-12-23").status_code == 422
    assert delay(api, bt, t, reason="  a  ").status_code == 422
    r = delay(api, bt, t, assistance="A van")
    assert r.status_code == 200, r.text
    assert r.json()["due_on"] == "2026-12-23"  # it is a proposal
    assert "Help needed: A van" in r.json()["events"][-1]["note"]
    items = api.get("/api/v1/checkins/today", headers=h(bt)).json()["items"]
    assert all(i["answer"] for i in items if "what new date" in i["prompt"])
    note = api.get("/api/v1/notifications", headers=h(f)).json()["items"]
    assert any("Abdul explained the delay" in n["title"] for n in note)

    path = f"{T}/{t['id']}/delay/decide"
    assert api.post(path, headers=h(bt), json={"accept": True}).status_code == 403
    assert api.post(path, headers=h(f), json={"accept": False}).status_code == 422
    no = api.post(path, headers=h(f), json={"accept": False, "note": "By Tuesday"})
    assert no.json()["events"][-1]["kind"] == "delay_declined"
    assert api.post(path, headers=h(f), json={"accept": True}).status_code == 409
    delay(api, bt, t, new="2026-12-31")
    ok = api.post(path, headers=h(f), json={"accept": True}).json()
    assert ok["due_on"] == "2026-12-31" and ok["slip_count"] == 1 and not ok["overdue"]
    assert api.post(path, headers=h(f), json={"accept": True}).status_code == 409


def test_due_soon_skips_the_weekend(
    api: TestClient, fake: FakeZoho, at: Callable[..., None]
) -> None:
    f = connected(api)
    abdul, bt = staff(api, f, "Abdul")
    on(api, f, "task_reminders")
    at(9, "2027-01-07")
    t = task(api, f, abdul, "Monday", due_on="2027-01-11")
    act(api, bt, t, "acknowledge")
    act(api, bt, task(api, f, abdul, "Tuesday", due_on="2027-01-12"), "acknowledge")
    assert job(api, "reminders.due_soon", "2027-01-07") == "0 reminders"
    at(9, "2027-01-08")
    assert job(api, "reminders.due_soon", "2027-01-08") == "1 reminders"
    assert job(api, "reminders.due_soon", "2027-01-08") == "0 reminders"
    tick(api)
    [m] = fake.sent
    assert m["subject"].startswith("Reminder: Task #") and "Monday 11 January" in m["content"]


def test_checkin_reminder_and_late_reason(
    api: TestClient, fake: FakeZoho, database: str, at: Callable[..., None]
) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    joy, jt = staff(api, f, "Joy")
    on(api, f, "missed_checkins")
    at(7)
    job(api, "checkin.build", DAY)
    for tok in (qt, jt):
        api.get("/api/v1/checkins/today", headers=h(tok))
    at(11)
    job(api, "analysis.start", DAY)
    C = "/api/v1/checkins/today"
    assert api.post(f"{C}/submit", headers=h(jt)).status_code == 200  # before the email goes
    tick(api)
    [m] = fake.sent
    assert m["toAddress"].startswith("queen") and m["subject"] == "Your check-in is overdue"
    r = api.post(f"{C}/submit", headers=h(qt), json={"late_reason": " Traffic "})
    assert r.status_code == 200 and r.json()["late"]
    ov = api.get(f"/api/v1/checkins/overview?day={DAY}", headers=h(f)).json()
    cid = next(o["checkin_id"] for o in ov if o["full_name"] == "Queen")
    assert api.get(f"/api/v1/checkins/{cid}", headers=h(f)).json()["late_reason"] == "Traffic"
    # Had it never come in, the next check-in would ask why.
    sql(
        database,
        lambda c: c.execute("update work.checkins set status = 'missed' where id = $1", cid),
    )
    at(7, "2026-12-24")
    assert "1 questions added" in job(api, "checkin.build", "2026-12-24")
    assert "0 questions added" in job(api, "checkin.build", "2026-12-24")


def test_exception_waits_for_approval(
    api: TestClient,
    fake: FakeZoho,
    database: str,
    at: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ai import gateway
    from app.modules.email.exceptions import Wording

    f = connected(api)
    abdul, bt = staff(api, f, "Abdul")
    on(api, f, "overdue_tasks", "special_instructions")

    def repeated(title: str) -> Any:
        t = task(api, f, abdul, title, due_on="2026-12-22")
        act(api, bt, t, "acknowledge")
        assert delay(api, bt, t, new="2026-12-23").status_code == 200
        r = api.post(f"{T}/{t['id']}/delay/decide", headers=h(f), json={"accept": True})
        assert r.status_code == 200
        return t

    # Claude is off in tests, so the template goes out by itself.
    repeated("First")
    at(9, "2026-12-24")
    late_eval(api, "2026-12-24")
    tick(api)
    tick(api)
    tick(api)
    [m] = fake.sent
    assert m["subject"].startswith("Overdue: Task #") and "First" in m["subject"]

    prompts: list[str] = []

    async def fake_run(cap: str, system: str, prompt: str, schema: Any, **k: Any) -> Any:
        assert cap == "email.exception"
        prompts.append(prompt)
        return gateway.AIResult(Wording(text="What has changed?"), "m", 1, None)

    monkeypatch.setattr(gateway, "run", fake_run)
    at(11)
    a, b = repeated("Second"), repeated("Third")
    at(9, "2026-12-24")
    late_eval(api, "2026-12-24")
    for _ in range(3):
        tick(api)
    assert len(fake.sent) == 1 and len(prompts) == 2
    assert "The supplier is late" in prompts[0] and "First" not in prompts[0]
    q = "/api/v1/queue"
    drafts = {d["body"]["task_id"]: d for d in api.get(q, headers=h(f)).json()}
    yes = {"decision": "approve"}
    assert (
        api.post(f"{q}/{drafts[a['id']]['id']}/decide", headers=h(f), json=yes).status_code == 200
    )
    act(api, bt, b, "done", proof="Sent")
    r = api.post(f"{q}/{drafts[b['id']]['id']}/decide", headers=h(f), json=yes)
    assert r.status_code == 409
    tick(api)
    assert len(fake.sent) == 2 and "What has changed?" in fake.sent[1]["content"]
    assert f'/tasks/{a["id"]}?answer=delay"' in fake.sent[1]["content"]
    assert len(prompts) == 2


def test_held_too_long_goes_out(
    api: TestClient, fake: FakeZoho, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = connected(api)
    abdul, _ = staff(api, f, "Abdul")
    on(api, f, "overdue_tasks")
    task(api, f, abdul, due_on="2026-12-22")
    late_eval(api, DAY)
    fake.on_send = lambda r: httpx.Response(429, json={})
    tick(api)
    fake.on_send = lambda r: None
    sql(
        database,
        lambda c: c.execute(
            """update ops.email_messages
                  set status = 'held', queued_at = now() - interval '31 minutes'"""
        ),
    )
    tick(api)
    assert len(fake.sent) == 1


def test_trial_with_bimad_and_samples(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    queen, _ = staff(api, f, "Queen")
    on(api, f)
    me = next(p for p in api.get("/api/v1/users", headers=h(f)).json() if p["role"] == "founder")
    assert turn(api, f, "automatic", only=me["id"]).status_code == 200
    task(api, f, queen)
    tick(api)
    assert fake.sent == []
    for kind in KINDS:
        r = api.post(f"{E}/test", headers=h(f), json={"sample": kind})
        assert r.status_code == 200 and r.json()["status"] == "sent", r.text
        sql(
            database,
            lambda c: c.execute(
                "update ops.email_messages set created_at = now() - interval '2 minutes'"
            ),
        )
    for kind in ("daily_instructions", "special_instructions"):
        assert outbox.sample(kind, "Queen").html.count("Your Digital CEO has") == 1
    # Staff hear from the Digital CEO, never from Bimad by name.
    assert not any("Bimad" in outbox.sample(k, "Queen").html for k in outbox.CATEGORY.values() if k)
    assert {m["toAddress"] for m in fake.sent} == {status(api, f)["test_goes_to"]}
