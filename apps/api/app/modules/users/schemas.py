from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class UserOut(BaseModel):
    id: UUID
    full_name: str
    email: str
    role: str
    status: str
    is_coordinator: bool
    is_knowledge_curator: bool
    is_backup_approver: bool
    must_change_password: bool
    two_factor_enabled: bool
    last_active_at: datetime | None
    created_at: datetime


class CreateUserBody(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    role: Literal["employee", "manager"] = "employee"
    is_coordinator: bool = False
    is_knowledge_curator: bool = False
    is_backup_approver: bool = False


class UpdateUserBody(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    is_coordinator: bool | None = None
    is_knowledge_curator: bool | None = None
    is_backup_approver: bool | None = None


class TemporaryPassword(BaseModel):
    """Shown once on Bimad's screen and shared by hand. Never stored or emailed."""

    user: UserOut
    temporary_password: str
