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

- **One place for team knowledge.** Upload files or sync Google Drive folders, and
  search them together.
- **Answers you can check.** Chat reads your documents and links its answers to the
  text it used.
- **Works with your agents.** Codex, Claude, and other MCP clients can search and read
  the same project, with only the access you give them.
- **Changes stay visible.** Agents and chat can suggest edits as diffs for your team to
  apply or dismiss, and the history shows who changed what.
- **Finds outdated notes.** A knowledge review points out documents that no longer
  match the project and suggests updates.
- **Runs where you want.** Use your laptop or your own Google Cloud project, with
  Gemini, an OpenAI-compatible provider, or self-hosted models.

## Design Choices

### Agents get tools, not finished answers

Your agent already knows what it is working on, so Tride does not try to think for it.
It gives the agent search and reading tools and lets it decide what to look up. The
agent sees the original text and can judge it for itself. This works better than a fixed
search pipeline, especially with stronger models [[1]](#papers). For a quick question there is also a
`query` tool that returns a written answer.

### Answers you can check

Answers link to the text they use, so you can open the original and judge for
yourself. This matters most when an answer combines several documents, because that is
where language models most often leave out a source [[2]](#papers). Tride asks the model
to cite each fact separately, even when several come from the same file.

### Documents keep their structure

Before a document can be searched, it has to be split into smaller pieces. Cutting every
file into equal parts is simple, but it separates text from its heading and numbers from
their column names. No single way of splitting suits every document [[3]](#papers), so
Tride follows the structure each file already has. Text stays with its headings, and
tables are split between rows, with the column names repeated in every piece.

PDF, Office, and image files are read with [Docling](https://github.com/docling-project/docling),
which runs as part of Tride, so parsing does not send your files to an outside service.

### Search by meaning and by exact words

Every search runs twice. Vector search finds text that means the same thing in
different words. Keyword search (BM25) catches the names, codes, and terms that vector
search tends to miss. Tride then merges the two lists by rank, which usually beats
either search alone [[4]](#papers).

All of this runs inside PostgreSQL with pgvector and
[pg_textsearch](https://github.com/timescale/pg_textsearch), so there is no separate
search service to operate.

### No knowledge graph for now

Some tools turn your documents into a graph of people, systems, and the links between
them. Tride keeps the original text and lets the agent follow those links by searching
again. An agent with good search tools can match or beat graph-based methods
[[1]](#papers), and there is no second copy of your knowledge to keep up to date.

A small test compared the same agent with and without a graph, using five questions about
one made-up team chat. It answered all five correctly both times, and building the graph
took extra model calls for every part of the chat. The test was too small to show how a
graph would do on larger collections.

Team chats may become a source in Tride, and graphs are worth another look then. Chats
spread knowledge over many short messages, so the links between people, projects, and
decisions may matter more there.

### Papers

1. [A-RAG: Scaling Agentic Retrieval-Augmented Generation via Hierarchical Retrieval Interfaces](https://arxiv.org/abs/2602.03442).
   Mingxuan Du et al., 2026.
2. [Citation Failure: Definition, Analysis and Efficient Mitigation](https://aclanthology.org/2026.tacl-1.66/).
   Buchmann and Gurevych, TACL 2026.
3. [Adaptive Chunking: Optimizing Chunking-Method Selection for RAG](https://arxiv.org/abs/2603.25333).
   Paulo Roberto de Moura Júnior et al., LREC 2026.
4. [An Analysis of Fusion Functions for Hybrid Retrieval](https://arxiv.org/abs/2210.11934).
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
