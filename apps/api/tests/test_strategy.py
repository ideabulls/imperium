"""Sprint S11: strategy approval creates the whole chain; initiatives are
visible to their members without founder-only fields; status changes."""

import json
from datetime import date, timedelta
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
        json={"decision": "approve", "edited_body": fixed, "mistake_type": "not_useful"},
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

    # Daily Instructions show the tag on a strategy task.
    s = api.post(
        "/api/v1/instructions/items",
        headers=h(f),
        json={"user_id": abdul, "kind": "task", "text": "Book it", "task_id": tagged[0]["id"]},
    )
    assert s.status_code in (200, 201), s.text
    assert s.json()["items"][0]["initiative_number"] == i["number"]

    # The lead keeps the success measures up to date; a contributor cannot.
    kr = f"/api/v1/objectives/key-results/{d['metrics'][0]['id']}"
    assert api.patch(kr, headers=h(qt), json={"current_value": 1}).status_code == 403
    assert api.patch(kr, headers=h(at_), json={"target_value": 9}).status_code == 403
    assert api.patch(kr, headers=h(at_), json={"current_value": 1}).status_code == 200
    d = api.get(f"/api/v1/strategy/initiatives/{i['id']}", headers=h(f)).json()
    assert d["metrics"][0]["current_value"] == 1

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
    r = api.post(
        url,
        headers=h(f),
        json={"action": "succeed", "note": "Two signed.", "imperium_share": "partly"},
    ).json()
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


def _ai_answer(objective_ref: str) -> Any:
    from app.modules.strategy.engine import AIStrategies

    def prop(title: str, lead: str, owner: str) -> dict[str, Any]:
        return {
            "title": title,
            "category": "revenue_improvement",
            "objective_ref": objective_ref,
            "new_objective_title": None,
            "justification": "Hotels pay faster than schools.",
            "evidence": [{"type": "context", "ref": "C1", "label": "Bimad's input on hotels"}],
            "benefit": {"amount": 5000000, "currency": "ngn", "basis": "2 accounts"},
            "cost": {
                "amount": None,
                "currency": None,
                "basis": "No cost data yet",
                "staff_days": 6,
            },
            "risks": [{"risk": "Slow approvals", "mitigation": "Pilot first"}],
            "assumptions": ["Hotels need our service"],
            "challenges": [],
            "lead": lead,
            "contributors": ["Queen"],
            "tasks": [
                {
                    "title": "Call three hotels",
                    "owner": owner,
                    "due_on": "2027-01-13",
                    "definition_of_done": "Notes in Context",
                    "effort_size": "small",
                }
            ],
            "starts_on": "2027-01-11",
            "review_on": "2027-01-25",
            "ends_on": "2027-02-26",
            "metrics": [
                {"title": "Hotel meetings held", "unit": "meetings", "baseline": 0, "target": 3}
            ],
            "rank_reason": "High margin, low cost.",
        }

    return AIStrategies.model_validate(
        {
            "proposals": [
                prop("Hotel pilot", "Abdul", "Abdul"),
                prop("Ghost plan", "Nobody Known", "Abdul"),  # unknown person: dropped
                prop("Third", "Queen", "Queen"),
                prop("Fourth beyond the limit", "Queen", "Queen"),
            ],
            "note": "No cost figures in Imperium yet.",
        }
    )


