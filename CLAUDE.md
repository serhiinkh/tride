# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Common commands

All operator workflows go through the root `Makefile`. The Makefile auto-loads `.env`, so targets that `cd` into subdirectories (e.g. `make migrate`) still see `DATABASE_URL` etc.

```bash
make install              # uv sync + pnpm install
make up / make down       # Postgres + Redis (docker compose)
make migrate              # alembic upgrade head (run from python-packages/engine/)
make dev                  # API on :8000 with autoreload (depends on: up, migrate)
make worker               # Redis-queue worker
make web                  # Vite dev server on :5173 (proxies /v1, /healthz, /_internal to :8000)
make key                  # Mint API key. Vars: WORKSPACE=default LABEL=
make typecheck            # turbo typecheck across JS workspace
```

Direct `uv run` invocation when bypassing Make (note `--package` selects the workspace member):
```bash
uv run --package api uvicorn api.main:app --reload
uv run --package worker python -m worker.main
uv run --package cli python -m cli.main create-api-key --workspace default
```

For local dev, run `make dev`, `make worker`, `make web` in three terminals; mint a key with `make key` and paste it into the web Settings page.

## Workspace layout

This is a `uv` + `pnpm` monorepo with two parallel workspace systems:

- **uv workspace** (`pyproject.toml` at root): four Python packages — `api`, `worker`, `cli`, `engine`
- **pnpm workspace** (`pnpm-workspace.yaml`): one app (`apps/web`) + three stub packages (`packages/{ui,tsconfig,eslint-config}`)

Each Python app uses src layout: `apps/<app>/src/<app>/` and `python-packages/engine/src/engine/`. The directory after `src/` is the importable Python package (`from api.routers import …`, `from engine.models import …`).

## The boundary rule that shapes everything

**`engine` contains code shared by ≥2 of {api, worker, cli}. Anything used by only one app lives in that app.**

This is the load-bearing architectural decision. When adding new code, ask: which apps will use this?

- Used by api + worker → `engine/`
- Used by api + cli (e.g. auth crypto, ApiKey + Workspace models for cli admin) → `engine/`
- Used by api only (e.g. DTOs, `VectorStoreRepository`, FastAPI routers, vector search backend) → `apps/api/src/api/`
- Used by cli only (e.g. `WorkspaceRepository`) → `apps/cli/src/cli/`

**Models are a special case**: all SQLAlchemy ORM classes live in `engine/models/` regardless of which app uses each one. They share `Base.metadata` and Alembic owns the schema; splitting them across packages would invert the engine→apps dependency direction.

## Layered architecture inside api

Each request flows through fixed layers — do not skip them:

```
HTTP request
  → router        (apps/api/src/api/routers/*.py)         parse, auth, error mapping
    → service     (apps/api/src/api/services/*.py)        business logic, cross-aggregate orchestration
      → repository (engine/repositories/, api/repositories/) data access only — every SELECT/INSERT/UPDATE
        → ORM      (engine/models/*.py)                    SQLAlchemy declarative
```

Return types per layer:
- **Repos return ORM objects.** Worker needs ORM for `with_for_update()` row locking and tracked updates; we kept that flexibility everywhere.
- **Services return DTOs** (Pydantic, `engine/dto/` for shared DTOs, `api/dto/` for api-only). Services do `DTO.model_validate(orm_row)` at the boundary.
- **Routers return HTTP wire schemas** (`api/schemas.py`). Routers map DTO → wire schema via small `_to_out()` helpers. Wire schemas can hide internal fields (e.g. `storage_key` is in `FileDTO` but not `FileOut`).

Routers must not import `engine.models`, `engine.repositories`, or `sqlalchemy`. The architecture check is `grep -rn "from engine.models\|from engine.repositories\|from sqlalchemy" apps/api/src/api/routers/` — should return nothing.

`session.execute()` and `session.add/delete()` should only appear in `repositories/`, `db.py`, and `vectors/pgvector_store.py` (the dynamic-SQL exception for hybrid search). Routers and services own `session.commit()` (transaction boundaries).

## Auth model

`auth_dependency` (`apps/api/src/api/auth/middleware.py`) is a FastAPI `Depends` that returns a `UUID` workspace_id. Every router that needs auth declares `workspace_id: UUID = Depends(auth_dependency)` and passes it to the service. Services use it as a query filter — there's no per-row RLS. Workspace scoping is enforced in code via repository method signatures (`list_by_workspace(workspace_id)`, `get(workspace_id, file_id)`, etc.).

API key crypto (`engine/auth/api_key.py`) is shared by api (verifies on each request) and cli (mints new keys). The crypto is pure (`bcrypt`); the FastAPI middleware lives in api.

## Two-stage ingestion (worker side)

`AttachmentService.attach()` creates a `vector_store_files` row and enqueues an `ingest_job`. The worker pipeline is two-staged for Cloud Run + Pub/Sub timing limits:

