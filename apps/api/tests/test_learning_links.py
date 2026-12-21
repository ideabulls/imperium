"""Maturity Monitor part 1: the links that later show whether Imperium improves."""

import json
from typing import Any
from uuid import UUID

import asyncpg
import pytest
from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_dailylog import sql
from tests.test_hats_availability import staff
from tests.test_strategy import _ai_answer, add_draft, proposal


def fetch(database: str, query: str, *args: Any) -> Any:
    out: list[Any] = []

    async def go(conn: asyncpg.Connection) -> None:
        out.append(await conn.fetchrow(query, *args))

    sql(database, go)
    return out[0]


def draft(database: str, cap: str, body: dict[str, Any]) -> str:
    q = """insert into ai.drafts (capability_key, title, body) values ($1, 'Draft', $2::jsonb)
           returning id::text as id"""
    return str(fetch(database, q, cap, json.dumps(body))["id"])


def test_corrections_say_what_was_wrong(api: TestClient, database: str) -> None:
    f = founder_session(api)["access_token"]
    abdul, _ = staff(api, f, "Abdul")
    body = {"user_id": abdul, "text": "Call the bank"}

    def decide(did: str, **payload: Any) -> Any:
        return api.post(f"/api/v1/queue/{did}/decide", headers=h(f), json=payload)

    def saved(did: str) -> dict[str, Any]:
        return dict(
            fetch(
                database,
                """select status::text as status, mistake_type, correction_note, reject_reason,
                          repeats_mistake, edited_body from ai.drafts where id = $1::uuid""",
                did,
            )
        )

    edit = draft(database, "instruction.item", body)
    new = {**body, "text": "Call the bank by noon"}
    assert decide(edit, decision="approve", edited_body=new).status_code == 422
    bad = decide(edit, decision="approve", edited_body=new, mistake_type="silly")
    assert bad.status_code == 422
    r = decide(
        edit,
        decision="approve",
        edited_body=new,
        mistake_type="wrong_priority",
        reason="It was urgent",
        repeats_mistake=True,
    )
    assert r.status_code == 200, r.text
    s = saved(edit)
    assert s["status"] == "edited_approved" and s["mistake_type"] == "wrong_priority"
    assert s["correction_note"] == "It was urgent" and s["repeats_mistake"]
    assert s["reject_reason"] is None

    rej = draft(database, "instruction.item", body)
    assert decide(rej, decision="reject", reason="Not needed").status_code == 422
    assert decide(rej, decision="reject", mistake_type="not_useful").status_code == 422
    assert (
        decide(rej, decision="reject", reason="Not needed", mistake_type="not_useful").status_code
        == 200
    )
    s = saved(rej)
    assert s["reject_reason"] == "Not needed" and s["mistake_type"] == "not_useful"
    assert not s["repeats_mistake"]

    # Approving stays one click, and saving an edit that changes nothing is no correction.
    for payload in ({}, {"edited_body": body, "mistake_type": "wrong_fact"}):
        same = draft(database, "instruction.item", body)
        assert decide(same, decision="approve", **payload).status_code == 200
        s = saved(same)
        assert s["status"] == "approved" and s["mistake_type"] is None
        assert s["edited_body"] is None


def test_did_the_recommendation_help(api: TestClient, database: str) -> None:
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    did = draft(database, "task.from_log", {"user_id": abdul, "title": "Chase invoice 114"})
    api.post(f"/api/v1/queue/{did}/decide", headers=h(f), json={"decision": "approve"})
    own = api.post(
        "/api/v1/tasks", headers=h(f), json={"title": "Bimad's own task", "owner_id": abdul}
    ).json()
    tasks = api.get("/api/v1/tasks", headers=h(at_)).json()
    tid = next(t["id"] for t in tasks if t["title"] == "Chase invoice 114")
    link = fetch(
        database, "select source_draft_id::text as d from work.tasks where id = $1", UUID(tid)
    )
    assert link["d"] == did

    def act(task: str, action: str, token: str = f, **extra: Any) -> Any:
        return api.post(
            f"/api/v1/tasks/{task}/actions", headers=h(token), json={"action": action, **extra}
        )

    for t in (tid, own["id"]):
        act(t, "acknowledge", at_)
        assert act(t, "done", at_, proof="Paid, see bank alert").status_code == 200
    # Only a recommendation is judged; Bimad's own task verifies as before.
    r = act(own["id"], "verify").json()
    assert r["state"] == "verified" and not r["from_recommendation"] and r["helped"] is None
    assert act(own["id"], "rate", helped="yes").status_code == 409

    assert act(tid, "verify").status_code == 422
    r = act(tid, "verify", helped="too_early").json()
    assert r["state"] == "verified" and r["helped"] == "too_early" and r["from_recommendation"]
    # The verdict can be settled later, by Bimad only, and the owner never sees it.
    assert act(tid, "rate", at_, helped="yes").status_code == 403
    assert act(tid, "rate", helped="yes").json()["helped"] == "yes"
    seen = api.get(f"/api/v1/tasks/{tid}", headers=h(at_)).json()
    assert seen["helped"] is None and not seen["from_recommendation"]
    assert "rate" not in [e["kind"] for e in seen["events"]]


