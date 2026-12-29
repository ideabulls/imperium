"""The only place that calls Claude. Every call checks the phase and the
monthly cap, and is written to the cost ledger (ai.runs, ops.cost_daily,
ops.budget_periods). Nothing it returns reaches staff without Bimad's approval."""

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import anthropic
import httpx2
import structlog
from pydantic import BaseModel, ValidationError

from app.core import clock, db
from app.core.config import get_settings

log = structlog.get_logger()

# capability -> lowest phase it may run in (1 Learning ... 5 Executive Intelligence)
CAPABILITIES: dict[str, int] = {
    "analysis.daily": 1,
    "task.suggest": 3,
    "ask.answer": 1,
    "ask.advice": 1,  # a question that needs judgement, from the whole picture
    "memory.test": 1,  # the same answers as ask.answer, only for Bimad to mark
    "report.weekly": 1,
    "sales.discover": 1,
    "sales.research": 1,
    # Strategic Advisory Panel: phase 1 because every proposal waits for Bimad (2026-12-21).
    "strategy.propose": 1,
    "strategy.review": 1,  # weekly check of running strategies, for Bimad only
    "strategy.test": 1,  # six prepared cases, for Bimad only
    "strategy.note": 1,  # the daily Strategic Intelligence Note, for Bimad only
    "strategy.plan": 1,  # the year plan, a draft for Bimad only
    "strategy.tasks": 1,  # employee tasks and their realignment, a draft for Bimad only
    "email.exception": 1,  # words a message about a repeated problem; waits in the Queue
    "email.special": 1,  # words a special instruction; waits for Bimad in the Queue
}

# Web search is billed per search on top of tokens (USD 10 per 1,000).
SEARCH_USD_MICROS = 10_000
# Capabilities with their own monthly sub-cap inside the total cap: prefix -> setting.
SUB_CAPS: dict[str, tuple[str, float]] = {
    "sales.": ("sales_intel_monthly_cap_usd", 35.0),
    "strategy.": ("strategy_monthly_cap_usd", 20.0),
    "email.": ("email_monthly_cap_usd", 5.0),
    "ask.advice": ("advice_monthly_cap_usd", 25.0),
}

# USD micros per token (input, output). Unknown models are priced as Opus.
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
}


class AIRefused(Exception):
    """The gateway would not, or could not, produce an answer."""

    def __init__(self, result: str, message: str) -> None:
        super().__init__(message)
        self.result = result


@dataclass
class AIResult:
    parsed: Any
    model: str
    cost_usd_micros: int
    run_id: Any


def live() -> bool:
    s = get_settings()
    if not s.anthropic_api_key:
        return False
    if s.ai_live_calls is not None:
        return s.ai_live_calls
    return s.app_env in ("staging", "production", "local")


def _cost(model: str, inp: int, out: int, searches: int = 0, discount: float = 1.0) -> int:
    pi, po = PRICES.get(model, PRICES["claude-opus-5-5"])
    return int((inp * pi + out * po) * discount) + searches * SEARCH_USD_MICROS


async def _setting(key: str, default: Any) -> Any:
    async with db.connection() as conn:
        v = await conn.fetchval("select value from core.settings where key = $1", key)
    return default if v is None else v


