"""Sprint S11: strategy approval creates the whole chain; initiatives are
visible to their members without founder-only fields; status changes."""

import json
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_dailylog import sql
from tests.test_hats_availability import staff


def proposal(lead: str, other: str, objective_id: str | None) -> dict[str, Any]:
    return {
        "title": "Win three hotel accounts",
        "category": "customer_acquisition",
        "objective_id": objective_id,
        "new_objective": None if objective_id else {"title": "Grow hotel revenue"},
        "justification": "Two hotels asked for quotes this month; margins are higher.",
        "evidence": [{"type": "daily_log", "id": "x", "label": "Abdul's log, 6 Jan"}],
        "benefit": {"amount": 15000000, "currency": "NGN", "basis": "3 accounts x 5m"},
        "cost": {"amount": 400000, "currency": "NGN", "staff_days": 12, "basis": "visits"},
        "risks": [{"risk": "Long procurement", "mitigation": "Start with 2 pilots"}],
        "assumptions": ["Hotels pay within 30 days"],
        "challenges": [
            {
                "assumption": "Schools are the best segment",
                "evidence": "School deals slipped 3 times",
                "alternative": "Hotels first",
            }
        ],
        "lead_id": lead,
        "contributor_ids": [other, lead],
        "tasks": [
            {
                "title": "Visit Hotel A",
                "owner_id": lead,
                "due_on": "2027-01-15",
                "definition_of_done": "Meeting notes in Context",
                "effort_size": "medium",
            },
            {"title": "Prepare hotel price list", "owner_id": other, "due_on": "2027-01-13"},
        ],
        "starts_on": "2027-01-11",
        "review_on": "2027-01-25",
        "ends_on": "2027-03-31",
        "metrics": [{"title": "Hotel accounts signed", "unit": "accounts", "target": 3}],
    }


def add_draft(database: str, body: dict[str, Any]) -> None:
    async def go(conn: asyncpg.Connection) -> None:
        await conn.execute(
            """insert into ai.drafts (capability_key, risk, title, body)
               values ('strategy.propose', 'high', $1, $2::jsonb)""",
            body["title"],
            json.dumps(body),
        )

    sql(database, go)


def test_strategy_approval_chain(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    at(monkeypatch, "2027-01-09T09:00:00")  # Saturday review
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    _, jt = staff(api, f, "Joy")

    # A broken proposal cannot be approved, and nothing is created.
    bad = proposal(abdul, queen, None)
    bad["metrics"] = []
    add_draft(database, bad)
    q = api.get("/api/v1/queue", headers=h(f)).json()
    r = api.post(f"/api/v1/queue/{q[0]['id']}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 422 and "metrics" in r.text
    # Bimad fixes it in the queue and approves the edited version.
    fixed = proposal(abdul, queen, None)
    r = api.post(
        f"/api/v1/queue/{q[0]['id']}/decide",
        headers=h(f),
        json={"decision": "approve", "edited_body": fixed},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "edited_approved"

    ini = api.get("/api/v1/strategy/initiatives", headers=h(f)).json()
    assert len(ini) == 1
    i = ini[0]
    assert i["title"] == "Win three hotel accounts" and i["lead_name"] == "Abdul"
    assert i["contributor_names"] == ["Queen"] and i["objective_title"] == "Grow hotel revenue"
    assert i["status"] == "active" and i["health"] == "on_track" and i["open_tasks"] == 2
    assert i["challenges"][0]["alternative"] == "Hotels first"
    assert i["decision_id"] and i["evidence"]

    d = api.get(f"/api/v1/strategy/initiatives/{i['id']}", headers=h(f)).json()
    assert [t["title"] for t in d["tasks"]] == ["Prepare hotel price list", "Visit Hotel A"]
    assert all(t["state"] == "assigned" for t in d["tasks"])
    assert d["metrics"][0]["target_value"] == 3 and d["metrics"][0]["current_value"] == 0

    # Tasks carry the initiative tag; owners are notified.
    mine = api.get("/api/v1/tasks", headers=h(at_)).json()
    tagged = [t for t in mine if t.get("initiative_id") == i["id"]]
    assert tagged and tagged[0]["initiative_number"] == i["number"]
    an = [n["title"] for n in api.get("/api/v1/notifications", headers=h(at_)).json()["items"]]
    assert any("You lead strategy" in t for t in an)

    # Decision Log records the approval and the challenge.
    decisions = api.get("/api/v1/decisions", headers=h(f)).json()
    dec = [
        x
        for x in (decisions.get("items", decisions) if isinstance(decisions, dict) else decisions)
        if x["id"] == i["decision_id"]
    ]
    assert dec and "Schools are the best segment" in dec[0]["decision"]

    # Members see their initiative without founder-only fields; others see nothing.
    qv = api.get(f"/api/v1/strategy/initiatives/{i['id']}", headers=h(qt)).json()
    assert qv["title"] == i["title"]
    assert qv["challenges"] == [] and qv["evidence"] == [] and qv["risks"] == []
    assert qv["decision_id"] is None
    assert api.get("/api/v1/strategy/initiatives", headers=h(jt)).json() == []
    assert api.get(f"/api/v1/strategy/initiatives/{i['id']}", headers=h(jt)).status_code == 404

    # Status: pause, resume; closing needs an outcome; staff cannot change it.
    url = f"/api/v1/strategy/initiatives/{i['id']}/status"
    assert api.post(url, headers=h(at_), json={"action": "pause"}).status_code == 403
    assert api.post(url, headers=h(f), json={"action": "pause"}).json()["status"] == "paused"
    assert api.post(url, headers=h(f), json={"action": "pause"}).status_code == 409
    assert api.post(url, headers=h(f), json={"action": "resume"}).json()["status"] == "active"
    assert api.post(url, headers=h(f), json={"action": "stop"}).status_code == 422
    r = api.post(url, headers=h(f), json={"action": "succeed", "note": "Two signed."}).json()
    assert r["status"] == "succeeded" and r["outcome_note"] == "Two signed."
    assert api.get("/api/v1/strategy/initiatives", headers=h(f)).json() == []
    assert len(api.get("/api/v1/strategy/initiatives?status=all", headers=h(f)).json()) == 1

    # A second proposal against the existing objective, with a non-staff owner, is refused.
    p2 = proposal(abdul, queen, i["objective_id"])
    p2["tasks"][0]["owner_id"] = founder_id(api, f)
    add_draft(database, p2)
    q = api.get("/api/v1/queue", headers=h(f)).json()
    r = api.post(f"/api/v1/queue/{q[0]['id']}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 422
    assert len(api.get("/api/v1/strategy/initiatives?status=all", headers=h(f)).json()) == 1


def founder_id(api: TestClient, f: str) -> str:
    return next(
        u["id"] for u in api.get("/api/v1/users", headers=h(f)).json() if u["role"] == "founder"
    )


def test_strategic_inputs(api: TestClient) -> None:
    f = founder_session(api)["access_token"]
    _, at_ = staff(api, f, "Abdul")
    r = api.post(
        "/api/v1/hub",
        headers=h(f),
        json={"kind": "strategic_input", "body": "Hotels pay faster than schools."},
    )
    assert r.status_code == 201 and r.json()["visibility"] == "bimad"
    assert api.get(f"/api/v1/hub/{r.json()['id']}", headers=h(at_)).status_code == 404
    assert (
        api.post(
            "/api/v1/hub", headers=h(at_), json={"kind": "strategic_input", "body": "My idea."}
        ).status_code
        == 422
    )
