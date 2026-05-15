import logging

from fastapi import FastAPI

from api.routers import auth, internal
from api.routers.projects import (
    chats_router,
    crud_router,
    files_router,
    folders_router,
    members_router,
    search_router,
    tokens_router,
)
from engine.config import get_settings
from engine import ingestion  # noqa: F401  -- registers task handlers (worker mode needs them)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

settings = get_settings()
app = FastAPI(
    title="Tride",
    description="AI knowledge layer for engineering teams",
    version="0.1.0",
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
    app.include_router(tokens_router)
    app.include_router(internal.router)
