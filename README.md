# Tride

A **project knowledge base** for engineering teams. Upload documents
(meeting notes, architecture docs, user stories, specs) into a project,
then chat with an AI agent that actually understands your corpus —
instead of losing context across Slack threads, Notion pages, and
Google Docs.

## What it does

- **Chat with your project** — multi-agent RAG over your files. A
  planner classifies the question, dedicated specialists gather
  evidence (search · folder/file scan · deep-dive reading), and a
  synthesizer composes the answer with inline numbered citations,
  streamed token-by-token. See [Multi-agent architecture](#multi-agent-architecture).
- **Optional thinking mode** — flip a dropdown to enable extended
  reasoning for hard synthesis questions; pills show the model's
  thoughts as it works.
- **Folder organization** — Google-Drive-style folders with
  drag-and-drop uploads, multi-select, archive/restore, and permanent
  delete when needed.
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
Reciprocal Rank Fusion (BM25 + vector), swappable storage and queue
adapters (local/GCS, Redis/Pub/Sub), Terraform-managed cloud secrets
injected as environment variables, and a dedicated Docling parse
service in cloud. Browser auth is a HttpOnly cookie session
(project-membership scoping).

## Core principles

- **Data privacy first** — Tride should be deployable where sensitive
  project data already lives: on a laptop, inside a company cloud
  account, or in a tightly controlled private environment.
- **Bring your own infrastructure** — storage, queueing, secrets,
  models, embeddings, and external integrations should be configurable
  by the deployment owner rather than tied to a Tride-hosted SaaS
  control plane.
- **Do not reinvent the data source** — teams should keep editing
  connector-backed documents in the tools they already trust, such as
  Google Drive, Notion, GitHub, or internal systems. Tride indexes and
  connects that context; it should not become the primary editor for
  external sources.
- **Direct upload stays as the private fallback** — uploading files
  directly to a project remains useful for local/offline use, highly
  sensitive data, quick experiments, and teams that do not want to
  connect an external source. Minimal local editing is acceptable for
  direct-uploaded text/Markdown because Tride is then the source of
  truth.
- **One project-scoped context layer** — files, synced sources, chat,
  search, and MCP access should all resolve through the same project
  boundary so agents see the intended corpus and nothing else.

## Get a free Gemini API key

1. Go to <https://aistudio.google.com/apikey>
2. Sign in with a Google account
3. Click **Create API key** → pick (or create) a Google Cloud project
4. Copy the key — you will paste it into `.env` below

Restrict this key to the **Generative Language API**. For local development,
you can leave application restrictions broad if needed, but the API restriction
should not allow every Google API.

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
make dev                               # FastAPI on :18000 (also brings up postgres+redis+parse)
make worker                            # local Redis-queue worker; delegates parsing to parse service
make web                               # Vite dev server on :15173 (proxies API to :18000)

# bootstrap the first user (becomes admin):
curl -X POST localhost:18000/v1/auth/register \
     -H "Content-Type: application/json" \
     -d '{"email":"you@example.com","password":"some-password-12345","name":"You"}'
```

Open <http://localhost:15173>, log in, and create a project. Upload a
few documents (PDF, DOCX, MD…), wait for them to flip to **Ready**,
then start a chat. `make smoke` runs end-to-end automated tests
against the running stack.

### Environment file

`.env.example` is intentionally sparse: it is split into common values and
cloud-specific values, with explanations kept here.

Common values are usable both locally and in cloud:

- `API_URL`, `WEB_URL` define the app origins. Local defaults use Tride's
  `1xxxx` port scheme; see [docs/PORTS.md](docs/PORTS.md).
- `DATABASE_URL` is the local database path. If `CLOUD_SQL_CONNECTION_NAME` is
  set, the app uses Cloud SQL IAM auth over private IP instead.
- `QUEUE_BACKEND` chooses the background-job adapter (`redis` locally,
  `pubsub` in cloud). Secrets are always read from environment variables;
  Terraform wires Secret Manager values into Cloud Run env vars.
- `LOCAL_STORAGE_DIR` and `GCS_BUCKET` define file byte storage. If
  `GCS_BUCKET` is set, Tride uses Google Cloud Storage; otherwise it stores
  files on local disk.
- `PARSE_SERVICE_URL` points to the local compose parse service by default
  (`http://localhost:18081`). Cloud Terraform sets it to the private parse
  Cloud Run URL.
- `GEMINI_*`, `OPENAI_*`, `LLM_PROVIDER`, and `EMBEDDING_PROVIDER` choose the
  model provider. See [Switching models](#switching-models-bring-your-own).
- `GOOGLE_DRIVE_*` values are only needed when enabling the local Google Drive
  connector.

Cloud-specific values are normally set by Terraform, not by a local `.env`:
`CLOUD_SQL_CONNECTION_NAME`, `GCS_BUCKET`, `PUBSUB_*`, `PARSE_SERVICE_URL`,
and `GCP_PROJECT_ID`.

### Optional Google Drive connector

To sync selected Google Drive folders, enable the Google Drive API and
Google Picker API in Google Cloud. Create a Web OAuth client and add
this authorized JavaScript origin:

```text
http://localhost:15173
```

Create an API key for Google Picker, restrict it to:

- Application restriction: `http://localhost:15173/*`
- API restriction: **Google Picker API**

Then set these values in `.env` and restart the API + worker:

```env
CONNECTOR_TOKEN_SECRET=replace-with-a-stable-random-secret
GCP_PROJECT_ID=your-google-cloud-project-number-or-id
GOOGLE_DRIVE_CLIENT_ID=...
GOOGLE_DRIVE_CLIENT_SECRET=...
GOOGLE_DRIVE_PICKER_API_KEY=...
```

In the web app, open a project, go to **Settings → Sources**, click
**Connect Google Drive**, and select one or more folders. The worker
indexes synced files through the same ingestion pipeline as uploads.

> **Why 5-digit ports?** Tride uses the `1xxxx` scheme so it doesn't
> collide with other side projects on your laptop (3000, 8000, 5173 are
> typically taken). Leading digit = project (1 here), last 4 preserve
> the canonical port (8000 → 18000, 5173 → 15173, 5432 → 15432, 6379
> → 16379). Full table + how to apply the scheme to other projects:
> [docs/PORTS.md](docs/PORTS.md).

## MCP server

Tride exposes a Streamable HTTP MCP endpoint at `/mcp`, protected by
OAuth. MCP clients dynamically register, open a browser consent flow,
and receive access to exactly one project selected during consent. The
default scope set is read-only; direct text edits require clients to
request `files:write` explicitly.

The server exposes these read tools:

- `search(query, top_k = 5)` returns ranked chunks from
  the selected project.
- `query(question, top_k = 5)` searches first, then asks Tride to answer
  with the returned hits.
- `context(file_id, chunk_id, window = 2)` returns neighboring chunks
  around a hit. Use the `file_id` and `chunk_id` from a prior `search`
  result.
- `snapshot()` returns a compact, cited manifest of active project files.
- `suggest_update(...)` records an agent-reported suggested update for a
  file; use it for PDFs, Office docs, Google Drive sources, or any case
  where direct editing is not appropriate.
- `list_suggested_updates(status = "open")` lists suggested updates for
  the selected project. Use `status = "all"` to include resolved and
  dismissed items.

When `files:write` is granted, the server also exposes:

- `apply_suggested_update(suggested_update_id)` applies a reviewed
  suggested update by ID, marks it resolved, and queues re-ingestion.
- `dismiss_suggested_update(suggested_update_id)` dismisses a reviewed
  suggested update by ID.
- `read_text_file(file_id)` returns editable direct-upload Markdown/plain
  text content plus its current `sha256`.
- `apply_text_patch(file_id, expected_sha256, patch)` applies a unified
  diff to editable direct-upload Markdown/plain text only. This is the
  lower-level direct write path for trusted automation; normal agents
  should prefer `suggest_update` and `apply_suggested_update`.

With Codex:

```bash
codex mcp add tride --url http://localhost:18000/mcp
codex mcp login tride --scopes search:read,files:read
# For direct text patching:
codex mcp login tride --scopes search:read,files:read,files:write
```

With Claude Code:

```bash
claude mcp add --transport http tride http://localhost:18000/mcp
```

Then run `/mcp` in Claude Code and authenticate. The browser flow uses
your Tride session; if you are not signed in, log in and approve one
project on the consent page. Active grants appear under the project's
Settings → Connected apps card, where you can revoke access.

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

## Multi-agent architecture

Chat is built on a [LangGraph](https://github.com/langchain-ai/langgraph)
state graph with one job per node, instead of one giant prompt that
has to handle every question shape. Each specialist gets a focused
system prompt and a small tool surface; adding a new question type is
a new node + a new edge, not a paragraph appended to a monolith.

![Agent graph](docs/agent-graph.png)

The flow:

  - **Planner** (Gemini Flash, JSON output) classifies the user's
    question into a typed `Plan` with one of six intents:
    `specific_fact`, `overview`, `deep_dive`, `comparison`,
    `follow_up`, `no_op`. Routing is purely on `Plan.intent` — no
    LLM-driven hops downstream.

  - **Walker** lists folders + files (optionally filtered by the
    planner's guessed `target_label` like "Meeting Notes"). Used for
    `overview` and `comparison` to give the synthesizer corpus shape.

  - **Searcher** runs hybrid (BM25 + vector) search via the existing
    `SearchService.smart_search` (which already does query rewriting
    + history-aware reformulation). Produces the citable `[N]` chunks.

  - **DeepDiver** reads top files in full via `get_file_chunks`. Used
    for `overview`/`comparison` (read what walker surfaced) and
    `deep_dive` (read the file searcher landed on).

  - **Synthesizer** (Gemini Flash, streaming) composes the final
    answer from accumulated evidence with inline `[N]` citations.
    Honors the request's `thinking` flag via Gemini 2.x's
    `thinking_budget` parameter.

The runner translates LangGraph's stream into the same `AgentEvent`
contract the SSE endpoint already speaks, so the frontend doesn't
care that there are multiple specialists under the hood.

### Evaluating the agent

`make eval` runs `tests/eval/run_eval.py` against the live stack:
sends each curated question in `tests/eval/questions.yaml`, scores
answers on must-mention substrings + minimum citations + LLM-as-judge
rubric, and writes per-question + per-intent results to
`tests/eval/results-<timestamp>.json`. Edit `questions.yaml` to match
your project corpus before running. Diff successive results files to
catch regressions when you tweak specialist prompts.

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

The Terraform stack in `infra/terraform/environments/dev` deploys to a single
GCP project, behind a Google-managed external HTTPS load balancer with IAP
gating access to a configurable list of Google identities. Bots and scanners
get a 403 at the load balancer **before** any Cloud Run cold-start cost.

Two deployment modes from the same stack, picked by a single Terraform var:

- **Default (Vertex AI Gemini-based)** — what most deployments use. Cheap,
  fast. api + worker + parse + web services behind LB+IAP or internal
  Cloud Run IAM. Cloud Run service accounts call Vertex AI directly, so
  no Gemini API key is needed in cloud. Cost: ~$50-150/mo idle.
- **Private (opt-in)** — adds two more Cloud Run services: `inference`
  (RTX Pro 6000, 96GB VRAM, baked llama3.3:70b AWQ) and `embed`
  (CPU-only Ollama, baked bge-large). api/worker swap to the
  `openai_compat` provider pointing at internal URLs over IAM-authenticated
  service-to-service calls. For privacy-sensitive deployments where data
  shouldn't leave the customer's VPC. Cost: ~$200-400/mo idle plus
  request-based GPU compute.

### One-time prerequisites

1. **Pick a domain strategy.** For dev, leave `app_domain` empty and
   Terraform will derive `tride-<lb-ip-with-dashes>.nip.io` from the reserved
   load balancer IP. For production, set a domain you control (e.g.
   `tride.acme.com`) and point its A record at the LB IP.
2. **Create the Terraform state bucket.** Terraform uses a GCS backend, but
   backend configuration is loaded before Terraform can create resources, so
   this bucket is a bootstrap prerequisite. Use a dedicated project-owned
   bucket, not the app files bucket:
   ```bash
   export PROJECT_ID=your-gcp-project-id
   export REGION=us-central1

   gcloud services enable storage.googleapis.com --project "$PROJECT_ID"
   gcloud storage buckets create "gs://${PROJECT_ID}-terraform-state" \
     --project "$PROJECT_ID" \
     --location "$REGION" \
     --uniform-bucket-level-access
   gcloud storage buckets update "gs://${PROJECT_ID}-terraform-state" \
     --versioning
   ```
   Restrict bucket IAM to the people or automation that run Terraform. Do not
   grant app service accounts access to this bucket.
3. **Configure the OAuth consent screen** in the GCP console:
   APIs & Services → OAuth consent screen → choose Internal (Workspace
   org) → publish.
4. **Create the IAP OAuth 2.0 client manually** under APIs & Services →
   Credentials → Create Credentials → OAuth client ID → Web application. Add
   an Authorized redirect URI of:
   `https://iap.googleapis.com/v1/oauth/clientIds/<CLIENT_ID>:handleRedirect`
   (after creating the client, come back to add the URI with its own ID).
   This step is manual because Google deprecated the IAP OAuth Admin API
   in July 2025; it can no longer be safely managed via Terraform. Terraform
   requires `iap_oauth_client_id`, `iap_oauth_client_secret`, and
   `iap_allowed_members`, keeps IAP enabled on both LB backends, provisions
   the IAP service agent, and grants that service agent Cloud Run Invoker on
   the protected API/web services.
   Use a dedicated client for IAP; do not reuse the Google Drive connector
   OAuth client. Store the client ID/secret in local `terraform.tfvars`
   (`*.tfvars` is gitignored), not in tracked files or shell history. If the
   secret is ever pasted into chat, logs, or terminal output, rotate it in
   Google Cloud and update `terraform.tfvars` before the next apply.
5. **Optional: create a Google Drive connector OAuth client** if you want
   Settings → Sources → Google Drive. This can be done after the first
   Terraform apply, once `terraform output app_domain` is known for nip.io
   deployments. Use a separate Web application OAuth client with:
   - Authorized JavaScript origin: `https://<app_domain>`
   - Authorized redirect URI: `https://<app_domain>/v1/connectors/google-drive/callback`
   Terraform creates the Google Picker browser API key and restricts it to
   `https://<app_domain>/*` plus the Google Picker API only.

For a guided local setup, run:

```bash
make gcp
# or on a fresh clone:
make install-gcp
```

The setup command prompts for the required GCP/IAP values, initial Tride admin
credentials, and optional Google Drive connector credentials. It writes the
ignored local files `backend.hcl` and `terraform.tfvars`, can create or verify
the Terraform state bucket, and stores the bootstrap admin password in Secret
Manager so it does not go into Terraform state. Terraform creates the Google
Picker browser API key with hostname and API restrictions.

### Default deploy (Vertex AI Gemini)

```bash
cd infra/terraform/environments/dev

# Preferred:
make -C ../../../.. gcp

# Or manually:
# cp backend.hcl.example backend.hcl
# cp terraform.tfvars.example terraform.tfvars
# Edit backend.hcl + terraform.tfvars with project_id, IAP OAuth client
# values, bootstrap admin email/name, and optional Google Drive values.
# Store the bootstrap admin password in Secret Manager under
# bootstrap_admin_password_secret_id.

terraform init -backend-config=backend.hcl

# If this environment already has local terraform.tfstate, migrate it once:
# terraform init -migrate-state -backend-config=backend.hcl
# After a successful migration, remove local terraform.tfstate* files.

# First create the repo used by Cloud Build. Terraform still needs the
# required IAP vars, but this target avoids creating Cloud Run services
# before images exist.
terraform apply -target=module.artifact_registry

cd ../../../..

# Build the api/web images. The cloud worker reuses the api image with
# INTERNAL_JOBS_ONLY=true.
gcloud builds submit --config apps/api/cloudbuild.yaml --substitutions _TAG=$(git rev-parse --short HEAD) .
gcloud builds submit --config apps/web/cloudbuild.yaml --substitutions _TAG=$(git rev-parse --short HEAD) .

# Build the dedicated Docling parse image. It is larger and changes less often,
# so `make push-parse` keeps it separate from the normal api/web push path.
gcloud builds submit --config apps/parse/cloudbuild.yaml --substitutions _TAG=$(git rev-parse --short HEAD) .

cd infra/terraform/environments/dev

# Wire the freshly-built tags. Get tags from `gcloud artifacts docker
# images list us-central1-docker.pkg.dev/<project>/tride/api`.
terraform apply \
  -var image_tag=$(git -C ../../../.. rev-parse --short HEAD) \
  -var web_image_tag=$(git -C ../../../.. rev-parse --short HEAD) \
  -var parse_image_tag=$(git -C ../../../.. rev-parse --short HEAD)

# Run schema migrations after the api image is live.
gcloud run jobs execute migrate --region us-central1 --wait

# Create the first Tride admin directly in the app database. This replaces
# manual browser registration for cloud installs.
gcloud run jobs execute seed-admin --region us-central1 --wait

# Get the effective domain/URL. If app_domain was empty this is the
# generated nip.io hostname. Wait 10-60 min for the managed SSL cert
# to provision.
terraform output app_domain
terraform output app_url
terraform output lb_ip
```

Once DNS resolves and the cert provisions, hit `terraform output app_url` in
a browser. IAP redirects to Google sign-in; only allowed members can reach
the app. Log in with the bootstrap admin credentials collected by `make gcp`
and start uploading.

### Private mode (self-hosted llama3.3:70b)

Add three flags to the apply (everything else identical to the default):

```bash
terraform apply \
  -var use_private_inference=true \
  -var inference_image_tag=latest \
  -var embed_image_tag=latest \
  …all the default-mode flags…

# Build the inference + embed images (HF token in Secret Manager
# named "hf-token" if you use a gated model variant).
gcloud builds submit --config apps/inference/cloudbuild.yaml .  # ~60-90 min
gcloud builds submit --config apps/embed/cloudbuild.yaml .       # ~5 min
```

⚠️ **Switching modes is destructive.** Default mode embeds at 768
dimensions (Gemini); private mode at 1024 (bge-large). pgvector column
type is fixed at first migrate, so flipping `use_private_inference`
on an existing DB won't let you query old vectors with the new model.
Either flip on a fresh DB or re-ingest after the switch.

### What gets deployed

| Resource | Default | Private mode |
|---|---|---|
| Cloud SQL PostgreSQL 18 + pgvector (private IP only) | ✓ | ✓ |
| Private VPC + Private Service Access | ✓ | ✓ |
| Memorystore (not used today; queue is Pub/Sub) | — | — |
| GCS bucket for files | ✓ | ✓ |
| Pub/Sub topic + push subscription with OIDC | ✓ | ✓ |
| Cloud Scheduler due-sync trigger for connected sources | ✓ | ✓ |
| Secret Manager (JWT, connector secrets, bootstrap admin password) | ✓ | ✓ |
| Artifact Registry repo | ✓ | ✓ |
| `api` Cloud Run (internal LB ingress) | ✓ | ✓ |
| `worker` Cloud Run (internal ingress) | ✓ | ✓ |
| `parse` Cloud Run (private Docling parse service) | ✓ | ✓ |
| `web` Cloud Run (SPA, internal LB ingress) | ✓ | ✓ |
| `inference` Cloud Run (RTX Pro 6000) | — | ✓ |
| `embed` Cloud Run (CPU) | — | ✓ |
| External HTTPS LB + Google-managed cert + IAP | ✓ | ✓ |
| Service accounts + IAM bindings | ✓ | ✓ |

## Architecture notes

### Two-stage ingestion

Docling parsing can take many seconds on large PDFs. Locally and in cloud, the
worker delegates parse+chunk work to a parse service via `PARSE_SERVICE_URL`.
The local service runs in Docker Compose on `localhost:18081`, while cloud uses
a private Cloud Run service. `PARSE_SERVICE_URL` is required for ingestion. In
all modes ingestion is split:

1. **`ingest_job`**: parse + chunk via the parse service, persist chunks
   (no embeddings yet), enqueue N `embed_batch_job`s
2. **`embed_batch_job`**: embed up to 100 chunks per invocation. The last
   batch flips the attachment status to `completed`.

Both jobs are idempotent — Pub/Sub at-least-once redelivery won't double-write.

### Attributes on `VectorStoreFile`, not `Chunk`

Filter expressions compile to JOIN conditions on `vector_store_files.attributes`,
so updating an attribute is O(1) instead of rewriting thousands of chunk rows.

### Cloud SQL auth and memory budget

Cloud deploys use Cloud SQL IAM database authentication over private IP.
Terraform disables public IPv4 on Cloud SQL, creates a private VPC with Private
Service Access, attaches API/worker/migration Cloud Run workloads with Direct
VPC egress, enables `cloudsql.iam_authentication`, creates IAM database users
for the API and worker service accounts, and grants them
`roles/cloudsql.instanceUser`. When `CLOUD_SQL_CONNECTION_NAME` is set, the app
uses the Cloud SQL Python Connector with automatic IAM auth over private IP.
Without it, local development falls back to `DATABASE_URL`.

The dev Cloud SQL tier defaults to PostgreSQL 18 on `db-g1-small` to keep idle
cost down while starting new deployments on the latest supported major version.
That is enough for small projects and connector testing, but not for large vector
indexes. HNSW indexes benefit from memory; a rough rule is **~1.5-2 GB index per
1M chunks at 768 dims**. Size the tier up and optionally set
`shared_buffers_pages` in Terraform for larger corpora or production loads.

### Cloud logging

Cloud deploys set `LOG_FORMAT=json`. Application logs omit their own timestamp
so Cloud Logging owns the timestamp, emit `severity` and `message`, and attach
`logging.googleapis.com/trace` when `X-Cloud-Trace-Context` is present. Queue
publishers carry that trace context through Pub/Sub payloads so worker logs can
be correlated with the request that enqueued the job.

### Pub/Sub `ack_deadline_seconds = 600`

Big PPTX/PDF parses can take minutes. The push subscription is configured
to the maximum 10-minute deadline, and `ingest_job` is idempotent under
row lock to be safe.

### Docling base image

The parse image is built from the official Docling Serve CPU image. Tride layers
only its storage-aware `/parse` wrapper on top, so local and cloud parse
containers share the same Docling runtime without reinstalling CUDA-oriented
PyTorch packages.

## Production-readiness notes

- Browser sessions: HttpOnly cookie + JWT; project-membership scoping
  enforced by a single FastAPI dep (`require_project_member`).
- Worker `/_internal/jobs` requires Cloud Run IAM — Pub/Sub push uses an
  OIDC token signed for the worker SA.
- Worker concurrency = 1 limits parallel ingestion fan-out. In cloud, heavy
  Docling parse+chunk work runs in the dedicated `parse` service with a larger
  CPU/memory profile; lighter `embed_batch_job` and `summarize_job` work stays
  on the standard worker path.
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
│       ├── agents/            # multi-agent graph (planner → specialists → synthesizer)
│       │   ├── chat_tools.py  # tool handlers (search, list, read) reused by graph
│       │   ├── types.py       # AgentEvent — shared with chat_service
│       │   └── graph/         # LangGraph nodes + state + runner
│       ├── auth/              # cookie session + project-membership dep
│       ├── vectors/, filters/ # pgvector hybrid search + JSON filter compiler
│       └── schemas.py         # HTTP wire types
├── worker/                    # Local Redis-queue worker
│   └── src/worker/main.py
├── parse/                     # Dedicated Docling parse Cloud Run service
│   └── src/parse/main.py
├── cli/                       # Operator CLI (stub)
│   └── src/cli/main.py
└── web/                       # Vite + React UI (@tride/web)

python-packages/
└── engine/                    # Shared engine code (api + worker + parse + cli depend on it)
    ├── alembic/               # migrations
    └── src/engine/
        ├── config.py, db.py
        ├── models/            # ORM (one file per aggregate)
        ├── repositories/      # data-access layer (returns ORM)
        ├── dto/               # Pydantic data carriers between layers
        ├── services/          # IngestionService + SummarizationService
        ├── auth/              # passwords + JWT for browser sessions
        ├── ingestion/         # docling pipeline, remote parse client + queue handlers
        └── providers/, queues/, storage/             # swappable backends

packages/                      # JS/TS shared (stubs for now)
├── ui/  tsconfig/  eslint-config/

contracts/                     # OpenAPI contract (regenerated from FastAPI)
infra/terraform/               # GCP modules + dev/prod environments
docker-compose.yml             # local Postgres + Redis + parse
pyproject.toml                 # uv workspace root
package.json + pnpm-workspace.yaml + turbo.json
```
