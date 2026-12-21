from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.core import db
from app.core.security import Founder, SignedIn
from app.modules.users import profile, service
from app.modules.users.profile import Profile, ProfileFields
from app.modules.users.schemas import CreateUserBody, TemporaryPassword, UpdateUserBody, UserOut

router = APIRouter(prefix="/users", tags=["users"])


class DirectoryEntry(BaseModel):
    id: UUID
    full_name: str
    role: str


@router.get("/directory", response_model=list[DirectoryEntry])
async def directory(_: SignedIn) -> list[DirectoryEntry]:
    """Colleagues' names only, for pickers; every signed-in person may read it."""
    async with db.connection() as conn:
        rows = await conn.fetch(
            "select id, full_name, role::text as role from core.users"
            " where status = 'active' order by full_name"
        )
    return [DirectoryEntry(**dict(r)) for r in rows]


@router.get("", response_model=list[UserOut])
async def list_users(_: Founder) -> list[UserOut]:
    return await service.list_users()


@router.post("", response_model=TemporaryPassword, status_code=201)
async def create_user(body: CreateUserBody, user: Founder, request: Request) -> TemporaryPassword:
    return await service.create_user(request.app.state.auth_provider, body, user.actor(request))


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: UUID, body: UpdateUserBody, user: Founder, request: Request
) -> UserOut:
    return await service.update_user(user_id, body, user.actor(request))


@router.post("/{user_id}/reset-password", response_model=TemporaryPassword)
async def reset_password(user_id: UUID, user: Founder, request: Request) -> TemporaryPassword:
    return await service.reset_password(
        request.app.state.auth_provider, user_id, user.actor(request)
    )


@router.post("/{user_id}/deactivate", response_model=UserOut)
async def deactivate(user_id: UUID, user: Founder, request: Request) -> UserOut:
    return await service.set_active(
        request.app.state.auth_provider, user_id, False, user.actor(request)
    )


@router.post("/{user_id}/reactivate", response_model=UserOut)
async def reactivate(user_id: UUID, user: Founder, request: Request) -> UserOut:
    return await service.set_active(
        request.app.state.auth_provider, user_id, True, user.actor(request)
    )


@router.get("/{user_id}/profile", response_model=Profile)
async def get_profile(user_id: UUID, user: SignedIn) -> Profile:
    """Bimad reads every profile; staff read only their own."""
    return await profile.get_profile(user_id, user)


@router.put("/{user_id}/profile", response_model=Profile)
async def put_profile(
    user_id: UUID, body: ProfileFields, user: Founder, request: Request
) -> Profile:
    return await profile.update_profile(user_id, body, user.actor(request))
