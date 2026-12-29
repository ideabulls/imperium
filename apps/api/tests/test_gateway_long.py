"""A long answer is streamed: slow ones finish, and a failure says why."""

import asyncio
import json
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from app.ai import gateway
from app.core import db
from app.modules.plans import tasks
from tests.test_dailylog import sql

REAL = gateway.anthropic.AsyncAnthropic


class Answer(BaseModel):
    word: str


def events(text: str, stop: str = "end_turn") -> list[bytes]:
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 1},
    }
    parts: list[dict[str, Any]] = [
        {"type": "message_start", "message": message},
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": "", "citations": None},
        },
        *(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": c},
            }
            for c in (text[:5], text[5:])
        ),
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop, "stop_sequence": None},
            "usage": {"output_tokens": 200},
        },
        {"type": "message_stop"},
    ]
    return [f"event: {p['type']}\ndata: {json.dumps(p)}\n\n".encode() for p in parts]


class Slow(httpx2.AsyncByteStream):
    def __init__(self, chunks: list[bytes], pause: float) -> None:
        self.chunks, self.pause = chunks, pause

    async def __aiter__(self) -> Any:
        for c in self.chunks:
            await asyncio.sleep(self.pause)
            yield c


def ask(
    database: str,
    monkeypatch: pytest.MonkeyPatch,
    *answers: httpx2.Response,
    capability: str = "strategy.plan",
    schema: Any = Answer,
) -> tuple[Any, list[dict[str, Any]]]:
    """Run one call against a pretend API; returns the result or refusal, and what was sent."""
    sent: list[dict[str, Any]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return answers[len(sent) - 1]

    monkeypatch.setattr(gateway, "live", lambda: True)
    monkeypatch.setattr(
        gateway.anthropic,
        "AsyncAnthropic",
        lambda **kw: REAL(
            **(kw | {"api_key": "test"}),
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)),
        ),
    )

    async def go() -> Any:
        await db.open_pool(database)
        try:
            return await gateway.run_long(capability, "system", "prompt", schema)
        except gateway.AIRefused as e:
            return e
        finally:
            await db.close_pool()

    return asyncio.run(go()), sent


def stream(chunks: list[bytes], pause: float = 0) -> httpx2.Response:
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, stream=Slow(chunks, pause)
    )


def last_run(database: str) -> dict[str, Any]:
    async def get(conn: Any) -> Any:
        return await conn.fetchrow("select * from ai.runs order by created_at desc limit 1")

    return dict(sql(database, get))


def test_streams_and_counts_the_cost(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    res, sent = ask(database, monkeypatch, stream(events('{"word": "yes"}'), 0.02))
    assert res.parsed == Answer(word="yes")
    assert sent[0]["stream"] is True and sent[0]["fallbacks"] == "default"
    # The form goes in the instructions; the API refuses to enforce one as large as the plan's.
    assert "format" not in sent[0]["output_config"] and '"required": ["word"]' in sent[0]["system"]
    r = last_run(database)
    assert (r["result"], r["input_tokens"], r["output_tokens"]) == ("success", 1000, 200)


def test_a_too_slow_answer_stops_and_says_so(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gateway, "LONG_SECONDS", 0.3)
    res, sent = ask(database, monkeypatch, stream(events('{"word": "yes"}'), 0.12))
    assert "took too long" in str(res) and len(sent) == 1  # not sent and paid for again
    r = last_run(database)
    assert r["result"] == "failure" and "Timeout" in r["error"] and r["input_tokens"] == 1000


def test_a_refused_request_gives_the_reason(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "type": "error",
        "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"},
    }
    res, _ = ask(database, monkeypatch, httpx2.Response(400, json=body))
    assert "error 400" in str(res) and "credit balance is too low" in str(res)


def test_a_cut_off_answer_is_not_used(database: str, monkeypatch: pytest.MonkeyPatch) -> None:
    res, _ = ask(database, monkeypatch, stream(events('{"word": "y', "max_tokens")))
    assert "cut off" in str(res)
    assert "max_tokens" in last_run(database)["error"]


def test_an_answer_that_does_not_fit_is_asked_again_once(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = 'Here it is:\n```json\n{"word": "yes"}\n```'
    res, sent = ask(
        database, monkeypatch, stream(events('{"wrod": "PRIVATE"}')), stream(events(good))
    )
    assert res.parsed == Answer(word="yes") and len(sent) == 2
    second = sent[1]["messages"][0]["content"]
    assert "word: Field required" in second and "PRIVATE" not in second

    res, sent = ask(
        database, monkeypatch, stream(events("no JSON here")), stream(events('{"word": 5}'))
    )
    assert "could not be used" in str(res) and len(sent) == 2
    assert last_run(database)["result"] == "failure"


WORK = {
    "title": "Call hotels",
    "description": "",
    "definition_of_done": "",
    "supports": "",
    "priority": "high",
    "effort_size": "small",
    "starts_on": "2027-01-04",
    "due_on": "2027-01-08",
    "kpi": "",
    "kpi_target": "",
    "needs": "",
    "why": "",
}


@pytest.mark.parametrize(
    ("schema", "answer"),
    [
        (tasks.AIPersonTasks, {"tasks": [WORK | {"plan_ref": "P1"}], "note": ""}),
        (
            tasks.AIRealign,
            {
                "summary": "The meeting comes first",
                "new_tasks": [WORK | {"person": "Abdul"}],
                "changes": [{"task": "T1", "due_on": "2027-01-12", "reason": "It can wait"}],
            },
        ),
    ],
)
def test_employee_tasks_pass_the_real_gateway(
    database: str, monkeypatch: pytest.MonkeyPatch, schema: Any, answer: dict[str, Any]
) -> None:
    res, sent = ask(
        database,
        monkeypatch,
        stream(events(json.dumps(answer))),
        capability=tasks.CAPABILITY,
        schema=schema,
    )
    assert isinstance(res, gateway.AIResult), res
    assert isinstance(res.parsed, schema) and len(sent) == 1
    assert last_run(database)["capability_key"] == "strategy.tasks"
