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


@router.get("/health", response_model=Health)
async def health() -> Health:
    s = get_settings()
    return Health(
        status="ok",
        env=s.app_env,
        version="0.2.0",
        time_wat=now_wat().isoformat(),
        database=await db.ping(),
    )
