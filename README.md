# Tride

**Tride is a shared context layer for teams and their AI agents.** It brings
documents, connected sources, and the history of what changed into one private
workspace that people and agents can search, cite, and keep up to date.

Answers cite their sources. Agents can suggest changes to existing documents,
and the history shows who changed what and when. Your team and its agents work
from the same knowledge instead of rediscovering it in separate tools.

Tride can run locally or in your own cloud environment, including a fully
private GCP deployment with Cloud Run, Cloud SQL, private storage, and optional
self-hosted open-source inference.

## What It Does

- **Knowledge workspace**: upload files, organize folders, or sync Google Drive
  folders into one searchable corpus.
- **Workspace dashboard**: inspect charts for file growth, chat
  activity, labels, file age, and assistant coverage.
- **Grounded chat**: ask questions against parsed documents, stream answers, and
  inspect numbered citations.
- **Search and corpus navigation**: combine hybrid chunk search with
  document-level search over filenames, summaries, labels, document kinds, and
  event dates.
- **Agent access**: connect MCP clients with scoped OAuth grants, progressive
  document discovery, and cited retrieval tools.
- **Thinking mode**: switch complex questions into an extended-reasoning mode
  when the active model provider supports it.
- **Suggested updates**: let agents propose changes, then review diffs before
  anything is applied.
- **Knowledge review**: run user-initiated reviews that find stale canonical
  docs and create Suggested Updates.
- **Private deployment**: run on a laptop with Docker, or deploy to your own
  GCP project with Cloud Run, Cloud SQL, GCS, Pub/Sub, IAP, and optional
  self-hosted open-source inference.
- **Model flexibility**: use Gemini, an external OpenAI-compatible provider, or
  private vLLM/embedding services inside your cloud project.

## Why Tride

Tride is built for team knowledge that changes while people and agents are
working. It is not just a chat box over uploaded files.

**Search that can narrow before it reads.** Tride indexes both chunks and
document-level metadata. Agents can first search the corpus by document title,
summary, label, document kind, source path, or event date, then open the most
relevant document card, then retrieve cited chunks. This helps questions like
"last meeting", "open design docs", or "what changed in the roadmap" land on
the right files before spending context on details.

**Progressive disclosure for agents.** MCP clients do not need to load the
whole workspace into context. They can start with a compact snapshot, browse the
file tree, inspect one document card, expand around a chunk, and only then ask
for deeper retrieval. The same pattern works for uploaded files and connected
sources such as Google Drive.

**Grounded answers with visible work.** Chat is a LangGraph workflow in
which the model chooses its own searches and reads within a fixed budget, then a
separate step writes the cited answer. The UI streams
tool calls, citations, and final text. Thinking mode can surface provider
reasoning for harder questions when supported, while standard mode stays fast
for everyday lookup.

**Reviewable knowledge maintenance.** Agents can suggest updates instead of
silently changing source material. Suggested Updates show a diff for human
review, and Knowledge Review can turn stale canonical notes into concrete update
proposals.

**Private inference path.** Tride can run with Gemini, any OpenAI-compatible
endpoint, or Tride-managed private inference in GCP. The private path runs vLLM
and embedding services behind Cloud Run IAM, keeps model traffic inside the
cloud project, stores model weights in GCS, and supports separate databases for
different embedding dimensions so provider switches do not require destructive
resets.

## Design Choices

### Agents get tools, not finished answers

