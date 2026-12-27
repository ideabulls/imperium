"""Founder records: seven sections, access given by Bimad, JSON upload, and what
Imperium does with them (Bimad 2026-12-27)."""

import json
from typing import Any

import pytest

from app.ai import gateway
from app.modules.learning import recall
from tests.test_answer_library import Library, lib  # noqa: F401
from tests.test_ask_advice import ai  # noqa: F401
from tests.test_auth_users import h

R = "/api/v1/records"


def add(lib: Library, section: str, title: str, token: str | None = None, **more: Any) -> Any:  # noqa: F811
    return lib.api.post(
        R, headers=h(token or lib.f), json={"section": section, "title": title} | more
    )


def grant(lib: Library, who: str, sensitive: bool = False, can_add: bool = True) -> Any:  # noqa: F811
    return lib.api.put(
        f"{R}/access/{who}", headers=h(lib.f), json={"can_add": can_add, "sensitive": sensitive}
    )


def upload(lib: Library, data: Any, commit: bool = True, token: str | None = None) -> Any:  # noqa: F811
    text = data if isinstance(data, str) else json.dumps(data)
    r = lib.api.post(
        f"{R}/import", headers=h(token or lib.f), json={"text": text, "commit": commit}
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_only_bimad_until_access_is_given(lib: Library) -> None:  # noqa: F811
    fact = add(lib, "confirmed_facts", "We have 6 staff").json()
    secret = add(lib, "sensitive_information", "Bank PIN is with Bimad").json()
    get = lambda t, p="": lib.api.get(R + p, headers=h(t))  # noqa: E731

    # Joy is the knowledge curator, and still has no access.
    assert get(lib.jt, "/access/me").json() == {"can_add": False, "sensitive": False}
    assert get(lib.jt).status_code == 403
    assert add(lib, "confirmed_facts", "x", lib.jt).status_code == 403
    assert lib.api.post(f"{R}/import", headers=h(lib.jt), json={"text": "{}"}).status_code == 403
    assert get(lib.jt, "/access").status_code == 403
    assert (
        lib.api.put(
            f"{R}/access/{lib.abdul}", headers=h(lib.at), json={"can_add": True, "sensitive": True}
        ).status_code
        == 403
    )
    assert grant(lib, lib.abdul, sensitive=True, can_add=False).status_code == 422

    people = grant(lib, lib.abdul).json()
    assert [p["full_name"] for p in people if p["can_add"]] == ["Abdul"]
    assert [r["title"] for r in get(lib.at).json()] == ["We have 6 staff"]
    assert get(lib.at, "?section=sensitive_information").status_code == 403
    assert add(lib, "sensitive_information", "x", lib.at).status_code == 403

    # Abdul changes only his own records, and cannot tell that a sensitive one exists.
    url = f"{R}/{fact['id']}"
    assert lib.api.put(url, headers=h(lib.at), json={"title": "y"}).status_code == 403
    assert lib.api.delete(url, headers=h(lib.at)).status_code == 403
    assert lib.api.delete(f"{R}/{secret['id']}", headers=h(lib.at)).status_code == 404
    own = add(lib, "confirmed_facts", "Client X pays late", lib.at).json()
    assert own["can_edit"] and own["created_by_name"] == "Abdul"
    r = lib.api.put(f"{R}/{own['id']}", headers=h(lib.at), json={"title": "Client X pays"})
    assert r.json()["title"] == "Client X pays"

    grant(lib, lib.abdul, sensitive=True)
    assert len(get(lib.at).json()) == 3
    grant(lib, lib.abdul, can_add=False)
    assert get(lib.at).status_code == 403
    assert lib.api.delete(f"{R}/{own['id']}", headers=h(lib.f)).status_code == 204
    assert {r["title"] for r in get(lib.f).json()} == {"We have 6 staff", "Bank PIN is with Bimad"}
    # the audit log does not repeat a sensitive record
    assert lib.sql("select count(*) from audit.events where after::text like '%Bank PIN%'") == 0


def test_fields_of_each_section(lib: Library) -> None:  # noqa: F811
    r = add(
        lib,
        "business_opportunities",
        "Solar for a hotel",
        details={"amount": "4,500,000", "currency": "ngn", "deal_status": "proposal"},
    )
    assert r.json()["details"] == {"amount": 4500000, "currency": "NGN", "deal_status": "proposal"}
    for section, details in (
        ("business_opportunities", {"amount": 5}),
        ("business_opportunities", {"amount": "about 5m", "currency": "NGN"}),
        ("business_opportunities", {"amount": "9" * 400, "currency": "NGN"}),
        ("employee_responsibilities", {}),
        ("confirmed_facts", {"target": "x"}),
    ):
        assert add(lib, section, "x", details=details).status_code == 422, details


def test_open_question_goes_to_bimad(lib: Library) -> None:  # noqa: F811
    grant(lib, lib.abdul)
    q = add(lib, "open_questions", "Do we still sell cement?", lib.at).json()
    bell = lambda t: [  # noqa: E731
        n["title"] for n in lib.api.get("/api/v1/notifications", headers=h(t)).json()["items"]
    ]
    assert any("needs your clarification: Do we still sell" in t for t in bell(lib.f))
    url = f"{R}/{q['id']}/answer"
    assert lib.api.put(url, headers=h(lib.at), json={"answer": "Yes"}).status_code == 403
    r = lib.api.put(url, headers=h(lib.f), json={"answer": "No, since 2025"}).json()
    assert r["answer"] == "No, since 2025" and r["answered_at"]
    assert any("Bimad answered: Do we still" in t for t in bell(lib.at))
    assert lib.api.put(url, headers=h(lib.f), json={"answer": " "}).json()["answer"] is None


FILE = {
    "Confirmed facts": ["We have 6 staff", {"title": "VAT", "text": "Registered", "Since": 2021}],
    "business_objectives": [{"objective": "Double revenue", "target": "NGN 200m", "due": "2027"}],
    "employee_responsibilities": [
        {"employee": "Queen", "role": "Coordinator", "authority": "Up to NGN 50,000"}
    ],
    "business_opportunities": [
        {"client": "Eko Hotel", "estimated_value": 4500000, "currency": "NGN", "status": "Talks"}
    ],
    "strategic_recommendations": ["Hire a second sales person"],
    "open_questions": ["Who signs contracts?"],
    "sensitive_information": [{"title": "Loan", "text": "Balance is private"}],
}


def test_json_upload(lib: Library) -> None:  # noqa: F811
    checked = upload(lib, FILE, commit=False)
    assert checked["errors"] == [] and checked["loaded"] == 0
    assert sum(checked["counts"].values()) == 8
    assert lib.sql("select count(*) from knowledge.records") == 0
    assert upload(lib, FILE)["loaded"] == 8
    again = upload(lib, FILE)
    assert again["loaded"] == 0 and again["duplicates"] == 8

    rows = {r["title"]: r for r in lib.api.get(R, headers=h(lib.f)).json()}
    assert rows["VAT"]["body"] == "Registered\nSince: 2021"  # an unknown field is kept
    assert rows["Queen"]["details"]["authority"] == "Up to NGN 50,000"
    assert rows["Eko Hotel"]["details"] == {
        "prospect": "Eko Hotel",
        "amount": 4500000,
        "currency": "NGN",
        "deal_status": "Talks",
    }
    flat = [{"section": "Open questions", "question": "Do we lease the van?"}]
    assert upload(lib, flat)["loaded"] == 1


def test_json_upload_is_all_or_nothing(lib: Library) -> None:  # noqa: F811
    bad = upload(lib, {"confirmed_facts": ["Fine", {}, 7], "rumours": ["x"]})
    assert bad["loaded"] == 0 and lib.sql("select count(*) from knowledge.records") == 0
    assert [e["where"] for e in bad["errors"]] == [
        "confirmed_facts, record 2",
        "confirmed_facts, record 3",
        "rumours, record 1",
    ]
    assert "Line 1" in upload(lib, "{oops")["errors"][0]["where"]
    for text in ("3", "{}", "[]", '{"confirmed_facts": ["\\ud800"]}', "[" * 100_000):
        assert upload(lib, text)["errors"], text[:40]
    assert upload(lib, {"confirmed_facts": [f"Fact {n}" for n in range(501)]})["errors"]

    grant(lib, lib.abdul)
    r = upload(lib, FILE, token=lib.at)
    assert r["loaded"] == 0 and r["errors"][0]["where"] == "sensitive_information"
    assert "Loan" not in json.dumps(r["records"])


def test_bimads_question_uses_records(
    lib: Library,  # noqa: F811
    ai: list[dict[str, Any]],  # noqa: F811
) -> None:
    upload(lib, FILE)
    add(lib, "sensitive_information", "Loan balance at Zenith is NGN 9m")
    lib.ask("What is the loan balance?", lib.f)
    given = ai[-1]["facts"]["founder_records"]
    assert {x["title"] for x in given} == {"Loan", "Loan balance at Zenith is NGN 9m"}
    src = lib.api.get("/api/v1/ask/mine", headers=h(lib.f)).json()[0]["sources"]
    assert src and all(s["kind"] == "record" and s["verified"] for s in src)

    # Staff ask the same: nothing from the records, not even that there is one.
    n = len(ai)
    assert lib.ask("What is the loan balance?", lib.at)["status"] == "no_answer"
    lib.ask("Should we repay the loan balance?", lib.at)
    assert len(ai) == n + 1
    assert "Zenith" not in ai[-1]["text"] and "founder_records" not in ai[-1]["text"]


def test_advice_separates_records_by_section(
    lib: Library,  # noqa: F811
    ai: list[dict[str, Any]],  # noqa: F811
) -> None:
    upload(lib, FILE)
    lib.ask("Should we grow the hotel business?", lib.f)
    seen = {x["section"]: x for x in ai[-1]["facts"]["founder_records"]}
    assert "sensitive_information" not in seen and len(seen) == 6
    assert "Balance is private" not in ai[-1]["text"]
    assert seen["employee_responsibilities"]["employee"] == "Queen"
    assert seen["open_questions"]["bimads_answer"] == "not answered yet"
    assert "suggestions that nobody has approved" in ai[-1]["system"]
    src = lib.api.get("/api/v1/ask/mine", headers=h(lib.f)).json()[0]["sources"]
    sure = {s["title"]: s["verified"] for s in src if s["kind"] == "record"}
    assert sure["VAT"] and not sure["Hire a second sales person"] and not sure["Eko Hotel"]


def test_a_changed_record_stops_reuse(
    lib: Library,  # noqa: F811
    ai: list[dict[str, Any]],  # noqa: F811
) -> None:
    rec = add(lib, "confirmed_facts", "The warehouse rent is NGN 2m").json()
    q = "What is the warehouse rent?"
    lib.ask(q, lib.f)
    d = lib.api.get("/api/v1/queue", headers=h(lib.f)).json()[0]
    lib.api.post(f"/api/v1/queue/{d['id']}/decide", headers=h(lib.f), json={"decision": "approve"})
    assert lib.ask(q, lib.f)["mode"] == "library"
    lib.api.put(
        f"{R}/{rec['id']}", headers=h(lib.f), json={"title": "The warehouse rent is NGN 3m"}
    )
    assert lib.ask(q, lib.f)["mode"] != "library"


def test_records_with_ai_off(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(gateway, "live", lambda: False)
    add(lib, "confirmed_facts", "The warehouse rent is NGN 2m")
    r = lib.ask("What is the warehouse rent?", lib.f)
    assert r["mode"] == "search" and "Your record: The warehouse rent" in r["answer"]


def test_a_corrected_sensitive_answer_stays_out_of_other_prompts(
    lib: Library,  # noqa: F811
    ai: list[dict[str, Any]],  # noqa: F811
) -> None:
    add(lib, "sensitive_information", "Loan balance at Zenith is NGN 9m")
    add(lib, "confirmed_facts", "The warehouse rent is NGN 2m")
    for q in ("What is the loan balance?", "What is the warehouse rent?"):
        lib.ask(q, lib.f)
    lib.sql(
        """update ai.drafts set status = 'rejected', mistake_type = 'wrong_fact',
                  reject_reason = 'Wrong', decided_at = now() where capability_key = 'ask.answer'"""
    )
    rows = lib.run(lambda c: recall._corrections(c, ["ask.answer"]))
    assert [r["body"]["question"] for r in rows] == ["What is the warehouse rent?"]
