"""The weekly review of running strategies: health by rule, Claude's view for Bimad only,
and a corrective task that waits in the queue."""

import asyncio
import json
from datetime import date
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.strategy import review
from app.modules.strategy.review import AIReviews, health
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_dailylog import sql
from tests.test_hats_availability import staff
from tests.test_strategy import add_draft, proposal


def _strategy(now: float | None, overdue: int = 0) -> dict[str, Any]:
    return {
        "starts_on": date(2027, 1, 1),
        "ends_on": date(2027, 4, 11),  # 100 days
        "measures": [{"start": 0, "now": now, "target": 10}],
        "overdue_tasks": overdue,
    }


def test_health_follows_the_numbers() -> None:
    day20, day40, day60 = date(2027, 1, 21), date(2027, 2, 10), date(2027, 3, 2)
    assert health(_strategy(None), day20)[0] == "on_track"  # results are not due yet
    assert health(_strategy(0), day20)[0] == "on_track"
    assert health(_strategy(3), day40)[0] == "on_track"
    assert health(_strategy(1), day40)[0] == "at_risk"
    assert health(_strategy(1), day60)[0] == "failing"
    assert health(_strategy(6), day60) == (
        "on_track",
        ["60% of the way to the targets after 60% of the time"],
    )
    assert health(_strategy(6, overdue=1), day60)[0] == "at_risk"
    # Nobody updated the measure: unknown, never counted as failing.
    assert health(_strategy(None), day60)[0] == "at_risk"
    assert health(_strategy(9), date(2027, 4, 20))[0] == "at_risk"


def test_weekly_review(api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, "2027-01-09T09:00:00")
    f = founder_session(api)["access_token"]
    abdul, at_ = staff(api, f, "Abdul")
    queen, _ = staff(api, f, "Queen")
    _, jt = staff(api, f, "Joy")
    r = api.post("/api/v1/objectives", headers=h(f), json={"title": "Grow hotel revenue"})
    add_draft(database, proposal(abdul, queen, r.json()["id"]))
    draft = api.get("/api/v1/queue", headers=h(f)).json()[0]
    r = api.post(f"/api/v1/queue/{draft['id']}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 200, r.text
    api.post(
        "/api/v1/hub",
        headers=h(jt),
        json={"body": "Hotel Eko cannot pay before June at all", "visibility": "bimad"},
    )
    at(monkeypatch, "2027-02-20T07:45:00")  # Saturday, about halfway
    title = ["Hotel Eko cannot pay before June at all: call them"]

    async def fake_run(
        capability: str, system: str, prompt: str, schema: Any, max_tokens: int = 0
    ) -> gateway.AIResult:
        assert capability == "strategy.review"
        pack = json.loads(prompt.split("\n", 1)[1])
        [s] = pack["strategies_to_review"]
        assert s["health"] == "at_risk" and s["assumptions"] == ["Hotels pay within 30 days"]
        out = {
            "ref": s["ref"],
            "summary": "Hotels are interested but pay late.",
            "advice": "adjust",
            "assumptions": [
                {"assumption": "Hotels pay within 30 days", "now": "wrong", "why": "One said June"}
            ],
            "refs": ["C1", "C99"],
            "task": {
                "person": "Abdul",
                "title": title[0],
                "due_on": "2027-02-24",
                "why": "Cash comes too late",
            },
        }
        res = {"reviews": [out, out | {"ref": "S-99"}]}
        return gateway.AIResult(AIReviews.model_validate(res), "m", 1, None)

    monkeypatch.setattr(gateway, "run", fake_run)

    def run() -> str:
        from app.core import db

        async def go() -> str:
            pool = db._pool
            await db.open_pool(database)
            try:
                return await review.job({})
            finally:
                await db.close_pool()
                db._pool = pool

        return asyncio.run(go())

    # A title that repeats Joy's private words is not proposed.
    assert run() == "1 reviewed, 0 tasks proposed"
    title[0] = "Ask each hotel for a 30% deposit"
    assert run() == "1 reviewed, 1 tasks proposed"
    assert run() == "1 reviewed, 1 tasks proposed"  # replaces the undecided one
    [i] = api.get("/api/v1/strategy/initiatives", headers=h(f)).json()
    url = f"/api/v1/strategy/initiatives/{i['id']}"
    [rev] = api.get(url, headers=h(f)).json()["reviews"]
    assert rev["advice"] == "adjust" and rev["assumptions"][0]["now"] == "wrong"
    assert [s["who"] for s in rev["sources"]] == ["Joy"] and "overdue" in " ".join(rev["reasons"])
    # The lead sees the health, not what Imperium thinks.
    lead = api.get(url, headers=h(at_)).json()
    assert lead["health"] == "at_risk" and lead["reviews"] == []

    # The task reaches Abdul only when Bimad approves it, and belongs to the strategy.
    [d] = [x for x in api.get("/api/v1/queue", headers=h(f)).json()]
    assert d["title"] == f"Corrective task for S-{i['number']}"
    before = len(lead["tasks"])
    api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(f), json={"decision": "approve"})
    tasks = api.get(url, headers=h(at_)).json()["tasks"]
    assert len(tasks) == before + 1
    assert any(t["title"] == title[0] and t["due_on"] == "2027-02-24" for t in tasks)

    # Without AI the numbers are still checked.
    async def refuse(*a: Any, **k: Any) -> gateway.AIResult:
        raise gateway.AIRefused("cap", "Monthly strategy limit reached")

    async def forget(c: asyncpg.Connection) -> None:
        await c.execute("delete from work.initiative_reviews")

    sql(database, forget)
    monkeypatch.setattr(gateway, "run", refuse)
    assert "by rule only" in run()
    [rev] = api.get(url, headers=h(f)).json()["reviews"]
    assert rev["health"] == "at_risk" and rev["summary"] is None
