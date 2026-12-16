from uuid import UUID

from fastapi import APIRouter, Request

from app.core.security import Founder
from app.modules.users import service
from app.modules.users.schemas import CreateUserBody, TemporaryPassword, UpdateUserBody, UserOut

router = APIRouter(prefix="/users", tags=["users"])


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
