# Contributing

Tride is a `uv` + `pnpm` monorepo. Use the root `Makefile` for normal
workflows; it loads `.env` and keeps local commands consistent.

## Local Setup

[Getting Started](apps/docs/content/docs/getting-started.mdx#run-locally) lists the requirements
and the installation. Run these in separate terminals while developing:

```bash
make dev
make worker
make web
make docs
```

`make seed-admin` creates a local admin for development and smoke tests. `make help` lists all
commands, and [docs/PORTS.md](docs/PORTS.md) lists all local ports.

## Repository Layout

```text
apps/api/       FastAPI HTTP app and MCP server
apps/web/       Vite React product UI
apps/docs/      Fumadocs documentation site
apps/site/      Landing page
apps/worker/    Worker for background jobs, outside Google Cloud
apps/parse/     Docling parse service wrapper
apps/cli/       Operator CLI stub

python-packages/engine/  Shared models, repositories, ingestion, providers,
                         storage, queues, auth, and migrations

infra/terraform/         GCP infrastructure
packages/                Shared JS workspace packages
```

`engine` holds code that two or more Python apps use. App-specific routers, services, UI and process
entry points stay inside their app. See [AGENTS.md](AGENTS.md) for the details.

## Checks

Before opening a pull request, run the checks that match the change:

```bash
make lint
make typecheck
make unit
```

Use `make smoke` when the change affects end-to-end API, ingestion, auth, or
chat behavior. It requires `make dev` and `make worker` to be running.

`make eval` checks the quality of chat answers with the questions in `tests/eval/questions.yaml`.
Adjust them to the documents in your project first. It uses model credits, so it is not a routine check.

## Pull Requests

Keep each pull request focused on one outcome. Use the
[pull request template](.github/pull_request_template.md):

- **Why**: explain the problem or need and why the change matters.
- **What**: describe the resulting behavior and key changes. Include screenshots
  and compatibility, migration, or rollout notes when relevant.
- **Test**: list checks actually run and their results, including manual
  verification. Explain anything not tested and why.

Scale the detail to the change. Documentation-only changes can describe link and
content review instead of application tests. Review the final diff before requesting
review, and never report an unrun check as passing.

## Commits and PR Titles

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)
for commit subjects and PR titles:

```text
<type>(<optional-scope>): <description>

fix(web): hide duplicate project action in empty state
feat(api): add search filters
docs: clarify local installation
```

Allowed types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`,
`build`, `ci`, `chore`, and `revert`. Use a lowercase scope when useful, such
as `web`, `api`, `engine`, `worker`, `parse`, `infra`, or `docs`. Describe
the change clearly in a non-empty, single-line subject without leading or
trailing whitespace.

An incompatible change uses `!` before the colon and a `BREAKING CHANGE:`
footer explaining the impact and migration. These markers document a breaking
change; they do not authorize one. Compatibility policy still applies.

CI validates PR titles on creation, edits, and code updates. Check one locally:

```bash
python3 scripts/check_pr_title.py "fix(web): hide duplicate project action"
```

Commit subjects follow the same convention, but CI does not rewrite or lint
historical commits. Prefer squash merging with the PR title as the final commit
subject. Repository merge settings and branch protections are configured
separately; adding these workflows does not enable them.

## Continuous Integration

GitHub Actions runs on PRs and pushes to `main`:

- **Python lint and unit tests**: Ruff lint/format checks and the complete unit suite.
- **Python database tests**: the tests in `tests/integration`, with a temporary PostgreSQL.
- **JavaScript typecheck and build**: workspace TypeScript checks and web/docs builds.
- **Conventional PR title**: title validation on PR events, including title edits.

CI uses Python 3.12, uv 0.14.0, Node 22, pnpm 12.30.1, and frozen lockfile installs.
It requires no application secrets or parse service.
Smoke tests and model evaluations remain separate because they need a live stack.
Web/docs lint scripts are currently placeholders and are not represented as a
passing frontend lint check.

To reproduce the Python check environment without installing the full parser:

```bash
uv sync --frozen --package api --group dev
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run --no-sync pytest tests/unit -q
```

The root development group includes Docling's chunking dependencies. Text-chunking
unit tests use a small in-memory tokenizer and do not download pretrained models.

## Dependency maintenance

The free `pnpm audit` and `uv audit` scanners run for pull requests,
pushes to `main`, every Monday, and manual workflow dispatches. Python auditing
covers every workspace and dependency group in `uv.lock` without installing the
parser or models. Dependabot checks npm/pnpm, uv, and GitHub Actions weekly; compatible
minor/patch updates are grouped and major updates remain separate for review.
These checks become active when their configuration reaches the default branch.

High and critical advisories fail the check. Low and moderate ones show a warning
and do not fail it. `uv audit` does not report severity, so
`scripts/check_audit_severity.py` looks it up in OSV. A Python advisory without a
known severity fails the check.

To reproduce the scans:

```bash
pnpm audit --audit-level low
uvx uv@0.14.0 audit --frozen --preview-features audit-command \
  --output-format json > /tmp/tride-python-audit.json
python3 scripts/check_audit_severity.py /tmp/tride-python-audit.json
```

Keep both lockfiles committed and use the repository's pinned pnpm version via
Corepack. pnpm enforces a 24-hour minimum release age, including frozen installs;
allow new releases to age instead of disabling the protection. The remaining transitive security override is documented in
[dependency maintenance](docs/DEPENDENCIES.md). Review and remove it when its
parent dependency supports the patched version.

Scanners detect published dependency advisories. They do not prove application
security or cover OS/container packages, external model images, or private code.

## Releases

Merging publishes nothing. A maintainer starts the **Release** workflow on GitHub (**Run workflow** under
**Actions**, **Release**) with a version and its notes.

1. Update an own Google Cloud project to the newest main with `git pull` and `make gcp`. It builds the images from the
   code. Run the diagnostics and try what changed.
2. If something is wrong, fix it on main and update again.
3. Publish the version, for example `0.3.0`. It builds the newest main, after its CI checks passed. Do not merge anything
   between the test and the release.

Raise the last number for fixes only (`0.2.1`) and the middle one for new features or tables
(`0.3.0`). The notes say what is new, what to do before the update, and if going back is possible.
A published version never changes. If a run fails, run it again with the same version.

The images are `ghcr.io/serhiinkh/tride/api`, `web`, `parse` and `postgres`, for Intel and AMD (`amd64`) and for
Apple chips (`arm64`). A version name covers both. Each image also has a tag for its source code: `make gcp` calculates
the same one and copies the `amd64` image, and the `arm64` image has the ending `-arm64`. Only the trial uses
`postgres`.

GitHub creates new packages as private. The workflow then stops before the release appears. Make the package public
once, in its package settings, and run the workflow again with the same version.

## Documentation

The Fumadocs site lives in `apps/docs`. Write MDX in `apps/docs/content/docs`;
folder `meta.json` files control navigation. Keep existing page URLs when moving
content. Architecture diagrams use Mermaid fences rendered to SVG during build.

When API routes or DTOs change, refresh the checked-in REST schema:

```bash
make export-openapi
```

Commit `apps/docs/public/openapi.json` with the API change. CI checks the snapshot
against the Python source. Docs builds use that local file and need no running
API or database. See [the docs app guide](apps/docs/README.md).

## Architecture

Read `AGENTS.md` before changing backend or frontend structure. It documents
the project boundaries, data model, ingestion flow, MCP conventions, and
testing commands used by both humans and agents.

## Secrets

Do not commit credentials or generated cloud state. Use `.env` locally and
Terraform variables or Secret Manager for cloud environments.
