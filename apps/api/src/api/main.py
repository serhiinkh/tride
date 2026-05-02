import logging

from fastapi import FastAPI

from api.routers import files, internal, search, vector_store_files, vector_stores
from engine.config import get_settings
from engine import ingestion  # noqa: F401  -- registers task handlers (worker mode needs them)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

settings = get_settings()
app = FastAPI(title="RAG Engine", version="0.1.0")


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    return {"status": "ok"}


if settings.worker_mode:
    app.include_router(internal.router)
else:
    app.include_router(files.router)
    app.include_router(vector_stores.router)
    app.include_router(vector_store_files.router)
    app.include_router(search.router)
    app.include_router(internal.router)