async def _ledger(
    capability: str,
    model: str | None,
    result: str,
    inp: int = 0,
    out: int = 0,
    ms: int | None = None,
    error: str | None = None,
    searches: int = 0,
    discount: float = 1.0,
) -> Any:
    cost = _cost(model, inp, out, searches, discount) if model else 0
    today = clock.now_wat().date()
    month = date(today.year, today.month, 1)
    async with db.transaction() as conn:
        run_id = await conn.fetchval(
            """insert into ai.runs (capability_key, model, result, input_tokens, output_tokens,
                   cost_usd_micros, latency_ms, error)
               values ($1, $2, $3::ai.run_result, $4, $5, $6, $7, $8) returning id""",
            capability,
            model,
            result,
            inp,
            out,
            cost,
            ms,
            error,
        )
        if cost:
            await conn.execute(
                """insert into ops.cost_daily (day, capability_key, model, runs, input_tokens,
                       output_tokens, cost_usd_micros)
                   values ($1, $2, $3, 1, $4, $5, $6)
                   on conflict (day, capability_key,
                       coalesce(user_id, '00000000-0000-0000-0000-000000000000'::uuid), model)
                   do update set runs = ops.cost_daily.runs + 1,
                       input_tokens = ops.cost_daily.input_tokens + excluded.input_tokens,
                       output_tokens = ops.cost_daily.output_tokens + excluded.output_tokens,
                       cost_usd_micros = ops.cost_daily.cost_usd_micros
                                         + excluded.cost_usd_micros""",
                today,
                capability,
                model,
                inp,
                out,
                cost,
            )
            b = await conn.fetchrow(
                """insert into ops.budget_periods (month, cap_usd, spent_usd_micros)
                   values ($1, $2, $3)
                   on conflict (month) do update
                     set spent_usd_micros = ops.budget_periods.spent_usd_micros + $3
                   returning *""",
                month,
                get_settings().ai_monthly_cap_usd,
                cost,
            )
            await _alerts(conn, b)
    return run_id


async def _alerts(conn: Any, b: Any) -> None:
    spent = b["spent_usd_micros"] / 1_000_000
    cap = float(b["cap_usd"])
    founder = await conn.fetchval(
        "select id from core.users where role = 'founder' and status = 'active' limit 1"
    )
    for pct, col in ((50, "alert_50_at"), (80, "alert_80_at"), (100, "alert_100_at")):
        if spent >= cap * pct / 100 and b[col] is None:
            await conn.execute(
                f"update ops.budget_periods set {col} = now() where month = $1", b["month"]
            )
            if founder:
                await conn.execute(
                    """insert into core.notifications (recipient_id, kind, title)
                       values ($1, 'ai.budget', $2)""",
                    founder,
                    f"AI spend this month reached {pct}% of the USD {cap:.0f} cap "
                    f"(USD {spent:.2f}).",
                )


async def budget_left_usd() -> float:
    today = clock.now_wat().date()
    async with db.connection() as conn:
        spent = await conn.fetchval(
            "select spent_usd_micros from ops.budget_periods where month = $1",
            date(today.year, today.month, 1),
        )
    return get_settings().ai_monthly_cap_usd - (spent or 0) / 1_000_000


async def sub_cap_left_usd(capability: str) -> float | None:
    """What is left of the capability's own monthly cap, or None if it has none."""
    for prefix, (key, default) in SUB_CAPS.items():
        if capability.startswith(prefix):
            cap = float(await _setting(key, default))
            today = clock.now_wat().date()
            async with db.connection() as conn:
                spent = await conn.fetchval(
                    """select coalesce(sum(cost_usd_micros), 0) from ops.cost_daily
                        where day >= $1 and capability_key like $2""",
                    date(today.year, today.month, 1),
                    prefix + "%",
                )
            return cap - int(spent) / 1_000_000
    return None


async def _guard(capability: str) -> None:
    min_phase = CAPABILITIES.get(capability)
    if min_phase is None:
        raise AIRefused("failure", f"Unknown capability {capability}")
    phase = int(await _setting("current_phase", 1))
    if phase < min_phase:
        await _ledger(capability, None, "refused_phase")
        raise AIRefused("refused_phase", f"{capability} starts in phase {min_phase}")
    if await budget_left_usd() <= 0.05:
        await _ledger(capability, None, "refused_budget")
        raise AIRefused("refused_budget", "Monthly AI budget is used up")
    sub = await sub_cap_left_usd(capability)
    if sub is not None and sub <= 0.05:
        await _ledger(capability, None, "refused_budget")
        raise AIRefused("refused_budget", "This feature's monthly AI budget is used up")
    if not live():
        raise AIRefused("failure", "AI calls are off (no key set)")


