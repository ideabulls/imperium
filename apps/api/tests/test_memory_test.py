"""Maturity Monitor part 3: the question bank, the search check and the test runs."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.brain.advice import AIAdvice
from app.modules.brain.ask import AIAnswer
from app.modules.learning.memory import has_terms, suggest
from tests.test_answer_library import Library, _own
from tests.test_ask_advice import share
from tests.test_auth_users import h
from tests.test_checkins import at
from tests.test_learning_report import URL as REPORT
from tests.test_learning_report import items, measures

URL = "/api/v1/memory-test"
TICK = {"x-tick-secret": "test-tick-secret"}


@pytest.fixture
def lib(api: TestClient, database: str) -> Library:
    return Library(api, database)


def test_key_terms_and_suggested_marks() -> None:
    assert has_terms("The limit is NGN 50,000 per trip.", ["50000", "ngn"])
    assert not has_terms("The limit is NGN 150,000.", ["50000"])
    assert not has_terms("Anything", [])
    terms = ["Abdul"]
    assert suggest(True, True, "Abdul does.", terms) == "correct"
    assert suggest(True, True, "Joy does.", terms) == "incorrect"
    assert suggest(True, False, "", terms) == "incorrect"
    assert suggest(False, False, "", terms) == "coverage_gap"
    assert suggest(False, True, "Probably Joy.", terms) == "unsupported"


def _add(lib: Library, token: str, **body: Any) -> Any:
    return lib.api.post(f"{URL}/questions", headers=h(token), json={"topic": "operations", **body})


def _approve(lib: Library, qid: str) -> Any:
    return lib.api.post(
        f"{URL}/questions/{qid}/actions", headers=h(lib.f), json={"action": "approve"}
    )


def test_joy_drafts_and_only_bimad_approves(lib: Library) -> None:
    good = {
        "question": "Where does Afroshine work from?",
        "expected_answer": "The Lagos office",
        "key_terms": ["Lagos"],
    }
    assert _add(lib, lib.at, **good).status_code == 403
    assert _add(lib, lib.jt, **(good | {"key_terms": ["Abuja"]})).status_code == 422
    q = _add(lib, lib.jt, **good).json()
    assert q["status"] == "draft" and q["known_from"] == "Office handbook"
    path = f"{URL}/questions/{q['id']}"
    r = lib.api.post(f"{path}/actions", headers=h(lib.jt), json={"action": "approve"})
    assert r.status_code == 403
    assert lib.api.get(f"{URL}/runs", headers=h(lib.jt)).status_code == 403
    assert _approve(lib, q["id"]).json()["status"] == "approved"
    body = {"topic": "operations", **good}
    assert lib.api.put(path, headers=h(lib.jt), json=body).status_code == 409
    # an edit by Bimad goes back to draft until it is approved again
    assert lib.api.put(path, headers=h(lib.f), json=body).json()["status"] == "draft"
    # a fact needs its right answer; a problem does not
    e = _add(lib, lib.jt, question="Who prints our brochures?").json()
    assert _approve(lib, e["id"]).status_code == 422
    e = _add(lib, lib.jt, kind="problem", question="A client always pays late. What now?").json()
    assert e["known_from"] is None and _approve(lib, e["id"]).json()["status"] == "approved"


def test_whatever_was_shared_counts_at_once(lib: Library) -> None:
    """Reported 2026-12-22: "Who is in marketing" stayed a gap after it was shared."""
    _own(lib, "sales", lib.abdul)
    fact = {"expected_answer": "Yusuf", "key_terms": ["Yusuf"]}
    _add(lib, lib.jt, question="Who is in marketing", **fact)
    _add(lib, lib.jt, question="Who handles sales?", expected_answer="Abdul", key_terms=["Abdul"])

    def known(token: str) -> list[str | None]:
        qs = lib.api.get(f"{URL}/questions", headers=h(token)).json()["questions"]
        return [q["known_from"] for q in qs]

    area = "Business development and sales (Areas)"
    assert known(lib.f) == [None, area]
    # a private post counts for Bimad, and Joy is not told about it
    share(lib, "Yusuf will run marketing.", visibility="bimad")
    assert known(lib.f) == ["Yusuf will run marketing., shared by Abdul", area]
    assert known(lib.jt) == [None, area]
    share(lib, "Yusuf now runs our marketing.")
    assert known(lib.jt) == ["Yusuf now runs our marketing., shared by Abdul", area]


def _fill(lib: Library, facts: int = 20, problems: int = 10) -> None:
    """One fact that Imperium knows, others nobody shared, and real problems."""
    rows: list[dict[str, Any]] = [
        {
            "question": "Where does Afroshine work from?",
            "expected_answer": "Lagos",
            "key_terms": ["Lagos"],
        }
    ]
    rows += [
        {"question": f"Xylophone number {i}?", "expected_answer": "Blue", "key_terms": ["Blue"]}
        for i in range(facts - 1)
    ]
    rows += [{"kind": "problem", "question": f"Problem {i}: what now?"} for i in range(problems)]
    for row in rows:
        r = _add(lib, lib.jt, **row)
        assert _approve(lib, r.json()["id"]).status_code == 200


def _ai(monkeypatch: pytest.MonkeyPatch, fail: list[bool]) -> list[str]:
    calls: list[str] = []

    async def fake(capability: str, system: str, prompt: str, schema: Any, **k: Any) -> Any:
        calls.append(capability)
        if fail and fail.pop():
            raise gateway.AIRefused("failure", "Claude call failed")
        out: Any = AIAnswer(answered=True, answer="We work from Lagos.", used_ids=[])
        if schema is AIAdvice:
            lists = dict.fromkeys(
                ("reasons", "alternatives", "risks", "next_steps", "unknown", "conflicts", "used"),
                [],
            )
            out = AIAdvice(recommendation="Ask for a deposit.", **lists)
        return gateway.AIResult(out, "m", 20_000, None)

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway, "run", fake)
    return calls


SIDE_EFFECTS = """select jsonb_build_array(
    (select count(*) from knowledge.questions), (select count(*) from knowledge.gaps),
    (select count(*) from ai.drafts), (select count(*) from ai.approved_answers))::text"""


def test_day_one_run_marks_and_measures(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _ai(monkeypatch, [])
    _fill(lib)
    extra = _add(lib, lib.jt, kind="problem", question="One too many?").json()
    assert _approve(lib, extra["id"]).status_code == 409
    before = lib.sql(SIDE_EFFECTS)

    at(monkeypatch, "2027-01-17T06:01:00")
    lib.api.post("/internal/tick", headers=TICK)
    assert lib.api.get(f"{URL}/runs", headers=h(lib.f)).json()["runs"] == []
    at(monkeypatch, "2027-01-18T06:01:00")
    for _ in range(2):  # a second tick changes nothing
        lib.api.post("/internal/tick", headers=TICK)
    got = lib.api.get(f"{URL}/runs", headers=h(lib.f)).json()
    assert [p["day"] for p in got["planned"]] == [
        "2027-01-18",
        "2027-02-16",
        "2027-03-18",
        "2027-04-17",
    ]
    assert len(got["runs"]) == 1
    s = got["runs"][0]
    assert s["label"] == "Day 1" and s["asked"] == s["answered"] == 30 and s["full"]
    # a fact that nobody shared costs no call
    assert calls == ["memory.test"] * 11 and s["cost_usd"] == 0.22
    assert lib.sql(SIDE_EFFECTS) == before
    notes = lib.api.get("/api/v1/notifications", headers=h(lib.f)).json()["items"]
    assert sum(n["kind"] == "memory.test" for n in notes) == 1
    assert not any(
        n["kind"] in ("memory.test", "knowledge.gap")
        for n in lib.api.get("/api/v1/notifications", headers=h(lib.jt)).json()["items"]
    )

    run = lib.api.get(f"{URL}/runs/{s['run_id']}", headers=h(lib.f)).json()
    by_q = {r["question"]: r for r in run["results"]}
    assert by_q["Where does Afroshine work from?"]["suggested"] == "correct"
    assert by_q["Where does Afroshine work from?"]["rank"] == 1
    assert by_q["Xylophone number 3?"]["suggested"] == "coverage_gap"
    advice = by_q["Problem 0: what now?"]
    assert advice["answer"] == "Ask for a deposit." and advice["suggested"] is None
    bad = lib.api.put(f"{URL}/results/{advice['id']}", headers=h(lib.f), json={"mark": "correct"})
    assert bad.status_code == 422

    # The run started now by the database clock, so look at the running week.
    lib.sql("update knowledge.test_results set run_started_at = '2027-01-18T06:01:00+01:00'")
    at(monkeypatch, "2027-01-23T07:30:00")
    page = lib.api.post(f"{REPORT}/run", headers=h(lib.f)).json()
    m = measures(page)
    assert m["coverage"]["value"] == "1 of 20" and m["coverage"]["status"] == "ok"
    assert m["accuracy"]["need"] == "0 of 20 answers marked so far"
    assert m["advice"]["need"] == "0 of 10 answers marked so far"
    states = {i["text"]: i["detail"] for i in items(page, "gaps_open")}
    assert states["Test fact: Xylophone number 3?"] == "Nobody has shared this yet"
    assert items(page, "ask")[0]["text"] == "Xylophone number 0?"

    lib.api.post(f"{URL}/runs/{s['run_id']}/confirm-correct", headers=h(lib.f))
    for r in run["results"]:
        if r["suggested"] != "correct":
            mark = r["suggested"] or ("useful" if r["question"] < "Problem 7" else "not_useful")
            res = lib.api.put(f"{URL}/results/{r['id']}", headers=h(lib.f), json={"mark": mark})
            assert res.status_code == 200
    page = measures(lib.api.post(f"{REPORT}/run", headers=h(lib.f)).json())
    assert page["advice"]["value"] == "7 of 10 useful"
    assert page["advice"]["detail"].endswith("7 useful, 3 not useful. Marked by Bimad")
    m = page["accuracy"]
    assert m["value"] == "1 of 20" and m["trend"][-1]["number"] == 5.0
    assert m["detail"].startswith("Day 1 test, 18 Jan 2027: ")
    assert "19 nobody shared it" in m["detail"]

    # Knowledge added later never rewrites the search check of an older week.
    lib.knowledge("Xylophone", "Blue.")
    at(monkeypatch, "2027-02-06T07:30:00")
    old = measures(lib.api.post(f"{REPORT}/run?week=2027-01-16", headers=h(lib.f)).json())
    assert old["coverage"]["value"] == "1 of 20"
    never = measures(lib.api.post(f"{REPORT}/run?week=2027-01-09", headers=h(lib.f)).json())
    assert never["coverage"]["need"] == "The search check did not run for this week"


def test_trial_run_and_retry(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _ai(monkeypatch, [True])
    assert lib.api.post(f"{URL}/runs", headers=h(lib.f)).status_code == 409
    _fill(lib, 2, 1)
    assert lib.api.post(f"{URL}/runs", headers=h(lib.jt)).status_code == 403
    rid = lib.api.post(f"{URL}/runs", headers=h(lib.f)).json()["run_id"]
    run = lib.api.get(f"{URL}/runs/{rid}", headers=h(lib.f)).json()
    assert run["label"] == "Trial" and not run["full"] and not run["running"]
    assert (run["answered"], run["failed"]) == (2, 1)
    bad = next(r for r in run["results"] if r["status"] == "failed")
    mark = "correct" if bad["kind"] == "fact" else "useful"
    r = lib.api.put(f"{URL}/results/{bad['id']}", headers=h(lib.f), json={"mark": mark})
    assert r.status_code == 404
    lib.api.post(f"{URL}/runs/{rid}/continue", headers=h(lib.f))
    run = lib.api.get(f"{URL}/runs/{rid}", headers=h(lib.f)).json()
    assert run["answered"] == 3 and len(calls) == 3  # two calls, one of them again
    # a trial never becomes the accuracy figure
    at(monkeypatch, "2027-01-23T07:30:00")
    m = measures(lib.api.post(f"{REPORT}/run", headers=h(lib.f)).json())
    assert m["accuracy"]["need"] == "No full memory test yet"
    assert m["coverage"]["need"] == "2 of 20 test facts approved so far"


def test_day_one_without_enough_questions(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _ai(monkeypatch, [])
    _fill(lib, 1, 1)
    at(monkeypatch, "2027-01-18T06:01:00")
    lib.api.post("/internal/tick", headers=TICK)
    assert calls == []
    notes = lib.api.get("/api/v1/notifications", headers=h(lib.f)).json()["items"]
    assert "Day 1 memory test did not run: 2 of 30 questions approved" in json.dumps(notes)
