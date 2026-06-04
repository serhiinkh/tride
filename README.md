# Tride

Tride is a private project knowledge workspace for teams and AI agents. Add
project documents, connect source folders, ask grounded questions, and let
agents propose reviewable updates without giving them uncontrolled write access.

The core idea is simple: keep project knowledge persistent, cited, and scoped to
one project boundary so people and coding agents can use the same source of
truth.

## What It Does

- **Project knowledge**: upload files, organize folders, or sync Google Drive
  folders into one project corpus.
- **Grounded chat**: ask questions against parsed documents and inspect numbered
  citations.
- **Agent access**: connect MCP clients with project-scoped OAuth grants.
- **Suggested updates**: let agents propose changes, then review diffs before
  anything is applied.
- **Local or cloud**: run on a laptop with Docker, or deploy to GCP with Cloud
  Run, Cloud SQL, GCS, Pub/Sub, and IAP.

## Documentation

The full user and operator documentation lives in the Nextra docs app.

```bash
make docs
```

Open [http://localhost:15174](http://localhost:15174) locally.

Key docs:

- [Getting Started](apps/docs/content/getting-started.mdx)
- [Local Development](apps/docs/content/operations/local.mdx)
- [Environment Configuration](apps/docs/content/operations/environment.mdx)
- [Google Drive](apps/docs/content/workspace/google-drive.mdx)
- [MCP](apps/docs/content/agents/mcp.mdx)
- [MCP Tools](apps/docs/content/agents/tools.mdx)
- [Model Providers](apps/docs/content/operations/model-providers.mdx)
- [Cloud Deployment](apps/docs/content/operations/cloud.mdx)
- [Runtime Architecture](apps/docs/content/operations/runtime.mdx)

Project-specific engineering rules for agents live in [AGENTS.md](AGENTS.md).

## Local Quickstart

Requires Docker, Python 3.12+, [`uv`](https://docs.astral.sh/uv/), Node 20+,
and `pnpm`.

```bash
cp .env.example .env
make install
make migrate
```

Run the app in separate terminals:

```bash
make dev
make worker
make web
```

Then seed or register the first admin user:

```bash
make seed-admin
```

Open [http://localhost:15173](http://localhost:15173), create a project, add
documents, wait for ingestion to complete, and ask a question in chat.

## Common Commands

```bash
make up              # Postgres + Redis + parse service
make dev             # FastAPI API on :18000
make worker          # Local Redis worker
make web             # Vite web app on :15173
make docs            # Nextra docs on :15174
make smoke           # End-to-end smoke tests against a running stack
make typecheck       # Typecheck JS workspaces
make lint            # Python lint and format check
make deploy          # Build and deploy api + web + parse images
make apply-infra     # Apply Terraform infrastructure changes
```

See [docs/PORTS.md](docs/PORTS.md) for the local port map.

## Repo Map

```text
apps/api/       FastAPI HTTP app and MCP server
apps/web/       Vite React product UI
apps/docs/      Nextra documentation site
apps/worker/    Local Redis queue worker
apps/parse/     Docling parse service wrapper
apps/cli/       Operator CLI stub

python-packages/engine/  Shared models, repositories, ingestion, providers,
                         storage, queues, auth, and migrations

infra/terraform/         GCP infrastructure
contracts/               Generated API contract
packages/                Shared JS workspace packages
```

For implementation conventions, architecture boundaries, and agent workflow
rules, read [AGENTS.md](AGENTS.md) before editing.
