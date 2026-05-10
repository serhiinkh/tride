# Tride

A **project knowledge base** for engineering teams. Upload documents
(meeting notes, architecture docs, user stories, specs) into a project,
then chat with an AI agent that actually understands your corpus —
instead of losing context across Slack threads, Notion pages, and
Google Docs.

## What it does

- **Chat with your project** — agentic RAG over your files. The agent
  plans (search · list folders · list files · read chunks), cites
  sources inline as numbered badges, and streams answers token-by-token.
- **Optional thinking mode** — flip a dropdown to enable extended
  reasoning for hard synthesis questions; pills show the model's
  thoughts as it works.
- **Folder organization** — Google-Drive-style folders with
  drag-and-drop uploads, multi-select, recursive delete.
- **Auto-summary + labels** — every ingested file gets a 3-sentence
  summary and a categorical label (System Architecture, Meeting Notes,
  User Stories, …) generated automatically by the worker.
- **Document parsing** — [Docling](https://www.docling.ai/) handles
  PDF, Word, PowerPoint, Excel, CSV, Markdown, HTML, AsciiDoc, LaTeX,
  and OCR'd images.
- **Bring your own model** — works with Gemini out of the box, or any
  OpenAI-compatible endpoint (Ollama, vLLM, OpenRouter, Together,
  Groq, OpenAI itself). One env-var swap; no lock-in. See
  [Switching models](#switching-models-bring-your-own).
- **Local or cloud** — same code runs offline (Ollama + local Postgres)
  or on GCP (Cloud SQL + GCS + Pub/Sub).

Under the hood: Postgres + `pgvector` (HNSW), hybrid retrieval via
Reciprocal Rank Fusion (BM25 + vector), backends behind protocols
(storage: local / GCS, queue: Redis / Pub/Sub, secrets: env / Secret
Manager) — same code locally and in production. Browser auth is a
HttpOnly cookie session (project-membership scoping).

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

Open <http://localhost:5173>, log in, and create a project. Upload a
few documents (PDF, DOCX, MD…), wait for them to flip to **Ready**,
then start a chat. `make smoke` runs end-to-end automated tests
against the running stack.

## Switching models (Bring your own)

The default stack uses Google Gemini. To run on any other model — local
open-source via [Ollama](https://ollama.com/), self-hosted vLLM, or a
commercial OpenAI-compatible provider (OpenRouter, Together, Groq,
Anyscale, Fireworks, OpenAI itself) — set these env vars in `.env`:

```env
LLM_PROVIDER=openai_compat
EMBEDDING_PROVIDER=openai_compat

# Point at any OpenAI-compatible endpoint:
OPENAI_BASE_URL=http://localhost:11434/v1   # Ollama
OPENAI_API_KEY=ollama                       # any non-empty string for local Ollama
OPENAI_LLM_MODEL=qwen2.5:14b
OPENAI_EMBED_MODEL=nomic-embed-text

# Must match the embedding model's output dimension. Default 768
# works for nomic-embed-text and Gemini's gemini-embedding-001.
EMBEDDING_DIM=768
```

Restart the API and worker. You can mix providers (e.g. Gemini for
chat, Ollama for embeddings) by setting `LLM_PROVIDER` and
`EMBEDDING_PROVIDER` independently.

**Recommended models for the agent** — it uses tool-calling, so not
every small model copes well:

- **Local laptop**: `qwen2.5:14b` or `llama3.1:8b` (Ollama)
- **Local with GPU**: `qwen2.5:32b` or `mistral-small:24b`
- **Cloud (commercial)**: most OpenRouter / Together / Groq SKUs;
  Llama 3.3 70B and Qwen 2.5 72B are roughly Gemini-Flash class
- **OpenAI Inc.**: `gpt-4o-mini` (default) or `gpt-4o`

### Embedding dimensions — pick once, then leave alone

Embeddings from different models live in incomparable vector spaces.
pgvector's column type is fixed at first migrate, and switching models
later requires re-embedding everything. Set `EMBEDDING_DIM` to match
your embedding model **before** the first `make migrate`:

| Model | Dimension |
|---|---|
| `gemini-embedding-001` (default) | 768 |
| `nomic-embed-text` (Ollama) | 768 |
| `bge-base-en-v1.5` | 768 |
| `all-mpnet-base-v2` | 768 |
| `mxbai-embed-large` | 1024 |
| `bge-large-en-v1.5` | 1024 |
| `bge-m3` | 1024 |
| `multilingual-e5-large` | 1024 |
| `text-embedding-3-small` (OpenAI) | 1536 |
| `text-embedding-ada-002` (OpenAI) | 1536 |
| `text-embedding-3-large` (OpenAI) | 3072 |
| `all-minilm` | 384 |

The app logs a loud error at startup if `EMBEDDING_DIM` doesn't match
the configured `OPENAI_EMBED_MODEL`. For models not in this table,
check the model's HuggingFace card or the
[pgvector docs](https://github.com/pgvector/pgvector#vector-functions).

**Changing your mind later?** Drop the DB and re-ingest. There is no
safe way to migrate vectors between dimensions because the data itself
becomes meaningless under a different model — embedding spaces don't
align across models.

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

- Browser sessions: HttpOnly cookie + JWT; project-membership scoping
  enforced by a single FastAPI dep (`require_project_member`).
- Worker `/_internal/jobs` requires Cloud Run IAM — Pub/Sub push uses an
  OIDC token signed for the worker SA.
- Worker concurrency = 1 prevents OOM on parallel large PDFs.
- `MAX_FILE_BYTES` (default 50 MB) and `MAX_DOC_WORDS` (default 200K)
  protect against pathological inputs.
- LLM calls retry with exponential backoff (handles free-tier RPM caps).
- File-type allowlist + clear 415 errors for unsupported uploads.

## Out of scope (today)

- LICENSE, CI, CHANGELOG (deferred)
- AWS/Azure infra modules (abstractions ready)
- OIDC end-user auth (slot exists)
- Reranking, multi-store-per-project

## Layout

```
apps/
├── api/                       # FastAPI HTTP surface
│   └── src/api/
│       ├── main.py
│       ├── routers/           # thin: parse req → service → DTO → schema
│       ├── services/          # File / Folder / Project / Chat / Search services
│       ├── agents/            # ChatAgent + tool registry (search, list, etc.)
│       ├── auth/              # cookie session + project-membership dep
│       ├── vectors/, filters/ # pgvector hybrid search + JSON filter compiler
│       └── schemas.py         # HTTP wire types
├── worker/                    # Local Redis-queue worker
│   └── src/worker/main.py
├── cli/                       # Operator CLI (stub)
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
        ├── services/          # IngestionService + SummarizationService
        ├── auth/              # passwords + JWT for browser sessions
        ├── ingestion/         # docling pipeline + queue handlers
        └── providers/, queues/, secrets/, storage/   # swappable backends

packages/                      # JS/TS shared (stubs for now)
├── ui/  tsconfig/  eslint-config/

contracts/                     # OpenAPI contract (regenerated from FastAPI)
infra/terraform/               # GCP modules + dev/prod environments
docker-compose.yml             # local Postgres + Redis
pyproject.toml                 # uv workspace root
package.json + pnpm-workspace.yaml + turbo.json
```
