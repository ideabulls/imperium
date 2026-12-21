"""Settings Bimad can change: escalation thresholds, KPI targets, the AI
model and effort, and the phase (with a reason, kept in phase_changes)."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.core import db
from app.core.audit import write_audit
from app.core.errors import ApiError
from app.core.security import Founder
from app.modules.escalations.engine import DEFAULTS
from app.modules.kpis.engine import LABELS

router = APIRouter(prefix="/settings", tags=["settings"])

EDITABLE = (
    "escalation_thresholds",
    "kpi_targets",
    "current_phase",
    "ai_model",
    "ai_effort",
    "brief_reruns_per_day",
    "corrections_from",
)
MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
EFFORTS = ("low", "medium", "high")


class SettingBody(BaseModel):
    value: Any
    reason: str | None = Field(default=None, max_length=300)


def _validate(key: str, v: Any) -> Any:
    bad = ApiError(422, "invalid", f"Invalid value for {key}")
    if key == "escalation_thresholds":
        if not isinstance(v, dict) or set(v) - set(DEFAULTS):
            raise bad
        for x in v.values():
            if (
                not isinstance(x, list)
                or len(x) != 3
                or not all(isinstance(n, int) for n in x)
                or not 0 <= x[0] <= x[1] <= x[2] <= 30
            ):
                raise ApiError(422, "invalid", "Each rule needs three rising numbers from 0 to 30")
        return v
    if key == "kpi_targets":
        if not isinstance(v, dict) or set(v) - set(LABELS):
            raise bad
        if not all(isinstance(n, int | float) and 0 <= n <= 100 for n in v.values()):
            raise ApiError(422, "invalid", "Targets are percentages from 0 to 100")
        return v
    if key == "current_phase":
        if v not in (1, 2, 3, 4, 5):
            raise bad
        return v
    if key == "ai_model":
        if v not in MODELS:
            raise bad
        return v
    if key == "ai_effort":
        if v not in EFFORTS:
            raise bad
        return v
    if key == "brief_reruns_per_day":
        if not isinstance(v, int) or not 0 <= v <= 10:
            raise bad
        return v
    if key == "corrections_from":
        try:
            return date.fromisoformat(v).isoformat()
        except (TypeError, ValueError):
            raise bad from None
    raise ApiError(404, "not_found", "That setting can't be changed here")


@router.get("", response_model=dict[str, Any])
async def get_settings_(_: Founder) -> dict[str, Any]:
    async with db.connection() as conn:
        rows = await conn.fetch(
            "select key, value from core.settings where key = any($1)", list(EDITABLE)
        )
    out = {r["key"]: r["value"] for r in rows}
    out["_options"] = {"ai_model": MODELS, "ai_effort": EFFORTS, "kpi_labels": LABELS}
    return out


@router.put("/{key}", response_model=dict[str, Any])
async def put_setting(
    key: str, body: SettingBody, user: Founder, request: Request
) -> dict[str, Any]:
    v = _validate(key, body.value)
    async with db.transaction() as conn:
        before = await conn.fetchval("select value from core.settings where key = $1", key)
        if key == "current_phase":
            if not (body.reason and body.reason.strip()):
                raise ApiError(422, "missing", "Give a reason for changing the phase")
            await conn.execute(
                """insert into core.phase_changes (from_phase, to_phase, reason, changed_by)
                   values ($1, $2, $3, $4)""",
                before,
                v,
                body.reason,
                user.id,
            )
        await conn.execute(
            """insert into core.settings (key, value, changed_by, changed_at)
               values ($1, $2, $3, now())
               on conflict (key) do update set value = excluded.value,
                   changed_by = excluded.changed_by, changed_at = now()""",
            key,
            v,
            user.id,
        )
        await write_audit(
            conn,
            user.actor(request),
            "setting.changed",
            "setting",
            None,
            before={"key": key, "value": before},
            after={"key": key, "value": v},
        )
    return {"key": key, "value": v}
