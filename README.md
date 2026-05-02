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

Requires Docker, Python 3.12+, [`uv`](https://docs.astral.sh/uv/),
Node 20+, and `pnpm` (auto-installed by Corepack).

```bash
cp .env.example .env                   # then paste your GEMINI_API_KEY
make install                           # uv sync + pnpm install + restore agent skills
make migrate                           # apply alembic schema

# in three separate terminals:
make dev                               # FastAPI on :8000 (also brings up postgres+redis)
make worker                            # local Redis-queue worker
make web                               # Vite dev server on :5173 (proxies API to :8000)

# bootstrap the first user (becomes admin):
curl -X POST localhost:8000/v1/auth/register \
     -H "Content-Type: application/json" \
     -d '{"email":"you@example.com","password":"some-password-12345","name":"You"}'
```

Open <http://localhost:5173>. **The web UI is currently being rebuilt** for the
project + cookie auth model; until then, exercise the API via curl or `make smoke`.

## End-to-end (via API for now)

1. Register the first user (above) → admin
2. Login: `POST /v1/auth/login` with `{email, password}` (sets a `rag_session` cookie)
3. Create a project: `POST /v1/projects` with `{name}` (auto-creates a default store)
4. Upload a file: `POST /v1/projects/{id}/files` (multipart: `file=@…`, optional `chunking_strategy`)
5. Poll the file's `attachments[0].status` until it flips to `completed`
6. Search: `POST /v1/projects/{id}/search` with `{query, top_k}`
7. LLM summary: `POST /v1/projects/{id}/query` with `{query, hits, include_prompt}`

`make smoke` runs the same flow as automated tests against the running stack.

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
(`api` and `worker`).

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
apps/
├── api/                       # FastAPI HTTP surface
│   └── src/api/
│       ├── main.py
│       ├── routers/           # thin: parse req → service → DTO → schema
│       ├── services/          # FileService, VectorStoreService, AttachmentService, SearchService
│       ├── auth/              # FastAPI middleware (key crypto in engine.auth)
│       ├── vectors/, filters/ # pgvector hybrid search + JSON filter compiler
│       └── schemas.py         # HTTP wire types
├── worker/                    # Local Redis-queue worker
│   └── src/worker/main.py
├── cli/                       # Operator CLI (workspace + key admin)
│   └── src/cli/main.py
└── web/                       # Vite + React UI (@rag/web)

python-packages/
└── engine/                    # Shared engine code (api + worker + cli depend on it)
    ├── alembic/               # migrations
    └── src/engine/
        ├── config.py, db.py
        ├── models/            # ORM (one file per aggregate)
        ├── repositories/      # data-access layer (returns ORM)
        ├── dto/               # Pydantic data carriers between layers
        ├── services/          # IngestionService (shared by api+worker)
        ├── auth/api_key.py    # pure crypto (generate/hash/verify)
        ├── ingestion/         # docling pipeline + queue handlers
        └── providers/, queues/, secrets/, storage/

packages/                      # JS/TS shared (stubs for now)
├── ui/  tsconfig/  eslint-config/

contracts/                     # OpenAPI contract (regenerated from FastAPI)
infra/terraform/               # GCP modules + dev/prod environments
docker-compose.yml             # local Postgres + Redis
pyproject.toml                 # uv workspace root
package.json + pnpm-workspace.yaml + turbo.json
```
