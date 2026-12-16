"""Internal routes, called only by the Supabase scheduler (pg_cron + pg_net)."""

import hmac

from fastapi import APIRouter, Header
from pydantic import BaseModel

from app.core import clock, db
from app.core.config import get_settings
from app.core.errors import ApiError
from app.jobs.runner import tick as run_tick

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


class TickResult(BaseModel):
    ok: bool
    time_wat: str
    jobs_queued: int
    jobs_run: int


async def _valid(secret: str | None) -> bool:
    if not secret:
        return False
    expected = get_settings().internal_tick_secret
    if expected and hmac.compare_digest(expected, secret):
        return True
    # The scheduler sends the token generated in the database (migration 0010).
    try:
        async with db.connection() as conn:
            token = await conn.fetchval("select token from ops.tick_token")
    except RuntimeError:
        return False
    return bool(token) and hmac.compare_digest(str(token), secret)


@router.post("/tick", response_model=TickResult)
async def tick(x_tick_secret: str | None = Header(default=None)) -> TickResult:
    if not await _valid(x_tick_secret):
        raise ApiError(401, "unauthenticated", "Invalid tick secret")
    async with db.transaction() as conn:
        await conn.execute(
            """insert into core.settings (key, value) values ('last_tick_at', to_jsonb(now()::text))
               on conflict (key) do update set value = excluded.value, changed_at = now()"""
        )
    queued, ran = await run_tick()
    return TickResult(
        ok=True, time_wat=clock.now_wat().isoformat(), jobs_queued=queued, jobs_run=ran
    )
