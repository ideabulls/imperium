"""Internal routes, called only by the Supabase scheduler with the tick secret."""

import hmac

from fastapi import APIRouter, Header
from pydantic import BaseModel

from app.core.clock import now_wat
from app.core.config import get_settings
from app.core.errors import ApiError

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


class TickResult(BaseModel):
    ok: bool
    time_wat: str
    jobs_run: int


@router.post("/tick", response_model=TickResult)
async def tick(x_tick_secret: str | None = Header(default=None)) -> TickResult:
    expected = get_settings().internal_tick_secret
    if not expected or not x_tick_secret or not hmac.compare_digest(expected, x_tick_secret):
        raise ApiError(401, "unauthenticated", "Invalid tick secret")
    # Sprint 2: run due jobs from ops.jobs here, at most about 90 seconds of work.
    return TickResult(ok=True, time_wat=now_wat().isoformat(), jobs_run=0)
