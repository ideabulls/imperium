from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

NextStep = Literal["mfa_enroll", "mfa_verify", "change_password", "done"]


class Me(BaseModel):
    id: UUID
    full_name: str
    email: str
    role: str
    is_coordinator: bool
    is_knowledge_curator: bool
    is_backup_approver: bool
    must_change_password: bool
    two_factor_enabled: bool


class Session(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    next_step: NextStep
    mfa_factor_id: str | None = None
    user: Me


class SignInBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class SetupStatus(BaseModel):
    needs_setup: bool


class SetupBody(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)


class RefreshBody(BaseModel):
    refresh_token: str


class PasswordBody(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=200)


class MfaEnrollment(BaseModel):
    factor_id: str
    qr_code: str | None
    secret: str | None
    uri: str | None = None


class MfaVerifyBody(BaseModel):
    factor_id: str
    code: str = Field(pattern=r"^\d{6}$")
