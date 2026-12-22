"""The Strategic Intelligence Note: Claude proposes connections, the code keeps only what
real records support, hypotheses grow over days, and only Bimad sees or decides them."""

import asyncio
import json
from datetime import date
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.strategy import note
from app.modules.strategy.note import AINote, standing
from tests.test_auth_users import founder_session, h
from tests.test_checkins import at
from tests.test_dailylog import sql
from tests.test_hats_availability import staff
from tests.test_strategy import _ai_answer

DAY = "2027-01-06"


def _refs(pack: dict[str, Any], needle: str) -> str:
    """The ref of the record that holds the words."""
    for rows in pack.values():
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and needle in json.dumps(r, ensure_ascii=False):
                return str(r["ref"])
    raise AssertionError(f"{needle!r} not read")


def _item(kind: str, text: str, refs: list[str], hyp: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "text": text, "why": "Growth", "refs": refs, "hypothesis": hyp}


def _hyp(ref: str, claimed: str, pro: list[str], con: list[str] | None = None) -> dict[str, Any]:
    return {
        "ref": ref,
        "kind": "opportunity",
        "statement": "Customers may want energy monitoring",
        "standing": claimed,
        "rivals": ["The event was simply well attended"],
        "evidence_for": [{"ref": r, "shows": "interest"} for r in pro],
        "evidence_against": [{"ref": r, "shows": "refused"} for r in con or []],
        "missing": [
            {"what": "Budget", "person": "Abdul", "question": "What would the hotel pay?"},
            {"what": "Size", "person": "Nobody", "question": "How many asked?"},
        ],
        "search_words": ["energy", "Meter", "energy"],
    }


def _post(api: TestClient, token: str, body: str, **extra: Any) -> None:
    r = api.post("/api/v1/hub", headers=h(token), json={"body": body} | extra)
    assert r.status_code in (200, 201), r.text


