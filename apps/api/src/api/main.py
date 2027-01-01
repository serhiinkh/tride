from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.applications import Starlette

from api import mcp_server
from api.routers import auth, auth_oidc, internal, avatars, admin, jira
from api.routers import oauth as oauth_router
from api.routers.projects import (
    brief_router,
    changes_router,
    chats_router,
    connected_sources_callback_router,
    connected_sources_router,
    crud_router,
    files_router,
    folders_router,
    jira_router,
    members_router,
    suggested_updates_router,
    file_notes_router,
    search_router,
)
from api.unavailable import DatabaseUnavailableMiddleware, StartupCheck
from engine.config import get_settings
from engine.logging import (
    bind_trace_context,
    clear_trace_context,
    configure_logging,
    parse_cloud_trace_context,
)
from engine.ingestion import handlers  # noqa: F401  -- registers task handlers
from engine.services import check_embedding_setup

configure_logging()

settings = get_settings()
# The job receiver and the agent service sign nobody in, so they have no session secret.
settings.require_secrets(sessions=not (settings.internal_jobs_only or settings.agents_only))


def create_app() -> FastAPI:
    mcp_app: Starlette | None = None
    # Looked up when it runs, so tests can replace it.
    embedding_check = StartupCheck(lambda: check_embedding_setup())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        embedding_check.run_or_postpone()
        if mcp_app is None:
            yield
            return
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = FastAPI(
        title="Tride",
        description="Context layer for teams and agents",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # The first one added is the innermost, so its answers get the headers below too.
    app.add_middleware(DatabaseUnavailableMiddleware, check=embedding_check)

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        # API responses are JSON or file downloads, never meant to be sniffed
        # into another type or framed (security review S-8).
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.middleware("http")
    async def trace_context_middleware(request: Request, call_next):
        bind_trace_context(parse_cloud_trace_context(request.headers.get("x-cloud-trace-context")))
        try:
            return await call_next(request)
        finally:
            clear_trace_context()

    if settings.internal_jobs_only:
        app.include_router(internal.router)
    elif settings.agents_only:
        mcp_app = mcp_server.create_mcp_app()
        # It opens in a browser, so it belongs to the service behind the login.
        mcp_app.router.routes[:] = [
            route for route in mcp_app.router.routes if getattr(route, "path", None) != "/authorize"
        ]
        app.mount("/", mcp_app)
    else:
        app.include_router(auth.router)
        app.include_router(auth_oidc.router)
        app.include_router(avatars.router)
        app.include_router(crud_router)
        app.include_router(members_router)
        app.include_router(files_router)
        app.include_router(folders_router)
        app.include_router(search_router)
        app.include_router(chats_router)
        app.include_router(brief_router)
        app.include_router(admin.router)
        app.include_router(connected_sources_router)
        app.include_router(connected_sources_callback_router)
        app.include_router(jira.router)
        app.include_router(jira_router)
        app.include_router(suggested_updates_router)
        app.include_router(changes_router)
        app.include_router(file_notes_router)
        app.include_router(oauth_router.router)
        # /_internal/jobs is deliberately NOT mounted here. It has no auth of its
        # own and relies on Cloud Run OIDC, which only guards the worker service
        # (INTERNAL_JOBS_ONLY=true). Elsewhere the worker takes jobs from PostgreSQL instead.
        mcp_app = mcp_server.create_mcp_app()
        app.mount("/", mcp_app)

    return app


app = create_app()