async def run[T: BaseModel](
    capability: str, system: str, prompt: str, schema: type[T], max_tokens: int = 16000
) -> AIResult:
    await _guard(capability)
    model = str(await _setting("ai_model", "claude-opus-5-5"))
    effort = str(await _setting("ai_effort", "medium"))
    client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=240)
    started = time.monotonic()
    try:
        resp = await client.beta.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": effort},  # type: ignore[arg-type]
            output_format=schema,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIError as e:
        ms = int((time.monotonic() - started) * 1000)
        await _ledger(capability, model, "failure", ms=ms, error=f"{type(e).__name__}: {e}"[:500])
        log.error("ai.failed", capability=capability, error=str(e))
        raise AIRefused("failure", "Claude call failed") from e
    ms = int((time.monotonic() - started) * 1000)
    inp, out = resp.usage.input_tokens, resp.usage.output_tokens
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        await _ledger(
            capability, resp.model, "failure", inp, out, ms, f"stop_reason={resp.stop_reason}"
        )
        raise AIRefused("failure", f"No usable answer (stop_reason={resp.stop_reason})")
    run_id = await _ledger(capability, resp.model, "success", inp, out, ms)
    return AIResult(resp.parsed_output, resp.model, _cost(resp.model, inp, out), run_id)


# A long answer -----------------------------------------------------------------
# Streamed, so a slow answer is not cut off by a request timeout and sent again. The limit
# stays under the 10 minutes a job is reserved for, so a second run never starts beside it.
LONG_SECONDS = 540


def _why(e: Exception) -> str:
    """The reason in words Bimad can act on. Only for features that Bimad alone sees."""
    if isinstance(e, TimeoutError | anthropic.APITimeoutError):
        return "Claude took too long to answer. Please continue; the finished parts are kept."
    if isinstance(e, anthropic.APIStatusError):
        if e.status_code in (429, 529) or e.status_code >= 500:
            return f"Claude is busy right now (error {e.status_code}). Please try again later."
        return f"Claude did not accept the request (error {e.status_code}): {e.message}"[:400]
    return "The connection to Claude was lost. Please continue; the finished parts are kept."


def _json(text: str) -> str:
    """The JSON object in an answer, without a code fence or words around it."""
    return text[text.find("{") : text.rfind("}") + 1]