def test_note_connects_and_remembers(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    at(monkeypatch, f"{DAY}T10:40:00")
    monkeypatch.setattr(note, "FIRST_DAYS", 400)  # test posts carry the real date
    f = founder_session(api)["access_token"]
    _, jt = staff(api, f, "Joy")
    _, at_ = staff(api, f, "Abdul")
    _post(api, jt, "Visitors at the fair asked about energy monitoring", kind="happening")
    _post(api, at_, "A hotel asked if we can watch its power use", kind="happening")
    _post(api, f, "Product innovation is a priority", kind="strategic_input")
    packs: list[dict[str, Any]] = []
    answers: list[Any] = []

    async def fake_run(
        capability: str, system: str, prompt: str, schema: Any, max_tokens: int = 0
    ) -> gateway.AIResult:
        assert capability == "strategy.note" and schema is AINote
        packs.append(json.loads(prompt.split("\n", 1)[1]))
        out = answers.pop(0)(packs[-1])
        if isinstance(out, Exception):
            raise out
        return gateway.AIResult(AINote.model_validate(out), "m", 300_000, None)

    monkeypatch.setattr(gateway, "run", fake_run)
    url = "/api/v1/strategy/note"

    # The note follows the brief, and only Bimad has it.
    assert api.get(url, headers=h(jt)).status_code == 403
    assert api.get(url, headers=h(f)).json()["status"] == "none"
    assert api.post(f"{url}/run", headers=h(f)).status_code == 409

    async def brief(c: asyncpg.Connection) -> None:
        await c.execute("insert into work.briefs (day) values ($1)", date.fromisoformat(DAY))

    sql(database, brief)

    def first(p: dict[str, Any]) -> dict[str, Any]:
        joy, hotel = _refs(p, "Visitors at the fair"), _refs(p, "A hotel asked")
        plan = _refs(p, "Product innovation")
        assert {joy, hotel, plan} <= set(p["new_since_last_note"])
        return {
            "headline": "Two signals may belong together",
            "items": [
                _item("opportunity", "Energy monitoring may be wanted", [joy, hotel, plan], "N1"),
                _item("signal", "Invented claim", ["C99"]),
                _item("pattern", "One record is no pattern", [joy, joy]),
            ],
            "hypotheses": [
                _hyp("N1", "supported", [joy, hotel, "C99"]),
                _hyp("N2", "unproven", ["Z1"]),
            ],
        }

    answers.append(first)
    assert api.post(f"{url}/run", headers=h(f)).status_code == 202
    n = api.get(url, headers=h(f)).json()
    assert n["status"] == "ready" and n["cost_usd"] == 0.3
    assert [i["text"] for i in n["items"]] == ["Energy monitoring may be wanted"]
    src = n["items"][0]["sources"]
    assert {s["who"] for s in src} == {"Joy", "Abdul", "Bimad"} and {s["label"] for s in src} == {
        "raw"
    }
    [hyp] = n["hypotheses"]
    assert hyp["status"] == "supported" and len(hyp["evidence_for"]) == 2
    assert [m["person"] for m in hyp["missing"]] == ["Abdul", None]
    told = [x["title"] for x in api.get("/api/v1/notifications", headers=h(f)).json()["items"]]
    assert "Strategic Intelligence Note: Two signals may belong together" in told
    staff_told = api.get("/api/v1/notifications", headers=h(jt)).json()["items"]
    assert not any("energy" in x["title"].lower() for x in staff_told)

    # Bimad marks it; the next day reads the mark and the open hypothesis.
    r = api.post(f"{url}/items/0/mark", headers=h(f), json={"day": DAY, "mark": "useful"})
    assert r.json()["items"][0]["mark"] == "useful"
    r = api.post(f"{url}/items/5/mark", headers=h(f), json={"day": DAY, "mark": "useful"})
    assert r.status_code == 404

    at(monkeypatch, "2027-01-07T10:40:00")

    async def next_day(c: asyncpg.Connection) -> None:
        await c.execute("insert into work.briefs (day) values ('2027-01-07')")

    sql(database, next_day)
    # Nothing new since yesterday: no request to Claude.
    api.post(f"{url}/run", headers=h(f))
    quiet = api.get(url, headers=h(f)).json()
    assert quiet["status"] == "ready" and quiet["items"] == [] and len(packs) == 1
    assert quiet["headline"].startswith("Nothing new")

    _post(api, at_, "The hotel said it will not pay for power reports", kind="concern")

    async def fresh(c: asyncpg.Connection) -> None:
        await c.execute(
            """update knowledge.hub_posts set created_at = '2027-01-07 09:00+01'
                where body like 'The hotel said%'"""
        )
        await c.execute("update work.briefs set note = null where day = '2027-01-07'")

    sql(database, fresh)

    def second(p: dict[str, Any]) -> dict[str, Any]:
        assert p["new_since_last_note"] == [_refs(p, "will not pay")]
        assert p["earlier_notes"][0]["marked"] == "useful"
        [known] = p["open_hypotheses"]
        assert known["standing"] == "supported" and len(known["for"]) == 2
        return {
            "headline": "x",
            "items": [],
            "hypotheses": [_hyp(known["ref"], "weakened", [], [_refs(p, "will not pay")])],
        }

    answers.append(second)
    api.post(f"{url}/run", headers=h(f))
    n = api.get(url, headers=h(f)).json()
    assert n["items"] == [] and "Nothing in the new reports connects" in n["headline"]
    [now] = api.get("/api/v1/strategy/hypotheses", headers=h(f)).json()
    assert now["id"] == hyp["id"] and now["status"] == "weakened"
    assert len(now["evidence_for"]) == 2 and len(now["evidence_against"]) == 1
    assert now["first_seen"] == DAY and now["last_seen"] == "2027-01-07"

    # Only Bimad decides, and a refusal says why.
    vurl = f"/api/v1/strategy/hypotheses/{hyp['id']}/verdict"
    assert (
        api.post(vurl, headers=h(at_), json={"verdict": "confirmed"}).status_code == 403
        and api.get("/api/v1/strategy/hypotheses", headers=h(at_)).status_code == 403
    )
    assert api.post(vurl, headers=h(f), json={"verdict": "rejected"}).status_code == 422
    r = api.post(vurl, headers=h(f), json={"verdict": "rejected", "note": "No budget"})
    assert r.json()["status"] == "rejected"
    assert api.get("/api/v1/strategy/hypotheses", headers=h(f)).json() == []

    # A spent budget stops the note and says so.
    answers.append(lambda p: gateway.AIRefused("cap", "Monthly strategy limit reached"))

    async def again(c: asyncpg.Connection) -> None:
        await c.execute("update work.briefs set note = null where day = '2027-01-07'")

    sql(database, again)
    api.post(f"{url}/run", headers=h(f))
    off = api.get(url, headers=h(f)).json()
    assert off["status"] == "off" and off["reason"] == "Monthly strategy limit reached"
    assert packs[-1]["hypotheses_bimad_decided"][0]["why"] == "No budget"

    r = api.post(vurl, headers=h(f), json={"verdict": "reopen"})
    assert r.json()["status"] == "unproven" and r.json()["verdict_note"] is None


def test_records_decide_the_standing() -> None:
    joy, joy2, abdul = ({"id": i, "who": w} for i, w in (("1", "Joy"), ("2", "Joy"), ("3", "A")))
    assert standing("supported", [joy, joy2], []) == "unproven"  # one person, twice
    assert standing("supported", [joy, abdul], []) == "supported"
    assert standing("weakened", [joy, abdul], []) == "unproven"  # nothing speaks against it
    assert standing("weakened", [joy], [abdul]) == "weakened"


def test_note_follows_the_morning_brief(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import db
    from app.jobs.handlers import deadline_and_analysis

    at(monkeypatch, f"{DAY}T10:30:00")
    founder_session(api)

    async def go() -> list[Any]:
        pool = db._pool
        await db.open_pool(database)
        try:
            for _ in range(2):
                await deadline_and_analysis({"day": DAY})
            async with db.connection() as c:
                return [
                    r["payload"]
                    for r in await c.fetch(
                        "select payload from ops.jobs where kind = 'strategy.note'"
                    )
                ]
        finally:
            await db.close_pool()
            db._pool = pool

    assert asyncio.run(go()) == [{"day": DAY}]
    assert gateway.CAPABILITIES["strategy.note"] == 1


def test_a_gap_becomes_a_question_and_the_answer_comes_back(
    api: TestClient, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    at(monkeypatch, f"{DAY}T08:15:00")
    monkeypatch.setattr(note, "FIRST_DAYS", 400)
    f = founder_session(api)["access_token"]
    _, jt = staff(api, f, "Joy")
    abdul, at_ = staff(api, f, "Abdul")
    staff(api, f, "Queen")
    api.post("/api/v1/objectives", headers=h(f), json={"title": "Grow hotel revenue"})
    _post(api, jt, "Hotel Eko wants to leave their current energy supplier", visibility="bimad")
    _post(api, jt, "Fair visitors liked energy monitoring", kind="happening")
    packs: list[dict[str, Any]] = []
    ideas: list[str] = []

    async def fake_run(
        capability: str, system: str, prompt: str, schema: Any, max_tokens: int = 0
    ) -> gateway.AIResult:
        if capability == "strategy.propose":
            ideas.append(prompt)
            return gateway.AIResult(_ai_answer("O1"), "m", 1, None)
        packs.append(json.loads(prompt.split("\n", 1)[1]))
        p = packs[-1]
        known = p["open_hypotheses"]
        ref = known[0]["ref"] if known else "N1"
        h_ = _hyp(ref, "unproven", [_refs(p, "Fair visitors")])
        leak = "Is it true that Hotel Eko wants to leave their current supplier?"
        h_["missing"] = [
            {"what": "Supplier", "person": "Abdul", "question": leak},
            {"what": "Budget", "person": "Abdul", "question": "What do hotels pay for power?"},
            {"what": "Budget", "person": "Abdul", "question": "What do hotels spend on repairs?"},
        ]
        if known and known[0]["questions"][0]["state"] == "answered":
            h_["evidence_for"].append(
                {"ref": known[0]["questions"][0]["ref"], "shows": "They pay a lot"}
            )
        out = {"headline": "x", "items": [], "hypotheses": [h_]}
        return gateway.AIResult(AINote.model_validate(out), "m", 1, None)

    monkeypatch.setattr(gateway, "run", fake_run)

    async def brief(c: asyncpg.Connection) -> None:
        await c.execute("insert into work.briefs (day) values ($1)", date.fromisoformat(DAY))

    sql(database, brief)

    def run() -> dict[str, Any]:
        assert api.post("/api/v1/strategy/note/run", headers=h(f)).status_code == 202
        rows = api.get("/api/v1/strategy/hypotheses", headers=h(f)).json()
        assert len(rows) == 1
        return dict(rows[0])

    def questions() -> list[dict[str, Any]]:
        rows = api.get("/api/v1/queue", headers=h(f)).json()
        return [d for d in rows if d["capability_key"] == "followup.question"]

    # Joy's private words are never put to Abdul, and one open question each is enough.
    hyp = run()
    [draft] = questions()
    assert draft["body"]["question"] == "What do hotels pay for power?"
    assert draft["subject_name"] == "Abdul" and draft["risk"] == "medium"
    assert hyp["questions"][0]["state"] == "waiting_for_bimad"
    # Nothing has reached Abdul.
    today = api.get("/api/v1/checkins/today", headers=h(at_)).json()
    assert "hotels pay" not in json.dumps(today)
    run()
    assert len(questions()) == 1

    api.post(f"/api/v1/queue/{draft['id']}/decide", headers=h(f), json={"decision": "approve"})
    today = api.get("/api/v1/checkins/today", headers=h(at_)).json()
    [item] = [i for i in today["items"] if "hotels pay" in i["prompt"]]
    r = api.put(
        f"/api/v1/checkins/today/items/{item['id']}",
        headers=h(at_),
        json={"answer": "About two million a month"},
    )
    assert r.status_code == 200
    # The answer comes back as evidence, and a new gap may be asked.
    hyp = run()
    answered = packs[-1]["open_hypotheses"][0]["questions"][0]
    assert answered["answer"] == "About two million a month"
    assert [q["state"] for q in hyp["questions"]] == ["answered", "waiting_for_bimad"]
    assert hyp["questions"][0]["answer"] == "About two million a month"
    assert {e["who"] for e in hyp["evidence_for"]} == {"Joy", "Abdul"}

    # One button makes it a strategy proposal to weigh; staff cannot press it.
    url = f"/api/v1/strategy/hypotheses/{hyp['id']}"
    assert api.post(f"{url}/propose", headers=h(at_)).status_code == 403
    assert api.post(f"{url}/propose", headers=h(f)).status_code == 202
    assert "Customers may want energy monitoring" in ideas[0] and "not a fact" in ideas[0]
    assert "They pay a lot" in ideas[0]

    assert api.post(f"{url}/propose", headers=h(f)).status_code == 409
    # A decided hypothesis asks nothing more.
    r = api.post(f"{url}/verdict", headers=h(f), json={"verdict": "confirmed"})
    assert r.json()["proposal"] == "draft" and questions() == []
