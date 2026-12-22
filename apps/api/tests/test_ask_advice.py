"""Everything shared is knowledge, and Ask Imperium gives advice (Bimad 2026-12-22)."""

import json
from typing import Any

import pytest

from app.ai import gateway
from app.modules.brain.advice import AIAdvice, wants_advice
from app.modules.brain.ask import AIAnswer
from tests.test_answer_library import Library, _own, lib  # noqa: F401
from tests.test_auth_users import h


def share(lib: Library, body: str, token: str | None = None, **more: Any) -> str:  # noqa: F811
    r = lib.api.post("/api/v1/hub", headers=h(token or lib.at), json={"body": body} | more)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


@pytest.fixture
def ai(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Claude's stand-in: answers with every record it was given as its source."""
    seen: list[dict[str, Any]] = []

    async def fake(cap: str, system: str, prompt: str, schema: Any, **_: Any) -> Any:
        facts = json.loads(prompt.split("as JSON:\n", 1)[1])
        seen.append({"cap": cap, "system": system, "facts": facts, "text": prompt})
        out: Any
        if schema is AIAdvice:
            refs = [
                x["ref"] for v in facts.values() if isinstance(v, list) for x in v if "ref" in x
            ]
            out = AIAdvice(
                recommendation="Start with cement companies.",
                reasons=["Three buyers asked for it."],
                alternatives=["Buyers were only polite: ask for a deposit"],
                risks=[],
                next_steps=["Abdul calls them by Friday."],
                unknown=["Their budgets."],
                conflicts=["Joy says two buyers, Abdul says three."],
                used=[f"[{r}]" for r in refs] + ["Z99"],
            )
        else:
            ids = [x["id"] for v in facts.values() for x in v]
            out = AIAnswer(answered=True, answer="Yusuf does.", used_ids=ids)
        return gateway.AIResult(out, "m", 0, None)

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway, "run", fake)
    return seen


def test_which_questions_ask_for_advice() -> None:
    for q in (
        "Should Afroshine hire more sales people?",
        "How can we get more clients?",
        "What is holding back our growth?",
        "Compare Lagos and Abuja for the new office",
        "How do we win the ministry contract?",
    ):
        assert wants_advice(q), q
    for q in ("Who is in marketing", "What is our VAT number?", "How do I claim expenses?"):
        assert not wants_advice(q), q


def test_a_shared_post_answers_a_question(lib: Library, ai: list[dict[str, Any]]) -> None:  # noqa: F811
    """Reported 2026-12-22: context that was shared everywhere was never used."""
    post = share(lib, "Yusuf now looks after our marketing campaigns.")
    lib.api.post(
        f"/api/v1/hub/{post}/comments", headers=h(lib.jt), json={"body": "Since December."}
    )
    r = lib.ask("Who is in marketing")
    assert r["status"] == "pending" and ai[0]["cap"] == "ask.answer"
    p = ai[0]["facts"]["shared_posts"][0]
    assert p["shared_by"] == "Abdul" and "Since December." in p["replies"]
    assert lib.sql("select count(*) from knowledge.gaps") == 0
    d = lib.api.get("/api/v1/queue", headers=h(lib.f)).json()[0]
    lib.api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(lib.f), json={"decision": "approve"})
    r = lib.api.get("/api/v1/ask/mine", headers=h(lib.jt)).json()[0]
    assert r["answer"] == "Yusuf does." and "post" in [s["kind"] for s in r["sources"]]
    # used again until someone shares something newer about it
    assert lib.reused("Who is in marketing?")
    share(lib, "Hussain takes over marketing.")
    assert not lib.reused("Who is in marketing?")


def test_shared_posts_with_ai_off(lib: Library) -> None:  # noqa: F811
    share(lib, "Yusuf now looks after our marketing campaigns.")
    r = lib.ask("Who is in marketing")
    assert r["mode"] == "search" and "Abdul shared on" in r["answer"]
    # a private post never shows, not even that it exists
    share(lib, "The Benin warehouse deal is confidential.", visibility="bimad")
    r = lib.ask("Where is the Benin warehouse?")
    assert r["status"] == "no_answer" and r["sources"] == []


def _company(lib: Library) -> None:  # noqa: F811
    """Something private of every kind that Imperium knows."""
    _own(lib, "sales", lib.abdul)
    share(lib, "Three cement buyers asked for us at the fair.")
    share(lib, "SECRET-POST: a buyer pays under the table.", visibility="bimad")
    lib.api.post(
        "/api/v1/hub",
        headers=h(lib.f),
        json={"kind": "strategic_input", "body": "SECRET-INPUT: sell the cement arm"},
    )
    lib.sql(
        """insert into work.daily_logs (user_id, day, did, blocked, need, learned, status,
               submitted_at)
           values ($1::uuid, current_date, 'SECRET-LOG cement',
                   'no', 'no', 'no', 'on_time', now())""",
        lib.abdul,
    )
    lib.sql(
        """insert into work.meetings (title, held_on, kind, summary)
           values ('SECRET-MEETING', current_date, 'internal', 'cement')"""
    )
    lib.sql(
        "update core.employee_profiles set job_description = 'SECRET-JOB' where user_id = $1::uuid",
        lib.abdul,
    )
    lib.api.post(
        "/api/v1/tasks",
        headers=h(lib.f),
        json={"title": "SECRET-TASK cement", "owner_id": lib.abdul},
    )