async def run_long[T: BaseModel](
    capability: str, system: str, prompt: str, schema: type[T], max_tokens: int = 64000
) -> AIResult:
    """For answers with a large form. The API refuses to enforce a form this size ("compiled
    grammar is too large"), so Claude reads it in the instructions and the answer is checked
    here. An answer that does not fit is asked for once more, with what was wrong."""
    await _guard(capability)
    model = str(await _setting("ai_model", "claude-opus-5-5"))
    effort = str(await _setting("ai_effort", "medium"))
    client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=120)
    system += (
        "\n\nAnswer with one JSON object and nothing else: no introduction and no code fence. It "
        "must fit this JSON schema, with every required field present and spelled as here:\n"
        + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    )
    deadline = time.monotonic() + LONG_SECONDS
    again = ""
    for _ in range(2):
        started = time.monotonic()
        inp = 0
        try:
            async with (
                asyncio.timeout(deadline - started),
                client.beta.messages.stream(
                    model=model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": prompt + again}],
                    output_config={"effort": effort},  # type: ignore[arg-type]
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                ) as stream,
            ):
                async for event in stream:
                    if event.type == "message_start":
                        inp = event.message.usage.input_tokens
                resp = await stream.get_final_message()
        except (anthropic.APIError, httpx2.TransportError, TimeoutError) as e:
            ms = int((time.monotonic() - started) * 1000)
            error = f"{type(e).__name__}: {e}"[:500]
            await _ledger(capability, model, "failure", inp, ms=ms, error=error)
            log.error("ai.failed", capability=capability, error=error, ms=ms)
            raise AIRefused("failure", _why(e)) from e
        ms = int((time.monotonic() - started) * 1000)
        inp, out = resp.usage.input_tokens, resp.usage.output_tokens
        problem = f"stop_reason={resp.stop_reason}"
        if resp.stop_reason == "end_turn":
            text = "".join(b.text for b in resp.content if b.type == "text")
            try:
                parsed = schema.model_validate_json(_json(text))
            except ValidationError as e:
                # Where and what, never the answer's own words: they may be private.
                wrong = "; ".join(
                    f"{'.'.join(map(str, x['loc'])) or 'answer'}: {x['msg']}"
                    for x in e.errors(include_input=False, include_url=False)[:10]
                )
                problem = f"does not fit the form: {wrong}"[:500]
                again = (
                    "\n\nCORRECTION\nAn earlier answer to this task could not be used, because "
                    f"it did not fit the JSON schema: {wrong}. Give the whole answer again."
                )
            else:
                run_id = await _ledger(capability, resp.model, "success", inp, out, ms)
                return AIResult(parsed, resp.model, _cost(resp.model, inp, out), run_id)
        await _ledger(capability, resp.model, "failure", inp, out, ms, problem)
        log.error("ai.failed", capability=capability, error=problem, ms=ms)
        if resp.stop_reason == "max_tokens":
            raise AIRefused("failure", "Claude's answer was cut off because it was too long.")
        if resp.stop_reason != "end_turn":
            raise AIRefused("failure", f"Claude gave no usable answer ({problem}).")
    raise AIRefused("failure", f"Claude's answer could not be used twice: {problem}"[:400])


# Web research -----------------------------------------------------------------
# Claude with the web search and web fetch server tools, returning a schema.
# Used by Sales Intelligence. Live calls resume a paused turn a few times;
# batch calls run overnight at half the token price.


def web_tools(max_searches: int, max_fetches: int) -> list[dict[str, Any]]:
    return [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": max_searches},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": max_fetches},
    ]


def _block_dicts(content: Any) -> list[dict[str, Any]]:
    """Content blocks as plain dicts to send back unchanged after a pause."""
    out = []
    for b in content:
        d = b.model_dump(mode="json", exclude_none=True) if hasattr(b, "model_dump") else dict(b)
        d.pop("parsed_output", None)
        out.append(d)
    return out


def _searches(usage: Any) -> int:
    stu = getattr(usage, "server_tool_use", None)
    return int(getattr(stu, "web_search_requests", 0) or 0) if stu else 0


@dataclass
class WebResult:
    parsed: Any
    model: str
    cost_usd_micros: int
    searches: int
    paused_content: list[dict[str, Any]] | None = None


async def research[T: BaseModel](
    capability: str,
    system: str,
    prompt: str,
    schema: type[T],
    max_searches: int = 8,
    max_fetches: int = 4,
    max_tokens: int = 32000,
    resumes: int = 3,
) -> WebResult:
    await _guard(capability)
    model = str(await _setting("ai_model", "claude-opus-5-5"))
    effort = str(await _setting("ai_effort", "medium"))
    client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=600)
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    container: str | None = None
    total_cost = total_searches = 0
    started = time.monotonic()
    for _ in range(resumes + 1):
        extra: dict[str, Any] = {"container": container} if container else {}
        try:
            resp = await client.beta.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,  # type: ignore[arg-type]
                tools=web_tools(max_searches, max_fetches),  # type: ignore[arg-type]
                output_config={"effort": effort},  # type: ignore[arg-type]
                output_format=schema,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **extra,
            )
        except anthropic.APIError as e:
            ms = int((time.monotonic() - started) * 1000)
            await _ledger(
                capability, model, "failure", ms=ms, error=f"{type(e).__name__}: {e}"[:500]
            )
            log.error("ai.failed", capability=capability, error=str(e))
            raise AIRefused("failure", "Claude call failed") from e
        ms = int((time.monotonic() - started) * 1000)
        inp, out, n = resp.usage.input_tokens, resp.usage.output_tokens, _searches(resp.usage)
        total_cost += _cost(resp.model, inp, out, n)
        total_searches += n
        if getattr(resp, "container", None) is not None:
            container = resp.container.id  # type: ignore[union-attr]
        if resp.stop_reason == "pause_turn":
            await _ledger(capability, resp.model, "success", inp, out, ms, searches=n)
            messages.append({"role": "assistant", "content": _block_dicts(resp.content)})
            continue
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            await _ledger(
                capability,
                resp.model,
                "failure",
                inp,
                out,
                ms,
                f"stop_reason={resp.stop_reason}",
                searches=n,
            )
            raise AIRefused("failure", f"No usable answer (stop_reason={resp.stop_reason})")
        await _ledger(capability, resp.model, "success", inp, out, ms, searches=n)
        return WebResult(resp.parsed_output, resp.model, total_cost, total_searches)
    raise AIRefused("failure", "Research did not finish after several resumes")


