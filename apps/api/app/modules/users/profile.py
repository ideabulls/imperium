"""Employee profiles (Sprint S10): one job-description profile per person.

Bimad reads and edits every profile; each person reads their own. Staff do
not edit their profile: they send corrections through Company Context as a
'profile_update' post, which Bimad reviews (see app/modules/brain/hub.py)."""

from datetime import datetime, time
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

import asyncpg
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import to_jsonable_python

from app.core import db
from app.core.audit import Actor, write_audit
from app.core.errors import ApiError
from app.core.security import CurrentUser


class Skill(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    level: Literal["basic", "working", "expert"] = "working"


class ProfileArea(BaseModel):
    hat_id: UUID
    name: str
    role: Literal["owner", "backup"]
    weight: Literal["primary", "secondary"]


class ProfileFields(BaseModel):
    """The fields Bimad edits. Limits match migration 0045."""

    job_title: str | None = Field(default=None, max_length=120)
    job_description: str | None = Field(default=None, max_length=8000)
    other_duties: str | None = Field(default=None, max_length=4000)
    skills: list[Skill] = Field(default_factory=list, max_length=40)
    experience: str | None = Field(default=None, max_length=4000)
    years_in_role: Decimal | None = Field(default=None, ge=0, le=60, decimal_places=1)
    decision_authority: str | None = Field(default=None, max_length=2000)
    spend_limit: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    spend_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    working_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    start_time: time = time(8, 0)
    end_time: time = time(18, 0)
    reports_to: UUID | None = None
    may_direct: list[UUID] = Field(default_factory=list, max_length=10)
    outside_projects: list[str] = Field(default_factory=list, max_length=20)
    capacity_points: int = Field(default=20, ge=1, le=200)
    kpi_targets: dict[str, float] = Field(default_factory=dict, max_length=20)

    @field_validator(
        "job_title",
        "job_description",
        "other_duties",
        "experience",
        "decision_authority",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("job_title")
    @classmethod
    def _title_len(cls, v: str | None) -> str | None:
        if v is not None and len(v) < 2:
            raise ValueError("Job title needs at least 2 characters")
        return v

    @field_validator("working_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        days = sorted(set(v))
        if not days or any(d < 1 or d > 7 for d in days):
            raise ValueError("Working days are 1 (Monday) to 7 (Sunday), at least one")
        return days

    @field_validator("outside_projects")
    @classmethod
    def _projects(cls, v: list[str]) -> list[str]:
        out = [p.strip() for p in v if p.strip()]
        if any(len(p) > 200 for p in out):
            raise ValueError("Each outside project can be up to 200 characters")
        return out

    @model_validator(mode="after")
    def _rules(self) -> "ProfileFields":
        if self.end_time <= self.start_time:
            raise ValueError("End time must be after start time")
        if (self.spend_limit is None) != (self.spend_currency is None):
            raise ValueError("Give a spending limit and its currency together")
        self.may_direct = list(dict.fromkeys(self.may_direct))
        return self


class Profile(ProfileFields):
    user_id: UUID
    full_name: str
    reports_to_name: str | None
    areas: list[ProfileArea]
    updated_at: datetime


_FIELDS = list(ProfileFields.model_fields)


def _snap(r: asyncpg.Record) -> dict[str, Any]:
    """Audit-friendly copy of the stored fields."""
    out: dict[str, Any] = to_jsonable_python({k: r[k] for k in _FIELDS})
    return out


async def _row(conn: asyncpg.Connection, user_id: UUID, lock: bool = False) -> asyncpg.Record:
    # Older rows may predate the trigger in theory; make sure one exists.
    await conn.execute(
        """insert into core.employee_profiles (user_id)
             select id from core.users where id = $1 on conflict (user_id) do nothing""",
        user_id,
    )
    r = await conn.fetchrow(
        f"select * from core.employee_profiles where user_id = $1{' for update' if lock else ''}",
        user_id,
    )
    if r is None:
        raise ApiError(404, "not_found", "No such user")
    return r


async def _build(conn: asyncpg.Connection, r: asyncpg.Record) -> Profile:
    names = await conn.fetchrow(
        """select u.full_name, m.full_name as reports_to_name
             from core.users u left join core.users m on m.id = $2
            where u.id = $1""",
        r["user_id"],
        r["reports_to"],
    )
    areas = await conn.fetch(
        """select h.id as hat_id, h.name,
                  case when a.owner_id = $1 then 'owner' else 'backup' end as role, a.weight
             from core.hat_assignments a join core.hats h on h.id = a.hat_id
            where a.ends_on is null and h.status = 'active'
              and (a.owner_id = $1 or a.backup_id = $1)
            order by (a.owner_id = $1) desc, (a.weight = 'primary') desc, h.sort_order""",
        r["user_id"],
    )
    return Profile(
        **{k: r[k] for k in _FIELDS},
        user_id=r["user_id"],
        full_name=names["full_name"],
        reports_to_name=names["reports_to_name"],
        areas=[ProfileArea(**dict(a)) for a in areas],
        updated_at=r["updated_at"],
    )


async def get_profile(user_id: UUID, viewer: CurrentUser) -> Profile:
    if not viewer.is_founder and viewer.id != user_id:
        raise ApiError(404, "not_found", "No such profile")
    async with db.transaction() as conn:
        return await _build(conn, await _row(conn, user_id))


async def update_profile(user_id: UUID, body: ProfileFields, actor: Actor) -> Profile:
    if body.reports_to == user_id or user_id in body.may_direct:
        raise ApiError(422, "invalid", "A person cannot report to or direct themselves")
    async with db.transaction() as conn:
        before = await _row(conn, user_id, lock=True)
        people = [p for p in [body.reports_to, *body.may_direct] if p]
        if people:
            found = await conn.fetchval(
                "select count(*) from core.users where id = any($1::uuid[]) and status = 'active'",
                people,
            )
            if found != len(set(people)):
                raise ApiError(422, "invalid", "Reports to and may direct must be active accounts")
        values = body.model_dump(mode="python")
        values["skills"] = [s.model_dump() for s in body.skills]
        sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(_FIELDS))
        try:
            r = await conn.fetchrow(
                f"""update core.employee_profiles set {sets}, updated_by = ${len(_FIELDS) + 2}
                     where user_id = $1 returning *""",
                user_id,
                *[values[k] for k in _FIELDS],
                actor.id,
            )
        except asyncpg.CheckViolationError as e:
            raise ApiError(422, "invalid", "Some profile values are out of range") from e
        assert r is not None
        await write_audit(
            conn,
            actor,
            "profile.updated",
            "employee_profile",
            user_id,
            before=_snap(before),
            after=_snap(r),
        )
        return await _build(conn, r)
