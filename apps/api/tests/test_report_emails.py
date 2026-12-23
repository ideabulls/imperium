"""Zoho Mail, stage 4: the Chairman Brief, the weekly report and the weekly
request for ideas."""

# ruff: noqa: F401, F811 (shared fixtures are imported)

from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.modules.brief.engine import run_analysis
from app.modules.email import templates
from app.modules.reports.engine import build_weekly
from tests.test_auth_users import h
from tests.test_dailylog import sql
from tests.test_email import E, FakeZoho, connected, fake, status
from tests.test_hats_availability import staff
from tests.test_instruction_emails import DAY, at, due_now, mails, tick, turn
from tests.test_task_emails import act, job, on, task, to

KINDS = ("chairman_brief", "weekly_report", "weekly_ideas")
MONDAY = "2026-12-21"


def brief(api: TestClient, day: str = DAY) -> None:
    assert api.portal is not None
    api.portal.call(run_analysis, date.fromisoformat(day))


def weekly(api: TestClient, start: str = MONDAY) -> None:
    assert api.portal is not None
    api.portal.call(build_weekly, date.fromisoformat(start))


def idea(api: TestClient, tok: str, **x: str) -> None:
    body = {"kind": "idea", "title": "Sell service plans", "body": "Yearly contracts", **x}
    assert api.post("/api/v1/hub", headers=h(tok), json=body).status_code == 201


