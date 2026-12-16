from fastapi import APIRouter, Request

from app.core.audit import Actor
from app.core.auth_provider import AuthProvider
from app.core.security import AnySession, client_ip
from app.modules.auth import service
from app.modules.auth.schemas import (
    Me,
    MfaEnrollment,
    MfaVerifyBody,
    PasswordBody,
    RefreshBody,
    Session,
    SetupBody,
    SetupStatus,
    SignInBody,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _auth(request: Request) -> AuthProvider:
    p: AuthProvider = request.app.state.auth_provider
    return p


def _anon(request: Request) -> Actor:
    return Actor(
        type="system",
        ip=client_ip(request),
        device=request.headers.get("user-agent", "")[:200],
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/setup", response_model=SetupStatus)
async def setup_status() -> SetupStatus:
    return SetupStatus(needs_setup=await service.needs_setup())


@router.post("/setup", response_model=Session)
async def setup(body: SetupBody, request: Request) -> Session:
    return await service.setup_founder(
        _auth(request),
        request.app.state.token_verifier,
        body.full_name,
        str(body.email),
        body.password,
        _anon(request),
    )


@router.post("/sign-in", response_model=Session)
async def sign_in(body: SignInBody, request: Request) -> Session:
    return await service.sign_in(
        _auth(request),
        request.app.state.token_verifier,
        str(body.email),
        body.password,
        _anon(request),
    )


@router.post("/refresh", response_model=Session)
async def refresh(body: RefreshBody, request: Request) -> Session:
    return await service.refresh(
        _auth(request), request.app.state.token_verifier, body.refresh_token
    )


@router.post("/sign-out", status_code=204)
async def sign_out(user: AnySession, request: Request) -> None:
    await _auth(request).sign_out(user.access_token)


@router.get("/me", response_model=Me)
async def me(user: AnySession) -> Me:
    return service.me_from_user(user)


@router.post("/password", status_code=204)
async def change_password(body: PasswordBody, user: AnySession, request: Request) -> None:
    await service.change_password(
        _auth(request), user, body.current_password, body.new_password, user.actor(request)
    )


@router.post("/mfa/enroll", response_model=MfaEnrollment)
async def mfa_enroll(user: AnySession, request: Request) -> MfaEnrollment:
    return MfaEnrollment(**await _auth(request).mfa_enroll(user.access_token))


@router.post("/mfa/verify", response_model=Session)
async def mfa_verify(body: MfaVerifyBody, user: AnySession, request: Request) -> Session:
    s = await _auth(request).mfa_verify(user.access_token, body.factor_id, body.code)
    await service.mfa_verified(user, user.actor(request))
    me = service.me_from_user(user).model_copy(update={"two_factor_enabled": True})
    return Session(
        access_token=s.access_token,
        refresh_token=s.refresh_token,
        expires_in=s.expires_in,
        next_step=service.next_step(me, "aal2", s.factors),
        user=me,
    )
