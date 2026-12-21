"""Maturity Monitor part 3: the question bank, the search check and the test runs."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.brain.ask import AIAnswer
from app.modules.learning.memory import has_terms, suggest
from tests.test_answer_library import Library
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
    assert suggest(True, True, True, "Abdul does.", terms) == "correct"
    assert suggest(True, True, True, "Joy does.", terms) == "incorrect"
    assert suggest(True, True, False, "", terms) == "incorrect"
    assert suggest(True, False, False, "", terms) == "retrieval_failure"
    assert suggest(False, False, False, "", []) == "coverage_gap"
    assert suggest(False, False, True, "Probably Joy.", []) == "unsupported"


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
        "record_kind": "knowledge",
        "record_id": lib.unit,
    }
    assert _add(lib, lib.at, **good).status_code == 403
    assert _add(lib, lib.jt, **(good | {"key_terms": ["Abuja"]})).status_code == 422
    assert _add(lib, lib.jt, **(good | {"record_kind": "decision"})).status_code == 422
    q = _add(lib, lib.jt, **good).json()
    assert q["status"] == "draft" and q["record_title"] == "Office handbook"
    path = f"{URL}/questions/{q['id']}"
    r = lib.api.post(f"{path}/actions", headers=h(lib.jt), json={"action": "approve"})
    assert r.status_code == 403
    assert lib.api.get(f"{URL}/runs", headers=h(lib.jt)).status_code == 403
    assert _approve(lib, q["id"]).json()["record_state"] == "ok"
    body = {"topic": "operations", **good}
    assert lib.api.put(path, headers=h(lib.jt), json=body).status_code == 409
    # the record changes: Bimad is told to confirm the answer again
    lib.api.patch(
        f"/api/v1/knowledge/{lib.unit}", headers=h(lib.f), json={"body": "We moved to Ikeja."}
    )
    got = lib.api.get(f"{URL}/questions", headers=h(lib.jt)).json()
    assert got["approved"] == 1 and got["questions"][0]["record_state"] == "changed"
    lib.act(lib.unit, "retire")
    got = lib.api.get(f"{URL}/questions", headers=h(lib.f)).json()
    assert got["questions"][0]["record_state"] == "gone"
    assert _approve(lib, q["id"]).status_code == 422
    # an edit by Bimad goes back to draft until it is approved again
    new = lib.knowledge("New office", "Afroshine works from Lagos.")
    e = lib.api.put(path, headers=h(lib.f), json={**body, "record_id": new}).json()
    assert e["status"] == "draft" and e["record_title"] == "New office"
    assert _approve(lib, q["id"]).json()["status"] == "approved"
    # without a record there is nothing to expect, and it still counts as a question
    e = _add(lib, lib.jt, question="Who prints our brochures?").json()
    assert _approve(lib, e["id"]).json()["record_state"] == "none"


def _fill(lib: Library, n: int = 30) -> None:
    """One findable record, one that search misses, and the rest without a record."""
    lost = lib.knowledge("Zebra", "Quagga stripes.")
    rows = [
        ("Where does Afroshine work from?", "Lagos", ["Lagos"], lib.unit),
        ("What colour is our logo?", "Blue", ["Blue"], lost),
    ]
    for q, a, t, rid in rows:
        r = _add(
            lib,
            lib.jt,
            question=q,
            expected_answer=a,
            key_terms=t,
            record_kind="knowledge",
            record_id=rid,
        )
        assert _approve(lib, r.json()["id"]).status_code == 200
    for i in range(n - 2):
        r = _add(lib, lib.jt, question=f"Xylophone number {i}?")
        assert _approve(lib, r.json()["id"]).status_code == 200


def _ai(monkeypatch: pytest.MonkeyPatch, fail: list[bool]) -> list[str]:
    calls: list[str] = []

    async def fake(capability: str, system: str, prompt: str, *a: Any, **k: Any) -> Any:
        calls.append(capability)
        if fail and fail.pop():
            raise gateway.AIRefused("failure", "Claude call failed")
        return gateway.AIResult(
            AIAnswer(answered=True, answer="We work from Lagos.", used_ids=[]), "m", 20_000, None
        )

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(gateway, "run", fake)
    return calls


SIDE_EFFECTS = """select jsonb_build_array(
    (select count(*) from knowledge.questions), (select count(*) from knowledge.gaps),
    (select count(*) from ai.drafts), (select count(*) from ai.approved_answers))::text"""


def test_day_one_run_marks_and_measures(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _ai(monkeypatch, [])
    _fill(lib)
    extra = _add(lib, lib.jt, question="One too many?").json()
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
    # only the question that search can answer costs a call
    assert calls == ["memory.test"] and s["cost_usd"] == 0.02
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
    assert by_q["What colour is our logo?"]["suggested"] == "retrieval_failure"
    assert by_q["Xylophone number 3?"]["suggested"] == "coverage_gap"

    # The run started now by the database clock, so look at the running week.
    lib.sql("update knowledge.test_results set run_started_at = '2027-01-18T06:01:00+01:00'")
    at(monkeypatch, "2027-01-23T07:30:00")
    page = lib.api.post(f"{REPORT}/run", headers=h(lib.f)).json()
    m = measures(page)
    assert m["coverage"]["value"] == "1 of 30" and m["coverage"]["status"] == "ok"
    assert m["accuracy"]["need"] == "0 of 30 answers marked so far"
    states = {i["text"]: i["detail"] for i in items(page, "gaps_open")}
    assert states["Test question: What colour is our logo?"] == "Not found by search: Zebra"
    assert items(page, "ask")[0]["text"] == "Xylophone number 0?"

    lib.api.post(f"{URL}/runs/{s['run_id']}/confirm-correct", headers=h(lib.f))
    for r in run["results"]:
        if r["suggested"] != "correct":
            mark = "outdated" if "logo" in r["question"] else r["suggested"]
            res = lib.api.put(f"{URL}/results/{r['id']}", headers=h(lib.f), json={"mark": mark})
            assert res.status_code == 200
    m = measures(lib.api.post(f"{REPORT}/run", headers=h(lib.f)).json())["accuracy"]
    assert m["value"] == "1 of 30" and m["trend"][-1]["number"] == 3.3
    assert m["detail"].startswith("Day 1 test, 18 Jan 2027: ")
    assert "1 outdated" in m["detail"] and "28 no record yet" in m["detail"]

    # Knowledge added later never rewrites the search check of an older week.
    lib.knowledge("Xylophone", "Number 1 to 30.")
    lib.knowledge("Logo colour", "Blue.")
    at(monkeypatch, "2027-02-06T07:30:00")
    old = measures(lib.api.post(f"{REPORT}/run?week=2027-01-16", headers=h(lib.f)).json())
    assert old["coverage"]["value"] == "1 of 30"
    never = measures(lib.api.post(f"{REPORT}/run?week=2027-01-09", headers=h(lib.f)).json())
    assert never["coverage"]["need"] == "The search check did not run for this week"


def test_trial_run_and_retry(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _ai(monkeypatch, [True])
    assert lib.api.post(f"{URL}/runs", headers=h(lib.f)).status_code == 409
    _fill(lib, 3)
    assert lib.api.post(f"{URL}/runs", headers=h(lib.jt)).status_code == 403
    rid = lib.api.post(f"{URL}/runs", headers=h(lib.f)).json()["run_id"]
    run = lib.api.get(f"{URL}/runs/{rid}", headers=h(lib.f)).json()
    assert run["label"] == "Trial" and not run["full"] and not run["running"]
    assert (run["answered"], run["failed"]) == (2, 1)
    bad = next(r for r in run["results"] if r["status"] == "failed")
    r = lib.api.put(f"{URL}/results/{bad['id']}", headers=h(lib.f), json={"mark": "correct"})
    assert r.status_code == 404
    lib.api.post(f"{URL}/runs/{rid}/continue", headers=h(lib.f))
    run = lib.api.get(f"{URL}/runs/{rid}", headers=h(lib.f)).json()
    assert run["answered"] == 3 and len(calls) == 2  # the two finished answers were not redone
    # a trial never becomes the accuracy figure
    at(monkeypatch, "2027-01-23T07:30:00")
    m = measures(lib.api.post(f"{REPORT}/run", headers=h(lib.f)).json())
    assert m["accuracy"]["need"] == "No full memory test yet"
    assert m["coverage"]["need"] == "3 of 30 test questions approved so far"


def test_day_one_without_enough_questions(lib: Library, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _ai(monkeypatch, [])
    _fill(lib, 2)
    at(monkeypatch, "2027-01-18T06:01:00")
    lib.api.post("/internal/tick", headers=TICK)
    assert calls == []
    notes = lib.api.get("/api/v1/notifications", headers=h(lib.f)).json()["items"]
    assert "Day 1 memory test did not run: 2 of 30 questions approved" in json.dumps(notes)
