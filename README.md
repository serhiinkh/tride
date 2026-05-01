# RAG Engine

Open-source, cloud-native vector store / retrieval engine. Inspired by OpenAI's
[Retrieval API](https://developers.openai.com/api/docs/guides/retrieval):
**Files** are uploaded once; **Vector Stores** are searchable collections;
**Vector Store Files** are lifecycle-tracked attachments.

- Postgres + `pgvector` (HNSW)
- Hybrid retrieval via Reciprocal Rank Fusion (BM25 + vector)
- [Docling](https://www.docling.ai/) for document parsing + structure-aware chunking
  (PDF, DOCX, PPTX, XLSX, HTML, MD, images)
- Provider-agnostic: ships with Gemini (`gemini-embedding-001` + `gemini-2.5-flash`)
- Backends behind protocols: storage (local / GCS), queue (Redis / Pub/Sub),
  secrets (env / Secret Manager) — same code locally and in production
- API-key auth with workspace scoping

## Get a free Gemini API key

1. Go to <https://aistudio.google.com/apikey>
2. Sign in with a Google account
3. Click **Create API key** → pick (or create) a Google Cloud project
4. Copy the key — you will paste it into `.env` below

The free tier comfortably covers the local quickstart below. See
<https://ai.google.dev/pricing> for current limits.

## Local quickstart

Requires Docker, Python 3.12+, and [`uv`](https://docs.astral.sh/uv/).

```bash
cp .env.example .env                   # then paste your GEMINI_API_KEY
docker compose up -d                   # postgres + pgvector + redis
uv sync
uv run alembic upgrade head
uv run python -m app.admin create-api-key --workspace default
# ↑ prints `rag_...` — copy it into the API Key field in the UI

# in two separate terminals (or use a process manager):
uv run uvicorn app.main:app --reload --port 8000
uv run python -m app.worker
```

Open <http://localhost:8000>.

## End-to-end test

1. Upload a file in the **Files** panel
2. Create a vector store in the **Vector Stores** panel
3. In the **Attach** panel, attach the file to the store with optional
   `attributes` JSON (e.g. `{"lang":"en"}`)
4. Watch the attachment status flip from `in_progress` → `completed`
5. In the **Search** panel, select one or more stores, type a query, and click
   **Ask (RAG)** for a generated answer with citations

## Cloud deployment (GCP)

```bash
cd infra/terraform/environments/dev
terraform init
terraform apply -var project_id=<your-gcp-project>
gcloud builds submit --tag $REGION-docker.pkg.dev/<project>/rag/rag:latest
terraform apply -var project_id=<your-gcp-project>   # second pass wires Cloud Run
```

The Terraform stack creates: Cloud SQL (Postgres + pgvector), GCS bucket,
Pub/Sub topic + push subscription with OIDC, Secret Manager entries,
Artifact Registry repo, service accounts, and two Cloud Run services
(`rag-api` and `rag-worker`).

## Architecture notes

### Two-stage ingestion

Docling parsing can take many seconds on large PDFs. To stay well under
Cloud Run + Pub/Sub limits, ingestion is split:

1. **`ingest_job`**: parse + chunk via Docling, persist chunks (no
   embeddings yet), enqueue N `embed_batch_job`s
2. **`embed_batch_job`**: embed up to 100 chunks per invocation. The last
   batch flips the attachment status to `completed`.

Both jobs are idempotent — Pub/Sub at-least-once redelivery won't double-write.

### Attributes on `VectorStoreFile`, not `Chunk`

Filter expressions compile to JOIN conditions on `vector_store_files.attributes`,
so updating an attribute is O(1) instead of rewriting thousands of chunk rows.

### HNSW memory budget

HNSW indexes live in `shared_buffers` for low-latency search. Rough rule:
**~1.5–2 GB index per 1M chunks at 768 dims**. The dev Cloud SQL tier
(`db-custom-2-7680`) gives ~1.8 GB shared_buffers — comfortable for ~1M
chunks. Size larger for production.

### Pub/Sub `ack_deadline_seconds = 600`

Big PPTX/PDF parses can take minutes. The push subscription is configured
to the maximum 10-minute deadline, and `ingest_job` is idempotent under
row lock to be safe.

### Docling weights baked into image

The Dockerfile runs a tiny dummy `convert()` at build time so model weights
land in the image layer — no HuggingFace pull on first request.

## Production-readiness notes

- API keys: only `prefix + bcrypt(hash)` stored; full key shown once
- Worker `/_internal/jobs` requires Cloud Run IAM — Pub/Sub push uses an
  OIDC token signed for the worker SA
- Worker concurrency = 1 prevents OOM on parallel large PDFs
- `MAX_FILE_BYTES` (default 50 MB) protects against pathological inputs
- Gemini calls retry with exponential backoff (handles free-tier RPM caps)

## Out of scope (today)

- LICENSE, CI, CHANGELOG (deferred)
- AWS/Azure infra modules (abstractions ready)
- OIDC end-user auth (slot exists)
- Reranking, streaming, multi-tenant UI

## Layout

```
app/
├── main.py                # FastAPI app
├── worker.py              # local Redis worker entrypoint
├── admin.py               # CLI: create-api-key, etc.
├── config.py              # pydantic-settings
├── db.py                  # SQLAlchemy session
├── models.py              # ORM
├── schemas.py             # Pydantic
├── api/                   # routers
├── auth/                  # api-key backend + middleware
├── providers/             # Embedding / LLM (Gemini)
├── storage/               # FileStorage: local | GCS
├── queues/                # TaskQueue: redis | pubsub + task registry
├── secrets/               # SecretProvider: env | Secret Manager
├── vectors/               # VectorStore: pgvector + HNSW
├── ingestion/             # Docling pipeline + Taskiq-style tasks
├── filters/               # JSON filter DSL → SQLAlchemy
└── rag/                   # query (RRF retrieve → LLM)
infra/terraform/           # GCP modules + dev/prod environments
web/                       # minimal vanilla-JS UI
```