def test_closed_strategy_records_the_real_benefit(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    at(monkeypatch, "2027-01-09T09:00:00")
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    queen, _ = staff(api, f, "Queen", is_coordinator=True)
    add_draft(database, proposal(abdul, queen, None))
    did = api.get("/api/v1/queue", headers=h(f)).json()[0]["id"]
    api.post(f"/api/v1/queue/{did}/decide", headers=h(f), json={"decision": "approve"})
    i = api.get("/api/v1/strategy/initiatives", headers=h(f)).json()[0]
    n = fetch(
        database, "select count(*) as n from work.tasks where source_draft_id = $1", UUID(did)
    )
    assert n["n"] == 2

    url = f"/api/v1/strategy/initiatives/{i['id']}/status"
    done: dict[str, Any] = {"action": "succeed", "note": "Two signed."}

    def close(**extra: Any) -> Any:
        return api.post(url, headers=h(f), json={**done, **extra})

    assert close().status_code == 422
    assert close(imperium_share="mainly", actual_benefit_amount=5).status_code == 422
    assert (
        close(
            imperium_share="mainly", actual_benefit_amount=5, actual_benefit_currency="NGN"
        ).status_code
        == 422
    )
    # Pausing asks for nothing.
    assert api.post(url, headers=h(f), json={"action": "pause"}).status_code == 200
    r = close(
        imperium_share="mainly",
        actual_benefit_amount=5000000,
        actual_benefit_currency="NGN",
        actual_benefit_evidence="Invoices 114 and 115",
    ).json()
    assert float(r["actual_benefit_amount"]) == 5000000 and r["imperium_share"] == "mainly"
    lead = api.get(f"/api/v1/strategy/initiatives/{i['id']}", headers=h(at_)).json()
    assert lead["outcome_note"] == "Two signed."
    assert lead["actual_benefit_amount"] is None and lead["imperium_share"] is None


def test_strategy_evidence_names_the_record(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.ai import gateway

    at(monkeypatch, "2027-01-09T09:00:00")
    f = founder_session(api)["access_token"]
    staff(api, f, "Abdul")
    staff(api, f, "Queen", is_coordinator=True)
    api.post("/api/v1/objectives", headers=h(f), json={"title": "Grow hotel revenue"})
    post = api.post(
        "/api/v1/hub",
        headers=h(f),
        json={"kind": "strategic_input", "body": "Hotels pay faster than schools."},
    ).json()["id"]
    unit = api.post(
        "/api/v1/knowledge", headers=h(f), json={"title": "Hotel rule", "body": "Hotels pay first."}
    ).json()["id"]
    api.post(f"/api/v1/knowledge/{unit}/actions", headers=h(f), json={"action": "approve"})
    prompts: list[str] = []

    async def fake_run(cap: str, system: str, prompt: str, schema: Any, **_: Any) -> Any:
        prompts.append(prompt)
        ai = _ai_answer("O1").model_dump(mode="json")
        ai["proposals"] = ai["proposals"][:1]
        ai["proposals"][0]["evidence"] = [
            {"type": "context", "ref": "C1", "label": "Bimad's input"},
            {"type": "knowledge", "ref": "[K1]", "label": "Hotel rule"},
            {"type": "knowledge", "ref": "K99", "label": "Made up"},
        ]
        return gateway.AIResult(schema.model_validate(ai), "claude-opus-5-5", 1, None)

    monkeypatch.setattr(gateway, "run", fake_run)
    api.post("/api/v1/strategy/ask", headers=h(f), json={})
    d = api.get("/api/v1/queue", headers=h(f)).json()[0]
    want = [("hub_post", post), ("knowledge_unit", unit), (None, None)]
    assert [(e["record"], e["id"]) for e in d["body"]["evidence"]] == want
    assert post not in prompts[0] and unit not in prompts[0]  # ids cost tokens, so stay out
    api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(f), json={"decision": "approve"})
    i = api.get("/api/v1/strategy/initiatives", headers=h(f)).json()[0]
    assert [(e["record"], e["id"]) for e in i["evidence"]] == want


def test_editing_knowledge_keeps_the_old_text(api: TestClient, database: str) -> None:
    f = founder_session(api)["access_token"]
    unit = api.post(
        "/api/v1/knowledge", headers=h(f), json={"title": "Discount", "body": "Up to 10 percent."}
    ).json()["id"]
    api.patch(f"/api/v1/knowledge/{unit}", headers=h(f), json={"body": "Up to 5 percent."})
    e = fetch(
        database,
        """select before ->> 'body' as old, after ->> 'body' as new from audit.events
            where action = 'knowledge.edited' and record_id = $1""",
        UUID(unit),
    )
    assert (e["old"], e["new"]) == ("Up to 10 percent.", "Up to 5 percent.")
