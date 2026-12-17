"""Sprint 6: escalations, scorecards, Radar and settings."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.modules.escalations.engine import evaluate, level_for
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff


def test_level_for() -> None:
    assert [level_for(n, [2, 3, 5]) for n in (1, 2, 3, 4, 5, 9)] == [0, 1, 2, 2, 3, 3]


def run_eval(database: str, day: str) -> dict[str, int]:
    from datetime import date

    async def go() -> dict[str, int]:
        app_pool = db._pool  # the app's pool lives on the test client's event loop
        await db.open_pool(database)
        try:
            return await evaluate(date.fromisoformat(day))
        finally:
            await db.close_pool()
            db._pool = app_pool

    return asyncio.run(go())


def test_overdue_task_climbs(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    queen, qt = staff(api, f, "Queen", is_coordinator=True)
    t = api.post(
        "/api/v1/tasks",
        headers=h(f),
        json={"title": "Send quote", "owner_id": abdul, "due_on": "2027-01-04"},
    ).json()
    api.post(f"/api/v1/tasks/{t['id']}/actions", headers=h(at_), json={"action": "acknowledge"})

    assert run_eval(database, "2027-01-05")["opened"] == 1  # 1 working day late: L0
    e = api.get("/api/v1/escalations", headers=h(f)).json()
    assert [x["level"] for x in e] == [0]
    assert run_eval(database, "2027-01-05") == {"opened": 0, "raised": 0, "resolved": 0}
    run_eval(database, "2027-01-06")  # L1: Queen told
    assert any(
        n["title"].startswith("L1")
        for n in api.get("/api/v1/notifications", headers=h(qt)).json()["items"]
    )
    run_eval(database, "2027-01-07")  # L2: Bimad told
    fin = api.get("/api/v1/notifications", headers=h(f)).json()["items"]
    assert any(n["title"].startswith("L2: Task #") for n in fin)
    run_eval(database, "2027-01-11")  # Mon: 5 working days late -> L3
    e = api.get("/api/v1/escalations", headers=h(at_)).json()
    assert e[0]["level"] == 3 and e[0]["subject_name"] == "Abdul"
    assert api.get("/api/v1/escalations", headers=h(staff(api, f, "Joy")[1])).json() == []

    at(monkeypatch, "2027-01-11T12:00:00")
    radar = api.get("/api/v1/radar", headers=h(f)).json()
    assert radar["escalations"] == {"L3": 1} and radar["top_escalations"][0]["person"] == "Abdul"

    # Finishing the task clears it.
    api.post(
        f"/api/v1/tasks/{t['id']}/actions", headers=h(at_), json={"action": "done", "proof": "Sent"}
    )
    assert run_eval(database, "2027-01-12")["resolved"] == 1
    assert api.get("/api/v1/escalations", headers=h(f)).json() == []


def test_manual_resolve_snoozes(api: TestClient, database: str) -> None:
    f = founder_session(api)["access_token"]
    abdul, _ = staff(api, f, "Abdul")
    api.post(
        "/api/v1/tasks",
        headers=h(f),
        json={"title": "Old task", "owner_id": abdul, "due_on": "2027-01-04"},
    )
    run_eval(database, "2027-01-06")
    eid = api.get("/api/v1/escalations", headers=h(f)).json()[0]["id"]
    assert (
        api.post(
            f"/api/v1/escalations/{eid}/resolve", headers=h(f), json={"note": "Spoke to him"}
        ).status_code
        == 200
    )
    run_eval(database, "2027-01-07")
    assert api.get("/api/v1/escalations", headers=h(f)).json() == []


def test_scorecard_and_settings(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    joy, jt = staff(api, f, "Joy")
    at(monkeypatch, "2027-01-04T09:00:00")
    api.get("/api/v1/checkins/today", headers=h(jt))
    api.post("/api/v1/checkins/today/submit", headers=h(jt))
    me = api.get("/api/v1/kpis/me", headers=h(jt)).json()
    m = {x["key"]: x for x in me["metrics"]}
    assert m["checkin_rate"]["detail"].startswith("1 of") and m["checkin_rate"]["target"] == 95
    assert api.get("/api/v1/kpis/team", headers=h(jt)).status_code == 403
    assert len(api.get("/api/v1/kpis/team", headers=h(f)).json()) == 1
    assert api.get("/api/v1/kpis/me", headers=h(f)).status_code == 404

    s = api.get("/api/v1/settings", headers=h(f)).json()
    assert s["escalation_thresholds"]["task_overdue"] == [2, 3, 5]
    bad = api.put(
        "/api/v1/settings/escalation_thresholds",
        headers=h(f),
        json={"value": {"task_overdue": [5, 3, 2]}},
    )
    assert bad.status_code == 422
    ok = api.put(
        "/api/v1/settings/escalation_thresholds",
        headers=h(f),
        json={"value": {**s["escalation_thresholds"], "task_overdue": [1, 2, 4]}},
    )
    assert ok.status_code == 200
    assert (
        api.put("/api/v1/settings/current_phase", headers=h(f), json={"value": 2}).status_code
        == 422
    )
    assert (
        api.put(
            "/api/v1/settings/current_phase",
            headers=h(f),
            json={"value": 2, "reason": "Learning month done"},
        ).status_code
        == 200
    )
    assert (
        api.put(
            "/api/v1/settings/ai_model", headers=h(jt), json={"value": "claude-haiku-5-5"}
        ).status_code
        == 403
    )