def test_ask_for_strategies(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.ai import gateway

    at(monkeypatch, "2027-01-09T09:00:00")
    f = founder_session(api)["access_token"]
    staff(api, f, "Abdul")
    staff(api, f, "Queen", is_coordinator=True)
    _, at_ = staff(api, f, "Joy")

    # No objectives yet: Bimad is told, nothing is drafted, no AI call.
    calls: list[str] = []

    async def fake_run(cap: str, system: str, prompt: str, schema: Any, **_: Any) -> Any:
        calls.append(prompt)
        return gateway.AIResult(_ai_answer("O1"), "claude-opus-5-5", 400000, None)

    monkeypatch.setattr(gateway, "run", fake_run)
    assert api.post("/api/v1/strategy/ask", headers=h(at_), json={}).status_code == 403
    assert api.post("/api/v1/strategy/ask", headers=h(f), json={}).status_code == 202
    assert calls == []
    fn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(f)).json()["items"]]
    assert any("No active objectives" in t for t in fn)

    api.post("/api/v1/objectives", headers=h(f), json={"title": "Grow hotel revenue"})
    api.post(
        "/api/v1/hub",
        headers=h(f),
        json={"kind": "strategic_input", "body": "Hotels pay faster than schools."},
    )
    api.post(
        "/api/v1/hub",
        headers=h(at_),
        json={"kind": "profile_update", "body": "I also run events."},
    )
    r = api.post("/api/v1/strategy/ask", headers=h(f), json={"category": "revenue_improvement"})
    assert r.status_code == 202, r.text
    assert len(calls) == 1
    pack = json.loads(calls[0].split("Evidence pack as JSON:\n", 1)[1])
    kinds = [c["kind"] for c in pack["company_context_and_bimad_inputs"]]
    assert "strategic_input" in kinds and "profile_update" not in kinds
    assert pack["objectives"][0]["ref"] == "O1"
    assert {p["name"] for p in pack["people"]} == {"Abdul", "Queen", "Joy"}
    assert "Focus on the category revenue_improvement" in calls[0]
    assert "at most 3 strategies" in calls[0]

    # 3 allowed, 1 of them dropped (unknown person): 2 drafts, high risk.
    q = [
        d
        for d in api.get("/api/v1/queue", headers=h(f)).json()
        if d["capability_key"] == "strategy.propose"
    ]
    assert sorted(d["title"] for d in q) == ["Strategy: Hotel pilot", "Strategy: Third"]
    assert all(d["risk"] == "high" for d in q)
    hotel = next(d for d in q if d["title"].endswith("Hotel pilot"))
    assert hotel["body"]["benefit"]["currency"] == "NGN"
    assert "No cost figures" in hotel["rationale"]
    fn = [n["title"] for n in api.get("/api/v1/notifications", headers=h(f)).json()["items"]]
    assert any("2 strategy proposal(s) are waiting" in t and "1 dropped" in t for t in fn)

    # Approving the AI draft runs the same chain as before.
    r = api.post(f"/api/v1/queue/{hotel['id']}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 200, r.text
    assert len(api.get("/api/v1/strategy/initiatives", headers=h(f)).json()) == 1

    # Test an idea: exactly one proposal.
    r = api.post(
        "/api/v1/strategy/test-idea",
        headers=h(f),
        json={"idea": "We should only sell to schools this quarter."},
    )
    assert r.status_code == 202
    assert "Return exactly 1 proposal" in calls[-1] and "only sell to schools" in calls[-1]
    tested = [
        d
        for d in api.get("/api/v1/queue", headers=h(f)).json()
        if d["title"].startswith("Idea tested:")
    ]
    assert len(tested) == 1


def test_strategy_has_its_own_cap(api: TestClient, database: str) -> None:
    import asyncio

    from app.ai import gateway
    from app.core import db

    assert gateway.CAPABILITIES["strategy.propose"] == 1  # every output waits for Bimad
    assert gateway.SUB_CAPS["strategy."] == ("strategy_monthly_cap_usd", 20.0)

    async def go() -> Any:
        app_pool = db._pool
        await db.open_pool(database)
        try:
            return await gateway.sub_cap_left_usd("strategy.propose")
        finally:
            await db.close_pool()
            db._pool = app_pool

    assert asyncio.run(go()) == 20.0


def test_evidence_covers_four_weeks_outcomes_and_old_records(
    api: TestClient, database: str
) -> None:
    """Gap analysis 2026-12-22: busy reporters pushed out older reports, and nothing
    said how earlier strategies, tasks and decisions had turned out."""
    import asyncio

    import asyncpg

    from app.core import db
    from app.modules.strategy.engine import _same_subject, evidence_pack

    f = founder_session(api)["access_token"]
    joy, _ = staff(api, f, "Joy")
    abdul, _ = staff(api, f, "Abdul")
    day = date(2027, 2, 13)

    async def go() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        await db.open_pool(database)
        try:
            async with db.transaction() as c:
                for back in range(1, 28):
                    for uid in (joy, abdul):
                        await _day(c, uid, day - timedelta(days=back), 20 if uid == joy else 2)
                await c.execute(
                    """insert into work.checkins (user_id, day, status)
                       values ($1::uuid, '2026-06-01', 'submitted')""",
                    abdul,
                )
                await _answer(c, abdul, date(2026, 6, 1), "Two buyers want cheap energy meters", 0)
                await c.execute(
                    """insert into work.tasks (title, owner_id, state, proof, helped, verified_at)
                       values ('Call the ministry', $1::uuid, 'verified', 'Letter signed',
                               'yes', now()),
                              ('Print flyers', $1::uuid, 'cancelled', null, null, null)""",
                    joy,
                )
                await c.execute(
                    """insert into work.decisions (title, decision, decided_on, status,
                               reversed_reason)
                       values ('Lagos fair', 'Book a stand', '2027-02-01', 'reversed',
                               'Too costly')"""
                )
                oid = await c.fetchval(
                    "insert into work.objectives (quarter, title) values ('2027-Q1', 'Grow') "
                    "returning id"
                )
                await c.execute(
                    """insert into work.initiatives (title, category, objective_id, lead_id,
                               justification, starts_on, review_on, ends_on, status,
                               outcome_note, closed_at, benefit_amount, benefit_currency)
                       values ('Event push', 'new_business', $1, $2::uuid, 'Fairs', '2027-01-01',
                               '2027-01-15', '2027-02-01', 'failed', 'No client came',
                               now(), 500000, 'NGN')""",
                    oid,
                    joy,
                )
                await c.execute(
                    """insert into ai.drafts (capability_key, title, body, status, decided_at,
                               reject_reason, mistake_type)
                       values ('strategy.propose', 'Strategy: open Abuja', '{}', 'rejected',
                               now(), 'No budget', 'not_useful')"""
                )
                facts, refs = await evidence_pack(c, day)
                older = await _same_subject(c, "energy monitoring", refs["records"])
                return facts, refs, older
        finally:
            await db.close_pool()

    async def _answer(c: asyncpg.Connection, uid: str, d: date, text: str, order: int) -> None:
        await c.execute(
            """insert into work.checkin_items (checkin_id, kind, prompt, answer, sort_order)
               select id, 'core', 'What happened?', $3, $4 from work.checkins
                where user_id = $1::uuid and day = $2""",
            uid,
            d,
            {"value": text},
            order,
        )

    async def _day(c: asyncpg.Connection, uid: str, d: date, answers: int) -> None:
        await c.execute(
            "insert into work.checkins (user_id, day, status) values ($1::uuid, $2, 'submitted')",
            uid,
            d,
        )
        # Joy writes ten times as much as Abdul.
        for n in range(answers):
            await _answer(c, uid, d, "x" * 250, n)
        await _answer(c, uid, d, "Nothing.", 99)

    facts, refs, older = asyncio.run(go())
    answers = facts["checkin_answers"]
    assert min(a["day"] for a in answers if a["person"] == "Abdul") == "2027-01-17"
    assert len([a for a in answers if a["person"] == "Joy"]) == 250
    assert "Nothing." not in [a["answer"] for a in answers]
    lengths = {a["day"]: len(a["answer"]) for a in answers}
    assert lengths["2027-02-12"] == 250 and lengths["2027-01-17"] == 160

    tasks = {t["title"]: t for t in facts["finished_tasks"]}
    assert tasks["Call the ministry"]["proof"] == "Letter signed"
    assert tasks["Call the ministry"]["recommendation_helped"] == "yes"
    assert tasks["Print flyers"]["result"] == "cancelled"
    assert facts["withdrawn_decisions"][0]["reason"] == "Too costly"
    closed = facts["closed_initiatives"][0]
    assert closed["what_happened"] == "No client came" and closed["result"] == "failed"
    assert closed["expected_benefit"] == "NGN 500,000" and closed["actual_benefit"] is None
    assert facts["rejected_proposals"][0]["reason"] == "No budget"
    assert facts["active_initiatives"] == []

    # Eight months old, and found again by its subject.
    assert [(x["ref"], x["answer"]) for x in older] == [
        ("X1", "Two buyers want cheap energy meters")
    ]
    assert refs["records"]["X1"][0] == "checkin_item"