def test_off_sends_nothing(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    staff(api, f, "Queen")
    turn(api, f, "automatic")
    brief(api)
    weekly(api)
    assert job(api, "ideas.ask", DAY) == job(api, "ideas.remind", DAY) == "switched off"
    tick(api)
    on(api, f, *KINDS)
    tick(api)
    assert fake.sent == [] and mails(database) == []


def test_brief_goes_to_bimad_once(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    queen, qt = staff(api, f, "Queen")
    on(api, f, *KINDS)
    t = task(api, f, queen, "Send <the> quote", due_on="2026-12-21")
    act(api, qt, t, "acknowledge")
    act(api, qt, t, "block", note="No price list")
    done = task(api, f, queen, "Book the hall")
    act(api, qt, done, "acknowledge")
    act(api, qt, done, "done", proof="Booked")
    brief(api)
    tick(api)
    [m] = fake.sent
    assert m["toAddress"] == status(api, f)["test_goes_to"]
    assert m["subject"] == "Chairman Brief, Wednesday 23 December 2026"
    assert "No price list" in m["content"] and "Send &lt;the&gt; quote" in m["content"]
    assert "Required from you" in m["content"] and "waiting for your check" in m["content"]
    assert f'/brief?day={DAY}"' in m["content"]
    brief(api)  # prepared again: no second email
    tick(api)
    assert len(fake.sent) == 1 and len(mails(database)) == 1


def test_brief_already_read_or_old(
    api: TestClient, fake: FakeZoho, database: str, at: Callable[..., None]
) -> None:
    f = connected(api)
    staff(api, f, "Queen")
    on(api, f, *KINDS)
    brief(api)
    assert api.post("/api/v1/brief/reviewed", headers=h(f)).status_code == 200
    tick(api)
    at(11, "2026-12-24")
    brief(api, "2026-12-24")
    at(9, "2026-12-28")
    tick(api)
    assert fake.sent == []
    assert [m["last_error"] for m in mails(database)] == ["No longer needed"] * 2


def test_weekly_report_on_friday_evening(
    api: TestClient, fake: FakeZoho, database: str, at: Callable[..., None]
) -> None:
    f = connected(api)
    _, qt = staff(api, f, "Queen")
    on(api, f, *KINDS)
    idea(api, qt)
    idea(api, qt, title="A private idea", visibility="bimad")
    sql(
        database,
        lambda c: c.execute("update knowledge.hub_posts set created_at = '2026-12-23 15:00+01'"),
    )
    at(19, "2026-12-25")
    weekly(api)
    tick(api)
    [m] = fake.sent  # after hours, because Bimad reads it on Saturday
    assert m["toAddress"] == status(api, f)["test_goes_to"]
    assert m["subject"] == "Weekly Executive Report, week of Monday 21 December 2026"
    assert f'/report?week={MONDAY}"' in m["content"]
    assert "Nothing needs your decision." in m["content"]
    weekly(api)
    tick(api)
    assert len(fake.sent) == 1
    rep = api.get(f"/api/v1/reports/weekly?week={MONDAY}", headers=h(f)).json()["report"]
    [shared] = [s for s in rep["sections"] if s["key"] == "ideas"]
    assert {i["text"] for i in shared["items"]} == {"Sell service plans", "A private idea"}


def test_weekly_ideas(
    api: TestClient, fake: FakeZoho, database: str, at: Callable[..., None]
) -> None:
    f = connected(api)
    _, qt = staff(api, f, "Queen")
    _, jt = staff(api, f, "Joy")
    _, bt = staff(api, f, "Abdul")
    on(api, f, "weekly_ideas")
    at(14)
    assert job(api, "ideas.ask", DAY) == "3 asked"
    idea(api, bt)  # just before the email goes
    tick(api)
    assert sorted(m["toAddress"] for m in fake.sent) == ["joy@example.com", "queen@example.com"]
    assert fake.sent[0]["subject"] == "Your ideas to grow Afroshine this week"
    assert '/context?kind=idea"' in fake.sent[0]["content"]
    idea(api, qt, visibility="bimad")
    sql(
        database,
        lambda c: c.execute("update knowledge.hub_posts set created_at = '2026-12-23 15:00+01'"),
    )
    at(12, "2026-12-25")
    assert job(api, "ideas.remind", "2026-12-25") == "1 asked"
    tick(api)
    assert len(fake.sent) == 3 and len(to(fake, "joy")) == 2
    assert fake.sent[2]["subject"].startswith("Reminder: Your ideas")
    # Next week everyone is asked again.
    assert job(api, "ideas.ask", "2026-12-30") == "3 asked"


def test_old_ideas_request_is_dropped(
    api: TestClient, fake: FakeZoho, database: str, at: Callable[..., None]
) -> None:
    f = connected(api)
    staff(api, f, "Queen")
    on(api, f, "weekly_ideas")
    at(14)
    job(api, "ideas.ask", DAY)
    sql(
        database,
        lambda c: c.execute(
            """update core.notifications set created_at = now() - interval '4 days';
               update ops.email_switches set on_since = now() - interval '9 days'"""
        ),
    )
    tick(api)
    assert fake.sent == [] and mails(database)[0]["last_error"] == "No longer needed"


def test_top_five_in_order() -> None:
    def sec(key: str, n: int) -> dict[str, Any]:
        return {"key": key, "title": key, "items": [{"text": f"{key}-{i}"} for i in range(n)]}

    m = templates.report(
        "chairman_brief",
        "Bimad",
        date(2026, 12, 23),
        "All <well>",
        [sec("wins", 3), sec("people", 2), sec("overdue", 2), sec("risks", 2)],
        [f"decide-{i}" for i in range(7)],
        1,
    )
    order = ["risks-0", "risks-1", "overdue-0", "overdue-1", "wins-0", "decide-0", "decide-4"]
    found = [m.html.index(x) for x in order]
    assert found == sorted(found)
    assert not any(x in m.html for x in ("wins-1", "people-0", "decide-5"))
    assert "and 2 more in Imperium" in m.html and "1 draft to decide" in m.html
    assert "All &lt;well&gt;" in m.html


def test_samples(api: TestClient, fake: FakeZoho, database: str) -> None:
    f = connected(api)
    for kind in KINDS:
        r = api.post(f"{E}/test", headers=h(f), json={"sample": kind})
        assert r.status_code == 200 and r.json()["status"] == "sent", r.text
        sql(
            database,
            lambda c: c.execute(
                "update ops.email_messages set created_at = now() - interval '2 minutes'"
            ),
        )
    assert {m["toAddress"] for m in fake.sent} == {status(api, f)["test_goes_to"]}
    assert all("Your Digital CEO" in m["content"] for m in fake.sent)
