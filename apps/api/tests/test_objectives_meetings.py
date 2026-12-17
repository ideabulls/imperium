"""Sprint 7: objectives and key results, Meeting Memory, the Decision Log, load."""

import pytest
from fastapi.testclient import TestClient

from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff


def test_objectives_and_key_results(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, "2027-01-11T09:00:00+01:00")
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    abdul, at_ = staff(api, f, "Abdul")

    r = api.post("/api/v1/objectives", headers=h(at_), json={"title": "Not allowed"})
    assert r.status_code == 403
    o = api.post(
        "/api/v1/objectives",
        headers=h(f),
        json={"title": "Win 3 new government clients", "owner_id": abdul},
    )
    assert o.status_code == 201, o.text
    oid = o.json()["id"]
    assert o.json()["quarter"] == "2027-Q1"
    o = api.post(
        f"/api/v1/objectives/{oid}/key-results",
        headers=h(f),
        json={"title": "Signed contracts", "start_value": 0, "target_value": 3, "unit": "deals"},
    )
    kid = o.json()["key_results"][0]["id"]
    assert o.json()["key_results"][0]["progress"] == 0

    # the owner updates the number; someone else can't
    r = api.patch(f"/api/v1/objectives/key-results/{kid}", headers=h(qt), json={"current_value": 1})
    assert r.status_code == 403
    r = api.patch(
        f"/api/v1/objectives/key-results/{kid}",
        headers=h(at_),
        json={"current_value": 1, "status": "at_risk", "note": "Slow approvals"},
    )
    assert r.status_code == 200, r.text
    kr = r.json()["key_results"][0]
    assert kr["progress"] == pytest.approx(33.3) and kr["status"] == "at_risk"
    r = api.patch(f"/api/v1/objectives/key-results/{kid}", headers=h(at_), json={"target_value": 1})
    assert r.status_code == 403

    # tasks link to the objective
    t = api.post(
        "/api/v1/tasks",
        headers=h(f),
        json={
            "title": "Visit the ministry",
            "owner_id": abdul,
            "objective_id": oid,
            "effort_size": "large",
            "due_on": "2027-01-15",
        },
    )
    assert t.status_code == 201, t.text
    assert t.json()["objective_title"] == "Win 3 new government clients"
    objs = api.get("/api/v1/objectives", headers=h(qt)).json()
    assert objs[0]["tasks_open"] == 1

    board = api.get("/api/v1/tasks/board", headers=h(qt)).json()
    col = next(c for c in board if c["owner_id"] == abdul)
    assert col["load"] == 8

    # the brief sees the at-risk key result
    from app.modules.brief.engine import rules_sections

    facts = {
        "people": [],
        "followups_answered": [],
        "open_escalations": [],
        "key_results_at_risk": [
            {"objective": "O", "key_result": "K", "status": "at_risk", "owner": "Abdul"}
        ],
        "decisions_to_confirm": [{"title": "D", "decision": "x"}],
    }
    keys = {s["key"] for s in rules_sections(facts)}
    assert {"risks", "decisions"} <= keys


def test_close_meeting_makes_suggested_tasks_and_proposed_decisions(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    at(monkeypatch, "2027-01-11T09:00:00+01:00")
    f = founder_session(api)["access_token"]
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    abdul, at_ = staff(api, f, "Abdul")
    joy, jt = staff(api, f, "Joy")

    r = api.post(
        "/api/v1/meetings",
        headers=h(at_),
        json={
            "title": "Client visit: Lagos State",
            "kind": "client",
            "counterpart": "Lagos State ICT",
            "attendee_ids": [queen],
            "summary": "They want a pilot in February.",
            "decisions": [
                {
                    "title": "Offer a 2-week pilot",
                    "decision": "We offer a free pilot",
                    "reason": "Gets us in the door",
                }
            ],
            "actions": [
                {"title": "Send pilot proposal", "owner_id": abdul, "due_on": "2027-01-14"},
                {"title": "Prepare invoice terms", "owner_id": queen},
            ],
        },
    )
    assert r.status_code == 201, r.text
    m = r.json()
    assert len(m["actions"]) == 2 and all(a["state"] == "suggested" for a in m["actions"])
    assert m["decisions"][0]["status"] == "proposed"
    assert sorted(m["attendees"]) == ["Abdul", "Queen"]

    # Joy wasn't there, so she doesn't see it; the coordinator sees everything
    assert api.get("/api/v1/meetings", headers=h(jt)).json() == []
    assert len(api.get("/api/v1/meetings", headers=h(qt)).json()) == 1

    # Bimad gets a notification, approves an action, confirms the decision
    notes = api.get("/api/v1/notifications", headers=h(f)).json()
    assert any(n["kind"] == "meeting.closed" for n in notes["items"])
    tid = m["actions"][0]["task_id"]
    r = api.post(f"/api/v1/tasks/{tid}/actions", headers=h(f), json={"action": "approve"})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "assigned"

    did = m["decisions"][0]["id"]
    assert api.post(f"/api/v1/decisions/{did}/confirm", headers=h(at_)).status_code == 403
    r = api.post(f"/api/v1/decisions/{did}/confirm", headers=h(f))
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert api.post(f"/api/v1/decisions/{did}/reverse", headers=h(f)).status_code == 422
    r = api.post(
        f"/api/v1/decisions/{did}/reverse", headers=h(f), json={"reason": "Client changed scope"}
    )
    assert r.json()["status"] == "reversed"
    assert r.json()["reversed_reason"] == "Client changed scope"

    # Bimad logs a decision straight into the log; search finds it
    r = api.post(
        "/api/v1/decisions",
        headers=h(f),
        json={"title": "No discounts above 10%", "decision": "Max discount is 10%"},
    )
    assert r.status_code == 201 and r.json()["status"] == "active"
    found = api.get("/api/v1/decisions?q=discount", headers=h(jt)).json()
    assert [d["title"] for d in found] == ["No discounts above 10%"]
