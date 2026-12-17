"""The only place that calls Claude. Every call checks the phase and the
monthly cap, and is written to the cost ledger (ai.runs, ops.cost_daily,
ops.budget_periods). Nothing it returns reaches staff without Bimad's approval."""

import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import anthropic
import structlog
from pydantic import BaseModel

from app.core import clock, db
from app.core.config import get_settings

log = structlog.get_logger()

# capability -> lowest phase it may run in (1 Learning ... 5 Executive Intelligence)
CAPABILITIES: dict[str, int] = {
    "analysis.daily": 1,
    "task.suggest": 3,
    "ask.answer": 1,
    "report.weekly": 1,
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


def _cost(model: str, inp: int, out: int) -> int:
    pi, po = PRICES.get(model, PRICES["claude-opus-5-5"])
    return int(inp * pi + out * po)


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
) -> Any:
    cost = _cost(model, inp, out) if model else 0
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


async def run[T: BaseModel](
    capability: str, system: str, prompt: str, schema: type[T], max_tokens: int = 16000
) -> AIResult:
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
    if not live():
        raise AIRefused("failure", "AI calls are off (no key set)")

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