1. **`ingest_job`** (`IngestionService.parse_and_chunk_vsf` in `engine/services/ingestion_service.py`) — locks the VSF, parses + chunks via Docling, persists `chunks` rows with `embedding=NULL`, sets `pending_chunk_count = N`, enqueues `ceil(N/100)` `embed_batch_job`s.
2. **`embed_batch_job`** — embeds up to 100 chunks per invocation. Each invocation atomically decrements `pending_chunk_count`; the one that drives it to 0 flips VSF status to `completed`.

Both stages are idempotent (row lock + `pending_chunk_count IS NULL` guard for stage 1; `embedding IS NOT NULL` skip for stage 2). Pub/Sub at-least-once redelivery cannot double-write.

The handlers in `engine/ingestion/handlers.py` are thin shims — they open a session, construct `IngestionService`, and call a method. All business logic is in the service.

## Data shape (non-obvious bits)

- **Each attachment owns its chunks.** Attaching the same `File` to two `VectorStore`s parses + embeds twice, producing two independent `Chunk` sets. This is intentional — different attachments can have different `chunking_strategy` and different `attributes` for filter-time scoping.
- **Filters target `vector_store_files.attributes`, not `chunks`.** Updating an attribute is O(1) (one row) instead of rewriting thousands of chunk rows. The filter compiler (`api/filters/compiler.py`) emits SQL that joins through the VSF table.
- **Hybrid search is RRF over BM25 + vector** (`api/vectors/pgvector_store.py`). Both rankers select 50 candidates, then a Reciprocal Rank Fusion CTE merges them. The HNSW vector index and GIN/tsvector lexical index both live on `chunks`.

## Schema migrations

- Alembic config + versions live in `python-packages/engine/alembic/`, not at repo root.
- `alembic/env.py` imports `engine.db.Base` and `engine.models` (the `__init__.py` registers every model on `Base.metadata`). **If you add a new ORM class, also add it to `engine/models/__init__.py`** — otherwise alembic autogenerate produces empty migrations.
- The HNSW vector index, GIN index on `chunks.content_tsv`, and GIN index on `vector_store_files.attributes` are created by hand in `0001_init.py` (not declared on the ORM). `alembic check` will always report them as "should remove" — that's expected noise; do not "fix" it by removing the indexes.

## Conventions worth knowing before editing

- Service files (`apps/api/src/api/services/*.py`) start with `from __future__ import annotations`. Without it, the `list()` method shadows `list[T]` in type annotations and breaks at class definition time.
- Single `uv.lock` at repo root covers all four Python packages. Per-app Dockerfiles use `uv sync --package <name> --frozen` to install only that app's deps.
- Per-app Dockerfiles (`apps/api/Dockerfile`, `apps/worker/Dockerfile`) build with **repo root as build context** so they can copy `python-packages/engine/` and the workspace lock. Web has no Dockerfile yet (deploy as static).
- The api does not serve the Vite bundle. Run `make web` for the UI; Vite dev server proxies `/v1`, `/healthz`, `/_internal` to `:8000`.
- `WORKER_MODE=true` on the api process exposes only `/_internal/jobs` (Pub/Sub push handler) — used in cloud where api and worker are separate Cloud Run services pointing at the same image. Locally, the api always exposes both.
- Backends behind protocols: storage (`local | gcs`), queue (`redis | pubsub`), secrets (`env | gcp`). Selected by `*_BACKEND` env vars in `engine/config.py`. Adding a third backend means implementing the protocol in `engine/<area>/<name>.py` and wiring it in `engine/<area>/__init__.py`.

## Reusable utilities to know about

- `engine/queues/__init__.py` — `register("task_name")` decorator for handlers; `dispatch(name, payload)` for Pub/Sub push handler. Both `RedisQueue.run_worker()` and `pubsub_push` route through these.
- `engine/providers/registry.py` — `get_embedding_provider()` and `get_llm_provider()` are the universal factories; both gated on `EMBEDDING_PROVIDER` / `LLM_PROVIDER`. Adding a new provider (e.g. Ollama, Anthropic) means subclassing the protocols in `engine/providers/base.py` and registering in `registry.py`.
- `engine/storage/__init__.py` — `get_file_storage()` returns the configured `FileStorage`. Used by both `FileService.upload` (api) and `IngestionService` (worker).
- `engine/db.py` — `get_session()` is the FastAPI dependency; `get_sessionmaker()` is for worker handlers and CLI commands that need to manage their own session lifetime.

## Things deliberately not done yet

- **No tests.** Architecture is testable (services + repos with explicit constructor deps), but pytest setup hasn't been done.
- **No CI.** No `.github/workflows/`.
- **`infra/terraform/`** is from the pre-restructure layout — image references and entrypoints point at the old `app.main:app` and single `Dockerfile`. Reviving cloud deploy needs that updated.
