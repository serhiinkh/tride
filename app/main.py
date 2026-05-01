import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import files, internal, search, vector_store_files, vector_stores
from app.config import get_settings
from app import ingestion  # noqa: F401  -- registers task handlers (worker mode needs them)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

settings = get_settings()
app = FastAPI(title="RAG Engine", version="0.1.0")


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    return {"status": "ok"}


if settings.worker_mode:
    # Worker service: only the Pub/Sub push handler is exposed.
    app.include_router(internal.router)
else:
    app.include_router(files.router)
    app.include_router(vector_stores.router)
    app.include_router(vector_store_files.router)
    app.include_router(search.router)
    # Internal handler is also mounted on the API in case API+Worker are co-deployed
    # (e.g. local dev). In cloud, the Pub/Sub push subscription targets the worker URL.
    app.include_router(internal.router)

    # Vite build output. `cd web && pnpm install && pnpm build` populates it.
    # In dev, run `pnpm dev` (port 5173) which proxies API calls to :8000.
    # Mounted last because `html=True` is a catch-all and would otherwise
    # shadow API routes.
    web_dist = Path(__file__).parent.parent / "web" / "dist"
    if web_dist.exists():
        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="ui")