def test_staff_advice_holds_nothing_private(lib: Library, ai: list[dict[str, Any]]) -> None:  # noqa: F811
    _company(lib)
    r = lib.ask("Should we focus on cement buyers?")
    assert r["advice"] and r["status"] == "pending" and r["draft"] is None
    assert ai[0]["cap"] == "ask.advice" and "Joy, a staff member" in ai[0]["system"]
    assert "Three cement buyers" in ai[0]["text"] and "SECRET" not in ai[0]["text"]
    # but a person's own tasks are there
    lib.ask("What should I focus on this week?", lib.at)
    assert "SECRET-TASK" in ai[1]["text"] and "SECRET-LOG" not in ai[1]["text"]


def test_bimad_gets_advice_from_everything(lib: Library, ai: list[dict[str, Any]]) -> None:  # noqa: F811
    _company(lib)
    # said long ago, still known
    lib.sql(
        """insert into work.daily_logs (user_id, day, did, blocked, need, learned, status,
               submitted_at)
           values ($1::uuid, current_date - 300, 'Lost a cement tender on price',
                   'no', 'no', 'no', 'on_time', now())""",
        lib.abdul,
    )
    lib.sql(
        """insert into knowledge.hub_posts (author_id, title, body, created_at)
           values ($1::uuid, 'Old fair', 'Cement margins were thin', now() - interval '1 year')""",
        lib.abdul,
    )
    r = lib.ask("Should we focus on cement buyers?", lib.f)
    for x in ("POST", "INPUT", "LOG", "MEETING", "JOB", "TASK"):
        assert f"SECRET-{x}" in ai[0]["text"], x
    assert "Cement margins were thin" in ai[0]["text"]
    assert "Lost a cement tender on price" in ai[0]["text"]
    mine = lib.api.get("/api/v1/ask/mine", headers=h(lib.f)).json()[0]
    assert mine["id"] == r["id"] and mine["answer"] is None
    assert mine["draft"].startswith("Start with cement companies.\n\nWhy:\n• Three buyers")
    assert "Risks" not in mine["draft"]
    d = next(
        x for x in lib.api.get("/api/v1/queue", headers=h(lib.f)).json() if x["body"].get("advice")
    )
    assert d["title"] == "Advice on a question"
    assert "Conflicting records: Joy says two buyers, Abdul says three." in d["rationale"]
    lib.api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(lib.f), json={"decision": "approve"})

    # the approved answer stays with Bimad: not found, listed or given again to staff
    url = "/api/v1/knowledge/search?q=focus cement buyers"
    assert "answer" in [x["kind"] for x in lib.api.get(url, headers=h(lib.f)).json()]
    assert "answer" not in [x["kind"] for x in lib.api.get(url, headers=h(lib.jt)).json()]
    lib.ask("Should we focus on cement buyers?")
    assert "SECRET" not in ai[-1]["text"] and "Start with cement" not in ai[-1]["text"]
    # and advice is thought through afresh for Bimad too
    assert not lib.reused("Should we focus on cement buyers?", lib.f)


def test_a_private_answer_is_never_given_to_staff(lib: Library, ai: list[dict[str, Any]]) -> None:  # noqa: F811
    share(lib, "SECRET: Yusuf will run marketing.", visibility="bimad")
    lib.ask("Who is in marketing", lib.f)
    d = lib.api.get("/api/v1/queue", headers=h(lib.f)).json()[0]
    lib.api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(lib.f), json={"decision": "approve"})
    assert lib.reused("Who is in marketing", lib.f)
    r = lib.ask("Who is in marketing")
    assert r["mode"] is None or r["mode"] != "library"
    assert "SECRET" not in ai[-1]["text"] and "Yusuf does" not in ai[-1]["text"]


def test_rejected_advice_is_not_a_gap_for_joy(lib: Library, ai: list[dict[str, Any]]) -> None:  # noqa: F811
    lib.ask("Should we replace our auditor?", lib.f)
    d = lib.api.get("/api/v1/queue", headers=h(lib.f)).json()[0]
    r = lib.api.post(
        f"/api/v1/queue/{d['id']}/decide",
        headers=h(lib.f),
        json={"decision": "reject", "reason": "No", "mistake_type": "not_useful"},
    )
    assert r.status_code == 200, r.text
    assert lib.sql("select count(*) from knowledge.gaps") == 0


def test_the_asker_can_choose_the_mode(lib: Library, ai: list[dict[str, Any]]) -> None:  # noqa: F811
    _company(lib)

    def ask(question: str, mode: str) -> dict[str, Any]:
        r = lib.api.post("/api/v1/ask", headers=h(lib.f), json={"question": question, "mode": mode})
        assert r.status_code == 201, r.text
        return dict(r.json())

    # The wording says advice, Bimad says facts; and the other way round.
    assert ask("Should we focus on cement buyers?", "knowledge")["advice"] is False
    assert ai[-1]["cap"] == "ask.answer"
    assert ask("Who asked for cement at the fair?", "chairman")["advice"] is True
    assert ai[-1]["cap"] == "ask.advice" and "open_hypotheses" in ai[-1]["text"]
    assert ask("Who asked for cement at the fair?", "auto")["advice"] is False
    chairman = next(
        q for q in lib.api.get("/api/v1/ask/mine", headers=h(lib.f)).json() if q["advice"]
    )
    # Other explanations are always part of it, and each source says if it is confirmed.
    assert "What else could explain it:\n• Buyers were only polite" in chairman["draft"]
    assert {s["verified"] for s in chairman["sources"]} == {True, False}
