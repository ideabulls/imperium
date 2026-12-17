from fastapi import APIRouter
from pydantic import BaseModel

from app.core import db
from app.core.clock import now_wat
from app.core.config import get_settings

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: str
    env: str
    version: str
    time_wat: str
    database: str
    scheduler: str


async def _scheduler() -> str:
    """'n jobs, last tick <time>' so the founder can see pg_cron is calling us."""
    try:
        async with db.connection() as conn:
            last = await conn.fetchval(
                "select value #>> '{}' from core.settings where key = 'last_tick_at'"
            )
            try:
                jobs = await conn.fetchval(
                    "select count(*) from cron.job where jobname like 'imperium_tick%'"
                )
            except Exception:
                jobs = None
    except Exception:
        return "unknown"
    cron = "pg_cron missing" if jobs is None else f"{jobs} cron jobs"
    return f"{cron}, last tick {last or 'never'}"


@router.get("/health", response_model=Health)
async def health() -> Health:
    s = get_settings()
    return Health(
        status="ok",
        env=s.app_env,
        version="0.9.0",
        time_wat=now_wat().isoformat(),
        database=await db.ping(),
        scheduler=await _scheduler(),
    )
