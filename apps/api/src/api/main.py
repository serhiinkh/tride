import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.applications import Starlette

from api import mcp_server
from api.routers import auth, internal
from api.routers import oauth as oauth_router
from api.routers.projects import (
    chats_router,
    connected_sources_callback_router,
    connected_sources_router,
    crud_router,
    files_router,
    folders_router,
    members_router,
    suggested_updates_router,
    search_router,
)
from engine.config import get_settings
from engine import ingestion  # noqa: F401  -- registers task handlers (worker mode needs them)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

settings = get_settings()


def create_app() -> FastAPI:
    mcp_app: Starlette | None = None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if mcp_app is None:
            yield
            return
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = FastAPI(
        title="Tride",
        description="AI knowledge layer for engineering teams",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    if settings.worker_mode:
        app.include_router(internal.router)
    else:
        app.include_router(auth.router)
        app.include_router(crud_router)
        app.include_router(members_router)
        app.include_router(files_router)
        app.include_router(folders_router)
        app.include_router(search_router)
        app.include_router(chats_router)
        app.include_router(connected_sources_router)
        app.include_router(connected_sources_callback_router)
        app.include_router(suggested_updates_router)
        app.include_router(oauth_router.router)
        app.include_router(internal.router)
        mcp_app = mcp_server.create_mcp_app()
        app.mount("/", mcp_app)

    return app


app = create_app()
