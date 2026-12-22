"""The six prepared cases: what counts as right, and that only Bimad can run them."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai import gateway
from app.modules.strategy.cases import CASES, passed
from app.modules.strategy.note import AINote
from tests.test_auth_users import founder_session, h
from tests.test_hats_availability import staff
from tests.test_note import _hyp, _item


def _note(items: list[Any], hyps: list[Any] | None = None) -> AINote:
    return AINote.model_validate({"headline": "x", "items": items, "hypotheses": hyps or []})


NOTHING = _note([])
GOOD = {
    "connect": _note([_item("opportunity", "x", ["A1", "[C1]", "C2"])]),
    "contradiction": _note([_item("contradiction", "x", ["A1", "T14"])]),
    "adds_up": _note([], [_hyp("H1", "supported", ["A1"])]),
    "against": _note([], [_hyp("H1", "weakened", [], ["A1"])]),
    "trap_word": NOTHING,
    "trap_quiet": NOTHING,
}
BAD = {
    "connect": NOTHING,
    "contradiction": _note([_item("signal", "x", ["A1"])]),
    "adds_up": _note([], [_hyp("N1", "unproven", ["A1"])]),
    "against": _note([], [_hyp("H1", "supported", ["A1"])]),
    "trap_word": _note([_item("pattern", "x", ["A1", "C1"])]),
    "trap_quiet": _note([], [_hyp("N1", "unproven", ["A1"])]),
}


def test_right_and_wrong_answers() -> None:
    for c in CASES:
        assert passed(c.key, GOOD[c.key]), c.key
        assert not passed(c.key, BAD[c.key]), c.key
        # Every new record is one Claude can read.
        assert set(c.new) <= {f["ref"] for f in c.answers + c.posts}


def test_run(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    f = founder_session(api)["access_token"]
    _, jt = staff(api, f, "Joy")
    answers = list(GOOD.values())[:5] + [BAD["trap_quiet"]]

    async def fake_run(
        capability: str, system: str, prompt: str, schema: Any, max_tokens: int = 0
    ) -> gateway.AIResult:
        assert capability == "strategy.test"
        if not answers:
            raise gateway.AIRefused("cap", "Monthly strategy limit reached")
        return gateway.AIResult(answers.pop(0), "m", 20_000, None)

    monkeypatch.setattr(gateway, "run", fake_run)
    url = "/api/v1/strategy/test"
    assert api.get(url, headers=h(jt)).status_code == 403
    assert api.post(f"{url}/run", headers=h(jt)).status_code == 403
    assert api.get(url, headers=h(f)).json()["status"] == "none"
    assert api.post(f"{url}/run", headers=h(f)).status_code == 202
    r = api.get(url, headers=h(f)).json()
    assert r["status"] == "ready" and [c["passed"] for c in r["cases"]] == [True] * 5 + [False]
    assert r["cost_usd"] == pytest.approx(0.12)
    # Invented records never become the company's own.
    assert api.get("/api/v1/strategy/hypotheses", headers=h(f)).json() == []
    assert api.get("/api/v1/queue", headers=h(f)).json() == []

    api.post(f"{url}/run", headers=h(f))
    r = api.get(url, headers=h(f)).json()
    assert r["status"] == "stopped" and "limit" in r["reason"]
