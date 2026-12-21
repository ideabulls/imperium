"""Ask Imperium may reuse an approved answer only for the same question.
A wrong reuse is worse than a missed one: when in doubt, ask afresh."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.core import db
from tests.test_auth_users import founder_session, h
from tests.test_hats_availability import staff

ACCOUNT_Q = "Who handles sales follow-up for the Dangote Cement account?"
ACCOUNT_A = "Abdul handles the Dangote Cement account."


class Library:
    """A company with one approved knowledge item and helpers around Ask Imperium."""

    def __init__(self, api: TestClient, database: str) -> None:
        self.api, self.database = api, database
        self.f = founder_session(api)["access_token"]
        self.joy, self.jt = staff(api, self.f, "Joy", is_knowledge_curator=True)
        self.abdul, self.at = staff(api, self.f, "Abdul")
        self.unit = self.knowledge("Office handbook", "Afroshine works from the Lagos office.")

    def run(self, work: Callable[[asyncpg.Connection], Awaitable[Any]]) -> Any:
        async def go() -> Any:
            conn = await asyncpg.connect(self.database)
            await db._init_conn(conn)
            try:
                return await work(conn)
            finally:
                await conn.close()

        return asyncio.run(go())

    def sql(self, query: str, *args: Any) -> Any:
        return self.run(lambda c: c.fetchval(query, *args))

    def knowledge(self, title: str, body: str) -> str:
        r = self.api.post(
            "/api/v1/knowledge", headers=h(self.f), json={"title": title, "body": body}
        )
        uid = str(r.json()["id"])
        self.act(uid, "approve")
        return uid

    def act(self, unit: str, action: str) -> None:
        r = self.api.post(
            f"/api/v1/knowledge/{unit}/actions", headers=h(self.f), json={"action": action}
        )
        assert r.status_code == 200, r.text

    def ask(self, question: str, token: str | None = None) -> dict[str, Any]:
        r = self.api.post("/api/v1/ask", headers=h(token or self.jt), json={"question": question})
        assert r.status_code == 201, r.text
        out: dict[str, Any] = r.json()
        return out

    def approve(self, question: str, answer: str, used: list[str] | None = None) -> None:
        """Abdul asks, Imperium drafts, Bimad approves through the real queue."""
        qid = self.ask(question, self.at)["id"]
        draft = self.sql(
            """insert into ai.drafts (capability_key, subject_user_id, record_type, record_id,
                   title, body)
               values ('ask.answer', $1::uuid, 'question', $2::uuid, 'Answer', $3) returning id""",
            self.abdul,
            qid,
            {
                "question_id": qid,
                "question": question,
                "answer": answer,
                "used_ids": [self.unit] if used is None else used,
            },
        )
        r = self.api.post(
            f"/api/v1/queue/{draft}/decide", headers=h(self.f), json={"decision": "approve"}
        )
        assert r.status_code == 200, r.text

    def reused(self, question: str, token: str | None = None) -> bool:
        return self.ask(question, token)["mode"] == "library"


@pytest.fixture
def lib(api: TestClient, database: str) -> Library:
    return Library(api, database)


def test_general_question_never_gets_a_customer_specific_answer(lib: Library) -> None:
    """The reported failure."""
    lib.approve(ACCOUNT_Q, ACCOUNT_A)
    for q in ("Who handles sales?", "Who handles the account?", "Who handles Dangote?"):
        r = lib.ask(q)
        assert r["mode"] != "library", q
        assert ACCOUNT_A not in (r["answer"] or ""), q


def test_customer_question_never_gets_the_general_answer(lib: Library) -> None:
    lib.approve("Who handles sales?", "Abdul handles sales in general.")
    assert lib.reused("Who handles sales?")
    assert not lib.reused("Who handles sales for Dangote Cement?")


def test_exact_question_and_punctuation(lib: Library) -> None:
    lib.approve(ACCOUNT_Q, ACCOUNT_A)
    for q in (
        ACCOUNT_Q,
        "who handles sales follow-up for the dangote cement account",
        "  Who handles   sales follow up for the Dangote Cement account ?! ",
        "Who handles sales follow-up for the “Dangote Cement” account?",
    ):
        r = lib.ask(q)
        assert r["mode"] == "library" and r["answer"] == ACCOUNT_A, q


def test_equivalent_wording(lib: Library) -> None:
    lib.approve("Who is responsible for sales?", "Abdul.")
    for q in (
        "Who handles sales?",
        "Who's in charge of sales?",
        "Who takes care of sales?",
        "Please, who looks after sales?",
        "Can you please tell me who handles sales?",
    ):
        assert lib.reused(q), q


def test_employee_responsibility_questions(lib: Library) -> None:
    lib.approve("What is Abdul responsible for?", "Sales and client visits.")
    assert lib.reused("What is Abdul responsible for?")
    for q in (
        "What is Joy responsible for?",
        "What is Abdul's phone number?",
        "Who is responsible for Abdul?",
        "Is Abdul responsible for sales?",
    ):
        assert not lib.reused(q), q


def test_word_order_matters(lib: Library) -> None:
    lib.approve("Does Abdul report to Joy?", "No.")
    assert not lib.reused("Does Joy report to Abdul?")


def test_similar_customer_names(lib: Library) -> None:
    lib.approve("Who handles the Dangote Cement account?", ACCOUNT_A)
    for name in ("Dangote Sugar", "Dangote", "Dangotte Cement", "Dangote Cement Ghana"):
        assert not lib.reused(f"Who handles the {name} account?"), name


def test_names_that_differ_only_in_symbols_or_numbers(lib: Library) -> None:
    lib.approve("What is the discount limit for Plan 1.5?", "10%.")
    assert not lib.reused("What is the discount limit for Plan 15?")
    lib.approve("Who handles A&B Foods?", "Abdul.")
    assert not lib.reused("Who handles AB Foods?")
    lib.approve("Who handles IT?", "Hussain.")
    assert lib.reused("Who handles IT?")
    assert not lib.reused("Who handles it?")


def test_different_questions_sharing_keywords(lib: Library) -> None:
    lib.approve("When do we send invoices to clients?", "On Fridays.")
    for q in (
        "How do we send invoices to clients?",
        "When do we not send invoices to clients?",
        "When do clients send invoices to us?",
        "Do we send invoices to clients?",
        "When do we send invoices?",
    ):
        assert not lib.reused(q), q


def test_questions_that_depend_on_who_asks_or_when(lib: Library) -> None:
    lib.approve("Who is my backup?", "Joy is your backup.")
    assert lib.reused("Who is my backup?", lib.at)  # Abdul asked it first
    assert not lib.reused("Who is my backup?", lib.jt)
    lib.approve("Who is away today?", "Queen.")
    assert not lib.reused("Who is away today?", lib.at)


def test_retired_answer(lib: Library) -> None:
    lib.approve(ACCOUNT_Q, "An older answer.")
    lib.approve(ACCOUNT_Q, ACCOUNT_A)
    assert lib.ask(ACCOUNT_Q)["answer"] == ACCOUNT_A  # the newest approval wins
    lib.sql("update ai.approved_answers set status = 'retired' where answer = $1", ACCOUNT_A)
    assert not lib.reused(ACCOUNT_Q)  # and the older one does not come back


def test_outdated_answer(lib: Library) -> None:
    edited = lib.knowledge("Discount rule", "Discounts stop at 10 percent.")
    retired = lib.knowledge("Holiday rule", "The office closes on 24 December.")
    lib.approve("What is the discount limit?", "10 percent.", [edited])
    lib.approve("When does the office close?", "24 December.", [retired])
    assert lib.reused("What is the discount limit?")
    assert lib.reused("When does the office close?")
    lib.api.patch(
        f"/api/v1/knowledge/{edited}", headers=h(lib.f), json={"body": "Discounts stop at 5."}
    )
    lib.act(retired, "retire")
    assert not lib.reused("What is the discount limit?")
    assert not lib.reused("When does the office close?")


def test_newer_knowledge_or_new_owner_asks_again(lib: Library) -> None:
    lib.approve("Who handles sales?", "Abdul.")
    lib.approve("Who handles events?", "Joy.")
    lib.knowledge("Sales lead", "Queen now leads sales.")
    assert not lib.reused("Who handles sales?")
    assert lib.reused("Who handles events?")
    hat = lib.sql("select id::text from core.hats where key = 'events'")
    for owner in (lib.joy, lib.abdul):  # the second change edits the same day's row
        lib.approve("Who handles events?", "Whoever holds the area.")
        assert lib.reused("Who handles events?")
        r = lib.api.put(
            f"/api/v1/hats/{hat}/assignment", headers=h(lib.f), json={"owner_id": owner}
        )
        assert r.status_code == 200, r.text
        assert not lib.reused("Who handles events?")


def test_reversed_decision_and_unknown_source(lib: Library) -> None:
    d = lib.api.post(
        "/api/v1/decisions", headers=h(lib.f), json={"title": "No pilots", "decision": "None free"}
    ).json()["id"]
    lib.approve("Do we give free pilots?", "No.", [d])
    assert lib.reused("Do we give free pilots?")
    lib.api.post(
        f"/api/v1/decisions/{d}/reverse", headers=h(lib.f), json={"reason": "Changed our mind"}
    )
    assert not lib.reused("Do we give free pilots?")
    # sources that cannot be checked: ask again rather than guess
    lib.approve("Where is the archive?", "Upstairs.", ["K4"])
    assert not lib.reused("Where is the archive?")


def test_answer_built_on_an_earlier_answer(lib: Library) -> None:
    lib.approve("Where is the office?", "Lagos.")
    first = lib.sql("select id::text from ai.approved_answers")
    lib.approve("Which city do we work from?", "Lagos.", [first])
    assert lib.reused("Which city do we work from?")
    lib.sql("update ai.approved_answers set status = 'retired' where id = $1::uuid", first)
    assert not lib.reused("Which city do we work from?")


def test_search_list_leaves_out_other_answers(lib: Library) -> None:
    """With AI off or its budget used up, staff see a list nobody has checked."""
    lib.approve(ACCOUNT_Q, ACCOUNT_A)
    r = lib.ask("Who handles sales?")
    assert r["status"] == "no_answer" and r["answer"] is None
    assert lib.sql("select count(*) from knowledge.gaps where question = 'Who handles sales?'") == 1
    lib.knowledge("Sales process", "Sales start with a site visit.")
    r = lib.ask("Who handles sales?")
    assert r["mode"] == "search" and "site visit" in r["answer"]
    assert ACCOUNT_A not in r["answer"]


def test_missed_reuse_goes_to_bimad(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    """The original failure, with AI on: a fresh draft waits in the queue, and the
    same question afterwards is answered without calling Claude again."""
    from app.modules.brain.ask import AIAnswer

    lib.approve(ACCOUNT_Q, ACCOUNT_A)
    before = lib.sql("select count(*) from ai.approved_answers")
    calls: list[str] = []

    async def fake(capability: str, *a: Any, **k: Any) -> gateway.AIResult:
        calls.append(capability)
        return gateway.AIResult(
            AIAnswer(answered=True, answer="Abdul leads sales.", used_ids=[lib.unit]), "m", 0, None
        )

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway, "run", fake)
    r = lib.ask("Who handles sales?")
    assert r["status"] == "pending" and r["answer"] is None
    q = lib.api.get("/api/v1/queue", headers=h(lib.f)).json()
    assert [d["body"]["question"] for d in q] == ["Who handles sales?"]
    lib.api.post(
        f"/api/v1/queue/{q[0]['id']}/decide", headers=h(lib.f), json={"decision": "approve"}
    )
    assert lib.ask("Who handles sales?")["answer"] == "Abdul leads sales."
    assert lib.ask(ACCOUNT_Q)["answer"] == ACCOUNT_A
    assert calls == ["ask.answer"]
    assert lib.sql("select count(*) from ai.approved_answers") == before + 1


def _own(lib: Library, key: str, owner: str) -> str:
    hat = str(lib.sql("select id::text from core.hats where key = $1", key))
    r = lib.api.put(f"/api/v1/hats/{hat}/assignment", headers=h(lib.f), json={"owner_id": owner})
    assert r.status_code == 200, r.text
    return hat


def test_who_does_what_reads_the_areas(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reported 2026-12-21: "Who is handling sales" and "Who handles marketing" became
    knowledge gaps although the Areas screen says who holds sales."""
    from app.modules.brain.ask import AIAnswer

    sales = _own(lib, "sales", lib.abdul)
    prompts: list[str] = []

    async def fake(capability: str, system: str, prompt: str, *a: Any, **k: Any) -> Any:
        prompts.append(prompt)
        return gateway.AIResult(
            AIAnswer(answered=True, answer="Abdul handles sales.", used_ids=[sales]), "m", 0, None
        )

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway, "run", fake)
    for q in ("Who is handling sales", "Who handles marketing"):
        assert lib.ask(q)["status"] == "pending"
        assert '"name": "Business development and sales"' in prompts[-1]
        assert '"owner": "Abdul"' in prompts[-1]
    assert lib.sql("select count(*) from knowledge.gaps") == 0
    d = lib.api.get("/api/v1/queue", headers=h(lib.f)).json()
    d = next(x for x in d if x["body"]["question"] == "Who is handling sales")
    assert d["rationale"] == "Based on: Business development and sales (Areas)"
    lib.api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(lib.f), json={"decision": "approve"})
    mine = lib.api.get("/api/v1/ask/mine", headers=h(lib.jt)).json()
    src = next(x for x in mine if x["question"] == "Who is handling sales")["sources"]
    assert ["area", "Owner: Abdul"] in [[s["kind"], s["snippet"]] for s in src]
    # asked again: the approved answer, no new AI call, until the area changes hands
    assert lib.reused("Who is handling sales?")
    _own(lib, "sales", lib.joy)
    assert not lib.reused("Who is handling sales?")


def test_an_answer_from_an_area_ends_when_its_owner_leaves(lib: Library) -> None:
    hat = _own(lib, "events", lib.abdul)
    lib.approve("When is the area for events reviewed?", "Abdul reviews it monthly.", [hat])
    assert lib.reused("When is the area for events reviewed?")
    lib.sql("update core.users set status = 'deactivated' where id = $1::uuid", lib.abdul)
    assert not lib.reused("When is the area for events reviewed?")


def test_areas_with_ai_off(lib: Library) -> None:
    _own(lib, "sales", lib.abdul)
    r = lib.ask("Who handles sales?")
    assert r["mode"] == "search" and "Owner: Abdul" in r["answer"]
    assert "Finance" not in r["answer"]
    assert lib.ask("Who handles marketing?")["status"] == "no_answer"
    assert lib.ask("What are our payment terms?")["status"] == "no_answer"
