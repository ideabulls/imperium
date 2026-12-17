"""Sprint 8: Hub, knowledge curation, search, Ask Imperium, gaps, weekly report."""

import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.core import db
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff


def test_hub_curation_and_search(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, "2027-01-11T09:00:00+01:00")
    f = founder_session(api)["access_token"]
    joy, jt = staff(api, f, "Joy", is_knowledge_curator=True)
    abdul, at_ = staff(api, f, "Abdul")

    p = api.post(
        "/api/v1/hub",
        headers=h(at_),
        json={
            "kind": "lesson",
            "title": "Ministry visits need a letter",
            "body": "At the ministry gate they asked for an introduction letter on letterhead.",
            "tags": ["Government", "visits"],
        },
    )
    assert p.status_code == 201, p.text
    pid = p.json()["id"]
    assert p.json()["tags"] == ["government", "visits"]
    # everyone sees it at once, and can reply
    assert len(api.get("/api/v1/hub", headers=h(jt)).json()) == 1
    c = api.post(f"/api/v1/hub/{pid}/comments", headers=h(jt), json={"body": "Good one"})
    assert c.json()["comments"][0]["author_name"] == "Joy"
    notes = api.get("/api/v1/notifications", headers=h(jt)).json()["items"]
    assert any(n["kind"] == "hub.post" for n in notes)

    # Abdul drafts knowledge himself: it starts as draft and isn't searchable
    d = api.post(
        "/api/v1/knowledge",
        headers=h(at_),
        json={
            "kind": "procedure",
            "title": "Invoice approval steps",
            "body": "Queen checks the invoice, Bimad signs, then it is sent to the client.",
        },
    )
    assert d.json()["status"] == "draft"
    did = d.json()["id"]
    # Joy turns the Hub post into a lesson: it is submitted straight away
    u = api.post(
        "/api/v1/knowledge",
        headers=h(jt),
        json={
            "kind": "lesson",
            "title": "Bring an introduction letter to ministries",
            "body": "Carry a signed introduction letter on letterhead to government offices.",
            "what_happened": "Turned away at the gate",
            "do_next_time": "Ask Queen for the letter",
            "source_post_id": pid,
        },
    )
    assert u.json()["status"] == "submitted"
    uid = u.json()["id"]
    assert api.get("/api/v1/hub", headers=h(at_)).json()[0]["status"] == "curated"
    assert api.get("/api/v1/knowledge/search?q=ministry letter", headers=h(at_)).json() == []

    # staff can't see the review lists or approve
    assert api.get("/api/v1/knowledge?status=submitted", headers=h(at_)).status_code == 403
    r = api.post(f"/api/v1/knowledge/{did}/actions", headers=h(at_), json={"action": "submit"})
    assert r.status_code == 403
    r = api.post(f"/api/v1/knowledge/{did}/actions", headers=h(jt), json={"action": "submit"})
    assert r.json()["status"] == "submitted" and r.json()["curated_by_name"] == "Joy"
    r = api.post(f"/api/v1/knowledge/{uid}/actions", headers=h(jt), json={"action": "approve"})
    assert r.status_code == 403

    # Saturday batch
    sub = api.get("/api/v1/knowledge?status=submitted", headers=h(f)).json()
    assert len(sub) == 2
    r = api.post(
        "/api/v1/knowledge/batch-approve", headers=h(f), json={"ids": [x["id"] for x in sub]}
    )
    assert r.json() == {"approved": 2}
    hits = api.get(
        "/api/v1/knowledge/search?q=what should I bring to the ministry?", headers=h(at_)
    ).json()
    assert hits and hits[0]["title"] == "Bring an introduction letter to ministries"
    notes = api.get("/api/v1/notifications", headers=h(at_)).json()["items"]
    assert any(n["kind"] == "knowledge.approve" for n in notes)
    # approved items are Bimad's to change
    r = api.patch(f"/api/v1/knowledge/{uid}", headers=h(jt), json={"title": "Changed title"})
    assert r.status_code == 409


