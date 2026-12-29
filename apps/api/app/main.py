from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.core import db
from app.core.auth_provider import AuthProvider, SupabaseAuth
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import request_context
from app.core.tokens import JwksVerifier, TokenVerifier
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.availability.router import router as availability_router
from app.modules.brain.ask import router as ask_router
from app.modules.brain.hub import router as hub_router
from app.modules.brain.knowledge import router as knowledge_router
from app.modules.brain.records import router as records_router
from app.modules.brief.router import router as brief_router
from app.modules.checkins.router import router as checkins_router
from app.modules.commitments.router import router as commitments_router
from app.modules.dailylog.files import router as dailylog_files_router
from app.modules.dailylog.router import router as dailylog_router
from app.modules.email.router import router as email_router
from app.modules.escalations.router import router as escalations_router
from app.modules.followups.router import router as followups_router
from app.modules.golive.demo import router as demo_router
from app.modules.golive.imports import router as imports_router
from app.modules.golive.router import router as golive_router
from app.modules.hats.router import router as hats_router
from app.modules.health.router import router as health_router
from app.modules.instructions.router import router as instructions_router
from app.modules.instructions.special import router as special_router
from app.modules.internal.router import router as internal_router
from app.modules.kpis.router import router as kpis_router
from app.modules.learning.memory_router import router as memory_router
from app.modules.learning.router import router as learning_router
from app.modules.meetings.router import router as meetings_router
from app.modules.notifications import push
from app.modules.notifications.router import devices_router
from app.modules.notifications.router import router as notifications_router
from app.modules.objectives.router import router as objectives_router
from app.modules.plans.router import router as plans_router
from app.modules.plans.tasks_router import my_router as my_plan_router
from app.modules.plans.tasks_router import router as plan_tasks_router
from app.modules.queue.router import router as queue_router
from app.modules.radar.router import router as radar_router
from app.modules.reports.router import router as reports_router
from app.modules.sales.router import router as sales_router
from app.modules.settings.router import router as settings_router
from app.modules.strategy.note_router import router as note_router
from app.modules.strategy.router import router as strategy_router
from app.modules.tasks.delay import router as delay_router
from app.modules.tasks.router import router as tasks_router
from app.modules.users.router import router as users_router

API_PREFIX = "/api/v1"


def _default_auth(s: Settings) -> AuthProvider | None:
    if s.supabase_url and s.supabase_secret_key:
        return SupabaseAuth(s.supabase_url, s.supabase_secret_key)
    return None


def _default_verifier(s: Settings) -> TokenVerifier | None:
    if s.supabase_jwks_url and s.supabase_jwt_issuer:
        return JwksVerifier(s.supabase_jwks_url, s.supabase_jwt_issuer)
    return None


def create_app(
    auth_provider: AuthProvider | None = None, token_verifier: TokenVerifier | None = None
) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.database_url:
            await db.open_pool(settings.database_url)
        yield
        await push.stop()
        await db.close_pool()

    app = FastAPI(
        title="Imperium API",
        version="0.2.0",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.auth_provider = auth_provider or _default_auth(settings)
    app.state.token_verifier = token_verifier or _default_verifier(settings)

    @app.middleware("http")
    async def alert_after_change(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.method != "GET" and response.status_code < 400:
            push.wake()
        return response

    app.middleware("http")(request_context)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["x-request-id"],
    )
    install_error_handlers(app)
    for r in (
        health_router,
        auth_router,
        users_router,
        audit_router,
        hats_router,
        availability_router,
        checkins_router,
        dailylog_files_router,
        dailylog_router,
        tasks_router,
        delay_router,
        notifications_router,
        devices_router,
        instructions_router,
        special_router,
        queue_router,
        followups_router,
        commitments_router,
        brief_router,
        escalations_router,
        kpis_router,
        radar_router,
        settings_router,
        email_router,
        objectives_router,
        meetings_router,
        hub_router,
        knowledge_router,
        records_router,
        ask_router,
        reports_router,
        learning_router,
        memory_router,
        imports_router,
        golive_router,
        demo_router,
        sales_router,
        strategy_router,
        plans_router,
        plan_tasks_router,
        my_plan_router,
        note_router,
    ):
        app.include_router(r, prefix=API_PREFIX)
    app.include_router(internal_router)
    return app


app = create_app()