async def batch_submit(
    capability: str,
    system: str,
    schema: type[BaseModel],
    items: list[tuple[str, list[dict[str, Any]]]],
    max_searches: int = 8,
    max_fetches: int = 4,
    max_tokens: int = 32000,
) -> str:
    """Submit (custom_id, messages) pairs as one batch; returns the batch id."""
    await _guard(capability)
    model = str(await _setting("ai_model", "claude-opus-5-5"))
    effort = str(await _setting("ai_effort", "medium"))
    fmt = {"type": "json_schema", "schema": anthropic.transform_schema(schema)}
    client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=120)
    requests = [
        {
            "custom_id": cid,
            "params": {
                "model": model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": msgs,
                "tools": web_tools(max_searches, max_fetches),
                "output_config": {"effort": effort, "format": fmt},
            },
        }
        for cid, msgs in items
    ]
    try:
        b = await client.beta.messages.batches.create(requests=requests)  # type: ignore[arg-type]
    except anthropic.APIError as e:
        await _ledger(capability, model, "failure", error=f"{type(e).__name__}: {e}"[:500])
        raise AIRefused("failure", "Batch submit failed") from e
    return str(b.id)


async def batch_collect[T: BaseModel](
    capability: str, batch_id: str, schema: type[T]
) -> dict[str, WebResult | str] | None:
    """None while the batch runs; then custom_id -> WebResult, or an error string.
    A paused request comes back as a WebResult with paused_content set."""
    client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=120)
    b = await client.beta.messages.batches.retrieve(batch_id)
    if b.processing_status != "ended":
        return None
    out: dict[str, WebResult | str] = {}
    async for r in await client.beta.messages.batches.results(batch_id):
        res = r.result
        if res.type != "succeeded":
            out[r.custom_id] = f"batch result {res.type}"
            continue
        m = res.message
        inp, o, n = m.usage.input_tokens, m.usage.output_tokens, _searches(m.usage)
        cost = _cost(m.model, inp, o, n, discount=0.5)
        if m.stop_reason == "pause_turn":
            await _ledger(capability, m.model, "success", inp, o, searches=n, discount=0.5)
            out[r.custom_id] = WebResult(None, m.model, cost, n, _block_dicts(m.content))
            continue
        text = "".join(getattr(c, "text", "") for c in m.content if c.type == "text")
        try:
            parsed = schema.model_validate_json(text)
        except ValueError as e:
            await _ledger(
                capability,
                m.model,
                "failure",
                inp,
                o,
                error=f"unparsable: {e}"[:500],
                searches=n,
                discount=0.5,
            )
            out[r.custom_id] = f"unparsable answer (stop_reason={m.stop_reason})"
            continue
        await _ledger(capability, m.model, "success", inp, o, searches=n, discount=0.5)
        out[r.custom_id] = WebResult(parsed, m.model, cost, n)
    return out