def test_ask_imperium_gap_search_and_queue(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    at(monkeypatch, "2027-01-11T09:00:00+01:00")
    f = founder_session(api)["access_token"]
    joy, jt = staff(api, f, "Joy", is_knowledge_curator=True)
    abdul, at_ = staff(api, f, "Abdul")

    # nothing known: a gap opens for Joy
    q = api.post("/api/v1/ask", headers=h(at_), json={"question": "What is our VAT number?"})
    assert q.status_code == 201 and q.json()["status"] == "no_answer"
    gaps = api.get("/api/v1/knowledge/gaps/open", headers=h(jt)).json()
    assert gaps[0]["question"] == "What is our VAT number?"
    assert api.get("/api/v1/knowledge/gaps/open", headers=h(at_)).status_code == 403

    # Joy fills the gap; approval closes it
    u = api.post(
        "/api/v1/knowledge",
        headers=h(jt),
        json={
            "kind": "fact",
            "title": "Company VAT number",
            "body": "Afroshine VAT number is on the FIRS certificate in the admin drawer.",
            "gap_id": gaps[0]["id"],
        },
    ).json()
    api.post(f"/api/v1/knowledge/{u['id']}/actions", headers=h(f), json={"action": "approve"})
    assert api.get("/api/v1/knowledge/gaps/open", headers=h(jt)).json() == []

    # AI is off in tests: the answer lists approved items (no AI text, no queue)
    q = api.post("/api/v1/ask", headers=h(at_), json={"question": "Where is the VAT number?"})
    assert q.json()["status"] == "answered" and q.json()["mode"] == "search"
    assert "Company VAT number" in q.json()["answer"]
    assert q.json()["sources"][0]["title"] == "Company VAT number"

    # an AI answer goes through the queue; approval stores it in the library
    qid = api.post(
        "/api/v1/ask", headers=h(at_), json={"question": "Who keeps the VAT certificate?"}
    ).json()["id"]

    async def make_draft() -> str:
        app_pool = db._pool
        await db.open_pool(database)
        try:
            async with db.transaction() as conn:
                return str(
                    await conn.fetchval(
                        """insert into ai.drafts (capability_key, subject_user_id, record_type,
                           record_id, risk, title, body)
                       values ('ask.answer', $1, 'question', $2, 'medium', 'Answer', $3)
                       returning id""",
                        abdul,
                        qid,
                        {
                            "question_id": str(qid),
                            "question": "Who keeps the VAT certificate?",
                            "answer": "Joy keeps it in the admin drawer.",
                            "used_ids": [u["id"]],
                        },
                    )
                )
        finally:
            await db.close_pool()
            db._pool = app_pool

    draft = asyncio.run(make_draft())
    r = api.post(f"/api/v1/queue/{draft}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 200, r.text
    mine = api.get("/api/v1/ask/mine", headers=h(at_)).json()
    ans = next(x for x in mine if x["id"] == qid)
    assert ans["status"] == "answered" and ans["answer"] == "Joy keeps it in the admin drawer."
    # the same question again comes straight from the library
    again = api.post(
        "/api/v1/ask", headers=h(jt), json={"question": "who keeps the VAT certificate"}
    ).json()
    assert again["mode"] == "library" and again["answer"] == "Joy keeps it in the admin drawer."


def test_weekly_report(api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, "2027-01-15T19:00:00+01:00")
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    api.post("/api/v1/tasks", headers=h(f), json={"title": "Visit the ministry", "owner_id": abdul})
    api.post(
        "/api/v1/decisions", headers=h(f), json={"title": "No discounts", "decision": "Max 10%"}
    )
    assert api.get("/api/v1/reports/weekly", headers=h(at_)).status_code == 403
    assert api.get("/api/v1/reports/weekly", headers=h(f)).json()["report"] is None

    from app.modules.reports.engine import build_weekly

    async def go() -> str:
        app_pool = db._pool
        await db.open_pool(database)
        try:
            return await build_weekly(date(2027, 1, 11))
        finally:
            await db.close_pool()
            db._pool = app_pool

    assert asyncio.run(go()).endswith("(rules)")
    page = api.get("/api/v1/reports/weekly?week=2027-01-13", headers=h(f)).json()
    assert page["week_start"] == "2027-01-11"
    rep = page["report"]
    keys = {s["key"] for s in rep["sections"]}
    assert {"people", "decisions"} <= keys
    people = next(s for s in rep["sections"] if s["key"] == "people")
    assert people["items"][0]["text"].startswith("Abdul: ")
    r = api.post("/api/v1/reports/weekly/reviewed?week=2027-01-11", headers=h(f))
    assert r.json()["report"]["reviewed_at"] is not None
