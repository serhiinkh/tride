# Contributing

Tride is a `uv` + `pnpm` monorepo. Use the root `Makefile` for normal
workflows; it loads `.env` and keeps local commands consistent.

## Local Setup

```bash
make install
cp .env.example .env
make up
make migrate
make dev
```

Run these in separate terminals while developing:

```bash
make worker
make web
make docs
```

## Checks

Before opening a pull request, run the checks that match the change:

```bash
make lint
make typecheck
make unit
```

Use `make smoke` when the change affects end-to-end API, ingestion, auth, or
chat behavior. It requires `make dev` and `make worker` to be running.

## Architecture

Read `AGENTS.md` before changing backend or frontend structure. It documents
the project boundaries, data model, ingestion flow, MCP conventions, and
testing commands used by both humans and agents.

## Secrets

Do not commit credentials or generated cloud state. Use `.env` locally and
Terraform variables or Secret Manager for cloud environments.