Your agent already knows what it is working on, so Tride does not try to think for it.
It gives the agent search and reading tools and lets it decide what to look up. The
agent sees the original text and can judge it for itself. This works better than a fixed
search pipeline, especially with stronger models [[1]](#papers). For a quick question there is also a
`query` tool that returns a written answer.

### Search by meaning and by exact words

Every search runs twice. Vector search finds passages that mean the same thing in
different words. Keyword search (BM25) catches the names, codes, and terms that vector
search tends to miss. Tride then merges the two lists by rank, which usually beats
either search alone [[2]](#papers).

All of this runs inside PostgreSQL with pgvector and
[pg_textsearch](https://github.com/timescale/pg_textsearch), so there is no separate
search service to operate.

### Papers

1. [A-RAG: Scaling Agentic Retrieval-Augmented Generation via Hierarchical Retrieval Interfaces](https://arxiv.org/abs/2602.03442).
   Mingxuan Du et al., 2026.
2. [An Analysis of Fusion Functions for Hybrid Retrieval](https://arxiv.org/abs/2210.11934).
   Sebastian Bruch, Siyu Gai and Amir Ingber, 2022.

## Documentation

The full user and operator documentation lives in the Fumadocs docs app.

```bash
make docs
```

Open [http://localhost:15174](http://localhost:15174) locally.

Key docs:

- [Getting Started](apps/docs/content/docs/getting-started.mdx)
- [Local Development](apps/docs/content/docs/operations/local.mdx)
- [Environment Configuration](apps/docs/content/docs/operations/environment.mdx)
- [Google Drive](apps/docs/content/docs/workspace/google-drive.mdx)
- [Suggested Updates](apps/docs/content/docs/workspace/suggested-updates.mdx)
- [MCP](apps/docs/content/docs/agents/mcp.mdx)
- [MCP Tools](apps/docs/content/docs/agents/tools.mdx)
- [Canonical Context](apps/docs/content/docs/knowledge/canonical-context.mdx)
- [Model Providers](apps/docs/content/docs/operations/model-providers.mdx)
- [Optional AI Gateway](apps/docs/content/docs/operations/ai-gateway.mdx)
- [Built-in Model Usage](apps/docs/content/docs/operations/model-usage.mdx)
- [Cloud Deployment](apps/docs/content/docs/operations/cloud.mdx)
- [Runtime Architecture](apps/docs/content/docs/operations/runtime.mdx)

Engineering rules for agents live in [AGENTS.md](AGENTS.md).

## Local Quickstart

Requires Docker, Python 3.12+, [`uv` 0.14.0+](https://docs.astral.sh/uv/),
Node 22.19+ (22 LTS is used in CI), and pnpm 12.30.1 via Corepack.

```bash
cp .env.example .env
make install
```

For the default Gemini model path, add `GEMINI_API_KEY` to `.env`. For other
providers, see [Model Providers](apps/docs/content/docs/operations/model-providers.mdx).

Run the app in separate terminals:

```bash
make dev
make worker
make web
```

Open [http://localhost:15173](http://localhost:15173), create a project, add
documents, wait for ingestion to complete, and ask a question in chat.

On a fresh database, the first user you register in the browser becomes the
admin. `make seed-admin` is available as a local automation shortcut for smoke
tests and repeatable dev environments.

## Common Commands

```bash
make up              # Postgres + Redis + parse service
make dev             # FastAPI API on :18000
make worker          # Local Redis worker
make web             # Vite web app on :15173
make docs            # Fumadocs docs on :15174
make unit            # Unit tests
make smoke           # End-to-end smoke tests against a running stack
make eval            # Agent eval suite against a representative corpus
make typecheck       # Typecheck JS workspaces
make lint            # Python lint and format check
make install-gcp     # Install dependencies and configure GCP deployment inputs
make deploy          # Build and deploy api + web + parse images
make deploy-inference  # Build and deploy private inference image
make deploy-embed    # Build and deploy private embedding image
make apply-infra     # Apply Terraform infrastructure changes
```

See [docs/PORTS.md](docs/PORTS.md) for the local port map.

## Repo Map

```text
apps/api/       FastAPI HTTP app and MCP server
apps/web/       Vite React product UI
apps/docs/      Fumadocs documentation site
apps/worker/    Local Redis queue worker
apps/parse/     Docling parse service wrapper
apps/cli/       Operator CLI stub

python-packages/engine/  Shared models, repositories, ingestion, providers,
                         storage, queues, auth, and migrations

infra/terraform/         GCP infrastructure
packages/                Shared JS workspace packages
```

For implementation conventions, architecture boundaries, and agent workflow
rules, read [AGENTS.md](AGENTS.md) before editing.

## Contributing and Security

- [Contributing](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [License](LICENSE)
