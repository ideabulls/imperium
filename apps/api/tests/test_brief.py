"""Sprint 5: AI gateway, daily analysis and the Chairman Brief."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.brief import engine
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_hats_availability import staff


def setup(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str, str]:
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    staff(api, f, "Joy")
    at(monkeypatch, "2027-01-01T16:00:00")  # Friday: Abdul's Daily Log
    r = api.put(
        "/api/v1/daily-log/2027-01-01",
        headers=h(at_),
        json={
            "did": "Visited two clients",
            "blocked": "Nothing",
            "need": "Approval for the discount",
            "learned": "Client X pays only after a call",
        },
    )
    assert r.status_code == 200, r.text
    at(monkeypatch, "2027-01-04T10:31:00")
    t = api.post("/api/v1/tasks", headers=h(f), json={"title": "Send quote", "owner_id": abdul})
    tid = t.json()["id"]
    api.post(f"/api/v1/tasks/{tid}/actions", headers=h(at_), json={"action": "acknowledge"})
    api.post(
        f"/api/v1/tasks/{tid}/actions",
        headers=h(at_),
        json={"action": "block", "note": "Waiting for price list"},
    )
    api.get("/api/v1/checkins/today", headers=h(at_))
    api.post("/api/v1/checkins/today/submit", headers=h(at_))
    return f, abdul, at_


def test_rules_only_brief(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, _, _ = setup(api, monkeypatch)
    # No API key in tests: the brief falls back to rules and still appears.
    r = api.post("/api/v1/brief/run", headers=h(f))
    assert r.status_code == 202
    page = api.get("/api/v1/brief", headers=h(f)).json()
    b = page["brief"]
    assert b["status"] == "ready" and b["mode"] == "rules" and b["ai_note"]
    keys = {s["key"]: s for s in b["sections"]}
    assert "Approval for the discount" in keys["decisions"]["items"][0]["text"]
    assert any("price list" in i["text"] for i in keys["blocked"]["items"])
    assert keys["missed"]["items"][0]["person"] == "Joy"
    r = api.post("/api/v1/brief/reviewed", headers=h(f)).json()
    assert r["brief"]["status"] == "reviewed"


def test_ai_brief_and_proposals(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, abdul, _ = setup(api, monkeypatch)
    seen: dict[str, Any] = {}

    class FakeMessages:
        async def parse(self, **kw: Any) -> Any:
            seen.update(kw)
            out = engine.AIBrief(
                headline="Sales is blocked on pricing.",
                sections=[
                    engine.BriefSection(
                        key="blocked",
                        items=[
                            engine.BriefItem(
                                text="#1 Send quote: waiting for price list", person="Abdul"
                            )
                        ],
                    )
                ],
                proposals=[
                    engine.Proposal(
                        kind="instruction",
                        person="Abdul",
                        text="Call Queen for the price list",
                        why="Unblocks #1",
                        risk="low",
                    ),
                    engine.Proposal(
                        kind="followup",
                        person="Abdul",
                        text="Did the client accept?",
                        why="Close the loop",
                        risk="medium",
                    ),
                    engine.Proposal(
                        kind="followup", person="Nobody", text="x", why="y", risk="low"
                    ),
                ],
            )
            return SimpleNamespace(
                parsed_output=out,
                stop_reason="end_turn",
                model="claude-opus-5-5",
                usage=SimpleNamespace(input_tokens=10_000, output_tokens=2_000),
            )

    class FakeClient:
        def __init__(self, **_: Any) -> None:
            self.beta = SimpleNamespace(messages=FakeMessages())

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway.anthropic, "AsyncAnthropic", FakeClient)
    api.post("/api/v1/brief/run", headers=h(f))
    page = api.get("/api/v1/brief", headers=h(f)).json()
    b = page["brief"]
    assert b["mode"] == "ai" and b["headline"] == "Sales is blocked on pricing."
    assert b["rules_sections"] and b["cost_usd"] == pytest.approx(0.08)
    assert seen["model"] == "claude-opus-5-5" and seen["fallbacks"] == "default"
    assert '"Abdul"' in seen["messages"][0]["content"]
    assert page["pending_proposals"] == 2 and page["month_spent_usd"] == pytest.approx(0.08)
    q = api.get("/api/v1/queue", headers=h(f)).json()
    assert {d["capability_key"] for d in q} == {"instruction.item", "followup.question"}
    assert all(d["subject_user_id"] == abdul for d in q)
    # Approving the instruction puts it on Abdul's sheet.
    ins = next(d for d in q if d["capability_key"] == "instruction.item")
    api.post(f"/api/v1/queue/{ins['id']}/decide", headers=h(f), json={"decision": "approve"})
    board = api.get("/api/v1/instructions/board", headers=h(f)).json()
    row = next(r for r in board["rows"] if r["full_name"] == "Abdul")
    assert row["sheet"]["items"][0]["source"] == "ai"


def test_budget_and_phase_guards(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncpg

    from app.core import db

    async def go() -> tuple[str, str]:
        await db.open_pool(database)
        try:
            conn = await asyncpg.connect(database)
            await conn.execute(
                """insert into ops.budget_periods (month, spent_usd_micros)
                   values (date_trunc('month', now() at time zone 'Africa/Lagos')::date,
                           100000000)"""
            )
            await conn.close()
            out = []
            for cap in ("analysis.daily", "task.suggest"):
                try:
                    await gateway.run(cap, "s", "p", engine.AIBrief)
                    out.append("ran")
                except gateway.AIRefused as e:
                    out.append(e.result)
            return out[0], out[1]
        finally:
            await db.close_pool()

    budget, phase = asyncio.run(go())
    assert budget == "refused_budget" and phase == "refused_phase"
