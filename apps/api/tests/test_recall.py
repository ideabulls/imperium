"""Maturity Monitor part 4: Imperium reads past corrections, from a set day on."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.brief import engine
from app.modules.learning import recall
from tests.test_auth_users import h
from tests.test_brief import setup
from tests.test_checkins import at
from tests.test_learning_report import URL, decided, items, measures, run_sql, unit
from tests.test_strategy import _ai_answer


def _corrections(abdul: str) -> list[tuple[Any, ...]]:
    return [
        decided("2027-02-20T10:00:00", "edited_approved", "wrong_priority", who=abdul),
        decided("2027-02-19T10:00:00", "edited_approved", "wording", who=abdul),
        decided("2026-10-01T10:00:00", "rejected", "wrong_fact", who=abdul),  # too old
        decided("2027-02-19T10:00:00", who=abdul),  # approved unchanged: not a correction
        (
            """insert into ai.drafts (capability_key, title, body, status, mistake_type,
                   reject_reason, decided_at)
               values ('ask.answer', 'Answer to a question', '{"answer": "Joy leads sales."}',
                       'rejected', 'wrong_person', 'Abdul leads sales', '2027-02-20T09:00+01:00'),
                      ('ask.answer', 'Answer to a question', '{"answer": "Too long."}',
                       'rejected', 'not_useful', 'Too long', '2027-02-20T09:00+01:00')""",
        ),
        unit("fact", "Price list", "2027-02-01T10:00:00"),
        unit("fact", "Zebra", "2027-02-01T10:00:00"),
        (
            """insert into work.decisions (title, decision, decided_on, status)
               values ('No free pilots', 'We never work free', '2027-01-10', 'active'),
                      ('Old rule', 'x', '2027-01-09', 'reversed')""",
        ),
    ]


def _fake(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    async def fake(cap: str, system: str, prompt: str, schema: Any, **_: Any) -> Any:
        seen.append({"system": system, "facts": json.loads(prompt.split("\n", 1)[1])})
        p = {
            "kind": "instruction",
            "person": "Abdul",
            "text": "Send the quote by noon",
            "why": "It is late.",
            "risk": "low",
        }
        if schema is not engine.AIBrief:
            p["used"] = ["[k1]", "D1", "K99"]
        out = schema.model_validate({"headline": "Fine", "sections": [], "proposals": [p]})
        return gateway.AIResult(out, "m", 100, None)

    monkeypatch.setattr(gateway, "run", fake)
    return seen


def test_brief_reads_corrections_only_from_the_start_date(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, abdul, _ = setup(api, monkeypatch)
    run_sql(database, *_corrections(abdul))
    seen = _fake(monkeypatch)

    # During the baseline Claude gets exactly what it got before.
    at(monkeypatch, "2027-02-19T10:31:00")
    api.post("/api/v1/brief/run", headers=h(f))
    assert seen[0]["system"] == engine.SYSTEM and "past_corrections" not in seen[0]["facts"]

    at(monkeypatch, "2027-02-22T10:31:00")
    api.post("/api/v1/brief/run", headers=h(f))
    facts = seen[1]["facts"]
    assert seen[1]["system"].endswith(recall.BRIEF_RULES)
    got = facts["past_corrections"]
    # real mistakes first, wording last; another kind of draft only for a wrong fact or person
    assert [c["mistake"] for c in got] == [
        "wrong priority or timing",
        "wrong person or area",
        "wording only",
    ]
    assert got[0]["person"] == "Abdul" and got[0]["what"] == (
        "Imperium wrote: Call the bank You changed it to: Call by noon"
    )
    assert got[1]["result"] == "rejected" and got[1]["reason"] == "Abdul leads sales"
    # only knowledge that shares words with today's open work
    assert [k["title"] for k in facts["approved_knowledge"]] == ["Price list"]
    assert [d["title"] for d in facts["active_decisions"]] == ["No free pilots"]

    q = [
        d
        for d in api.get("/api/v1/queue", headers=h(f)).json()
        if d["body"].get("day") == "2027-02-22"
    ]
    assert q[0]["rationale"] == "It is late. Based on: Price list; No free pilots."
    r = api.post(f"/api/v1/queue/{q[0]['id']}/decide", headers=h(f), json={"decision": "approve"})
    assert r.status_code == 200, r.text
    run_sql(
        database,
        (
            "update ai.drafts set decided_at = '2027-02-22T11:00+01:00' where id = $1::uuid",
            q[0]["id"],
        ),
    )
    page = api.post(f"{URL}/run?week=2027-02-22", headers=h(f)).json()
    used = items(page, "used")[0]
    assert used["text"] == "Daily Instructions line for Abdul: Send the quote by noon"
    assert used["detail"] == "Used: Price list; Decision: No free pilots"


def test_correction_tile_says_what_was_read(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, abdul, _ = setup(api, monkeypatch)
    run_sql(
        database,
        decided("2027-02-10T10:00:00", "rejected", "wrong_fact", who=abdul),
        *[decided(f"2027-02-1{d}T10:00:00", who=abdul) for d in range(1, 6)],
    )
    at(monkeypatch, "2027-02-20T07:30:00")
    m = measures(api.post(f"{URL}/run", headers=h(f)).json())["corrections"]
    assert "starts reading past corrections on 22 Feb 2027" in m["detail"]
    run_sql(
        database,
        decided("2027-02-23T10:00:00", who=abdul),
        decided("2027-02-24T10:00:00", "rejected", "wrong_fact", True, abdul),
        (
            """update ai.drafts set read_corrections = array(
                   select id from ai.drafts where mistake_type is not null
                      and decided_at < '2027-02-20')
                where decided_at > '2027-02-20'""",
        ),
    )
    at(monkeypatch, "2027-02-27T07:30:00")
    m = measures(api.post(f"{URL}/run", headers=h(f)).json())["corrections"]
    assert m["value"] == "6 of 7"
    assert "In 2 of them Imperium had read the earlier correction, and 1 of those" in m["detail"]


def test_strategy_reviews_read_corrections(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, abdul, _ = setup(api, monkeypatch)
    api.post(
        "/api/v1/objectives",
        headers=h(f),
        json={"quarter": "2027-Q1", "title": "Grow revenue", "key_results": []},
    )
    run_sql(
        database,
        *_corrections(abdul),
        (
            """insert into ai.drafts (capability_key, title, body, status, mistake_type,
                   reject_reason, decided_at)
               values ('strategy.propose', 'Strategy: Hotels', '{"title": "Hotels"}', 'rejected',
                       'not_useful', 'No budget', '2027-02-20T09:00+01:00')""",
        ),
    )
    prompts: list[tuple[str, str]] = []

    async def fake(cap: str, system: str, prompt: str, *a: Any, **_: Any) -> Any:
        prompts.append((system, prompt))
        return gateway.AIResult(_ai_answer("O1"), "m", 100, None)

    monkeypatch.setattr(gateway, "run", fake)
    for day in ("2027-02-19", "2027-02-22"):
        at(monkeypatch, f"{day}T09:00:00")
        r = api.post("/api/v1/strategy/ask", headers=h(f), json={})
        assert r.status_code == 202, r.text
    assert "past_corrections" not in prompts[0][1] and recall.RULES not in prompts[0][0]
    pack = json.loads(prompts[1][1].split("Evidence pack as JSON:\n")[1])
    assert prompts[1][0].endswith(recall.RULES)
    assert {(c["about"], c["reason"]) for c in pack["past_corrections"]} == {
        ("strategy", "No budget"),
        ("answer to a question", "Abdul leads sales"),
    }


def test_bimad_can_move_the_start_date(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f, _, at_ = setup(api, monkeypatch)
    url = "/api/v1/settings/corrections_from"
    assert api.put(url, headers=h(at_), json={"value": "2027-01-04"}).status_code == 403
    assert api.put(url, headers=h(f), json={"value": "soon"}).status_code == 422
    assert api.put(url, headers=h(f), json={"value": "2027-01-04"}).status_code == 200
    seen = _fake(monkeypatch)
    api.post("/api/v1/brief/run", headers=h(f))
    assert seen[0]["facts"]["past_corrections"] == []
