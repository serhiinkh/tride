# engine

Shared engine code for the RAG monorepo: SQLAlchemy models, ingestion pipeline,
embedding/LLM providers, queue abstraction, storage adapters, vector store, and
Alembic migrations. Imported by `apps/api`, `apps/worker`, and `apps/parse`;
not deployed on its own.

Run migrations from the repo root: `make migrate`.
