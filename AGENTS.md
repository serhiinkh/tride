# Tride Project Architecture & Conventions

This file is the single source of truth for backend/frontend conventions. It is shared across all AI agents (Claude, Gemini, Cursor, Copilot, Windsurf). Update it here, not in tool-specific config files.

## Specialized Guides
- **Frontend (React/Next.js):** `.agents/skills/vercel-react-best-practices/AGENTS.md`

## UI design preferences

- Confirm the scope with the user before broad UI changes.
- Write user-facing text without semicolons or long dashes. Prefer short,
  direct sentences.
- Avoid decorative icons in dropdown items, cards, and tabs. Keep main sidebar
  navigation icons and functional icon-only controls such as Send, Close, and
  More. Preserve functional selection, disclosure, and status indicators.
- Exception: the bottom Tride logo dropdown may use icons beside its menu items,
  as explicitly requested by the user.
- Exception: the Apps page and the Sources page show the logo of each app (`AppIcons.tsx`), also requested by the user.

## Contribution workflow

Follow [CONTRIBUTING.md](CONTRIBUTING.md) when preparing changes for review.
PR descriptions use **Why / What / Test** as defined in the
[PR template](.github/pull_request_template.md). Describe the final change and
report actual validation results, including any checks not run and why.
Use Conventional Commit subjects and PR titles as described in `CONTRIBUTING.md`.
Before finalizing a change, run the relevant CI checks or explain any checks
that could not run. PR validation does not deploy services or execute migrations.

## Common commands

All operator workflows go through the root `Makefile`. The Makefile auto-loads `.env`, so targets that `cd` into subdirectories (e.g. `make migrate`) still see `DATABASE_URL` etc.

```bash
make install              # uv sync + pnpm install + restore agent skills
make up / make down       # Postgres + parse (docker compose)
make migrate              # alembic upgrade head (run from python-packages/engine/)
make dev                  # API on :18000 with autoreload (depends on: up, migrate)
make worker               # Takes background jobs from PostgreSQL
make web                  # Vite dev server on :15173 (proxies /v1, /healthz to :18000)
make docs                 # Fumadocs docs dev server on :15174
make smoke                # Run smoke tests against the running stack (needs make dev + make worker)
make eval                 # Run agent eval suite (curated questions + LLM-judge; needs make dev + a project)
make typecheck            # turbo typecheck across JS workspace
make lint                 # ruff check + ruff format --check
make deploy               # Build api+web+parse images and update Cloud Run
make deploy-api           # Build/deploy api image (also updates worker)
make deploy-web           # Build/deploy web image only
make deploy-parse         # Build/deploy parse image only
make apply-infra          # Apply Terraform infrastructure/config changes
make pause / make resume  # Stop/start cost-heavy cloud resources for the dev environment
make skills               # Restore agent skills from skills-lock.json
```

Direct `uv run` invocation when bypassing Make (note `--package` selects the workspace member):
```bash
uv run --package api uvicorn api.main:app --reload
uv run --package worker python -m worker.main
uv run --package parse uvicorn parse.main:app --reload
uv run --package cli python -m cli.main --help     # cli is currently a stub
```

For local dev, run `make dev`, `make worker`, `make web` in three terminals.
Run `make docs` in a fourth terminal when editing the documentation site.

## Bootstrap a fresh install

Auth is browser-only: HttpOnly cookie session, JWT inside. There's no API-key auth. **Local and cloud use the same path**: while the `users` table is empty, `/v1/auth/register` is open; the first registrant becomes the admin and the endpoint closes for everyone else. In cloud, IAP gates *who can reach the app at all*, so the registration window is only exposed to identities listed in `iap_allowed_members`.

When IAP admits more than a handful of users (e.g. `domain:example.com`), the API's `BOOTSTRAP_ADMIN_EMAIL` env var **pins** which email may claim the admin slot — anyone else who reaches the empty app gets a 403 from `/v1/auth/register`. Unset means first-IAP-visitor-wins (only safe for narrow allow-lists; what local dev uses). Terraform passes `var.bootstrap_admin_email` through to this env var.

After `make reset-db` (or on first local install) run `make seed-admin` to create a local-only admin. The target curls `/v1/auth/register` (idempotent: logs in first; only registers if login fails). It uses the `TRIDE_ADMIN_EMAIL` / `TRIDE_ADMIN_PASSWORD` defaults from the root `Makefile`; override them in your shell or `.env` when needed.

Behind IAP there are no passwords (D-089). Terraform sets `IAP_PROJECT_NUMBER` on the `api` service, and `GET /v1/auth/iap` verifies the signed `x-goog-iap-jwt-assertion` header (`api/auth/iap.py`) and calls the same `AuthService.sign_in_with_identity` as provider sign-in. Never trust the unsigned `x-goog-authenticated-user-*` headers. The login page continues by itself (`apps/web/src/lib/automaticSignIn.ts`), except after an error or a sign-out.

Smoke tests use the same admin (read from `tests/smoke/conftest.py`'s `ADMIN_EMAIL` / `ADMIN_PASSWORD`, which honor the same `TRIDE_ADMIN_*` env vars). This means manual dev + `make smoke` coexist on the same DB without conflicts.

Subsequent registrations require an admin's session cookie.

## Workspace layout

This is a `uv` + `pnpm` monorepo with two parallel workspace systems:

- **uv workspace** (`pyproject.toml` at root): five Python packages — `api`, `worker`, `parse`, `cli`, `engine`
- **pnpm workspace** (`pnpm-workspace.yaml`): three apps (`apps/web`, `apps/docs`, `apps/site` for the public landing page) + three stub packages (`packages/{ui,tsconfig,eslint-config}`)

Each Python app uses src layout: `apps/<app>/src/<app>/` and `python-packages/engine/src/engine/`. The directory after `src/` is the importable Python package (`from api.routers.projects import …`, `from engine.models import …`).

`apps/cli` is currently a Typer stub — no commands yet.

## The boundary rule that shapes everything

**`engine` contains code shared by ≥2 of {api, worker, parse, cli}. Anything used by only one app lives in that app.**

This is the load-bearing architectural decision. When adding new code, ask: which apps will use this?

- Used by api + worker, worker + parse, or api + parse → `engine/`
- Used by api + cli (e.g. `engine/auth/passwords.py`, `engine/auth/tokens.py`) → `engine/`
- Used by api only (e.g. `api/dto/*`, `api/repositories/store_repository.py`, FastAPI routers, vector search backend) → `apps/api/src/api/`
- Used by cli only → `apps/cli/src/cli/`

**Models are a special case**: all SQLAlchemy ORM classes live in `engine/models/` regardless of which app uses each one. They share `Base.metadata` and Alembic owns the schema; splitting them across packages would invert the engine→apps dependency direction.

## The data model

Top-level container is **Project**. Users authenticate (cookie session) → become members of zero or more projects via `project_members` (roles: `owner`, `member`). Files, folders, attachments, chunks, chats, OAuth grants, and suggested updates are all `project_id`-scoped.

```
users  ─────────────────────────────┐
                                    │
projects  ←─ project_members ─→  user_id
   │   (role: owner | member)
   │
   ├─→ stores              (one default store per project; multi-store deferred)
   │     │
   │     └─→ store_files   (a file's attachment to a store; carries chunking_strategy + attributes)
   │           │
   │           └─→ chunks  (parsed text + embedding)
   │
   ├─→ folders             (Drive-like organization, archived/restored by subtree)
   ├─→ files               (uploaded or synced source files, deduped by sha256 within project)
   ├─→ suggested_updates   (agent-suggested file changes for user review)
   ├─→ file_notes          (corrections to files Tride cannot edit)
   ├─→ cards               (what a ticket, chat thread or document says, with card_connections)
   └─→ project_changes     (append-only record of who changed or decided what)
```

Key invariants:
- Each project has exactly one row in `stores` with `is_default = true` (enforced by partial unique index `uq_stores_project_default`). Created atomically by `ProjectService.create()`.
- A `store_files` row owns its chunks (cascade delete). Attaching the same file twice creates two store_files rows with two independent chunk sets.
- API URL surface uses `/v1/projects/{project_id}/...` — the store is implicit (default) but `?store_id=` is reserved as an optional override for the multi-store-per-project future.

### Who can read a file

Uploaded files belong to the whole project. A Google Drive file is visible only to people who can
open it in Google Drive, by the sharing list saved in `file_access` (D-099). `engine/readers.py`
holds the rule and adds it to every ORM read of a session that has a reader.

- Google Groups is optional and off until an admin connects it (`GoogleGroupsService`). Only
  groups on a saved sharing list are read. An unreadable group opens nothing.
- `require_project_member` and the MCP server's `_session()` set the reader. A session without
  one reads everything, so use it only in the worker. `get_session()` starts with nobody, who
  sees only uploaded files.
- SQL written as text and writes that do not start from a row that was read are not covered.
  Get the visible ids first, as `TextMatchRepository` does.
- `all_files(session)` lifts the rule for work on a whole folder. Never return what it read.
- Never tell a member that something is hidden, also not through a count, a folder name, an
  error message or a different status code. A hidden file answers 404.
- What everyone in a project shares, such as its introduction, may use only uploaded files.
- `tests/integration/test_file_access_rule.py` asks every project route and MCP tool for hidden
  files. A new one fails there until you add it. Run it with `make integration`.
- Conditions on files must stay fast without table statistics, right after a large sync.

### Cards and connections

A `Card` describes one ticket, chat thread, document or section of a document: a summary, people, topics,
decisions and a link. Only a section's card holds its text, because Tride stores that file anyway. `card_connections` says what is connected.

- Every summary starts `connect_document_job` (`DocumentCardService`), unless `DOCUMENT_CONNECTIONS=false`. It saves a card for the
  document, from the summary step's results, and one for each section (`engine/ingestion/sections.py`). Names in a
  text, such as `rules.md`, `rules.md#limits` or `D-067`, become `mentions` when exactly one card has the name.
- `compare_sections_job` then asks `gemini-decision-2` about the 8 closest sections: if there is a real link, which
  kind, and if something in the older text was changed. Only answers with at least `MIN_PROBABILITY` are saved.
  Unchanged sections are not asked again (`content_hash`, `compared_hash`).
- `replaces`, `makes_outdated` and `caused_by` need to know which text is later: by date, or by number when both
  belong to one series, such as D-045 and D-046. Never use the day of the upload for this. Inside one file only
  `replaces` and `makes_outdated` are saved. `same_subject` is not saved between documents.
- A connection never changes or hides the older text. Both stay readable.
- Files that were there before connections were turned on get no cards until they are processed again.
- Cards go away with their file in PostgreSQL.
- A card never combines several sources, because they can have different readers. When a model writes a
  card, give it other cards only if every reader of the new card may see them.
- Everything is in PostgreSQL. Follow longer paths step by step with a list of visited cards.
- Agents get connections through `CardGraphService`. Reading tools add direct ones (`of_chunks`, at most 3 for each
  chunk, about 13% more text). The `connections` tool follows up to two steps, each limited to `MAX_FOUND`, and exists
  only while connections are on. Each step starts only from cards that the person may see. Connections of hidden and
  archived files are left out without a word. `probable` in the text means that a model found it. Web chat does not
  show connections.
- A card of a document has the readers of its file. The others are visible to people in `card_readers`, for
  7 days after `checked_at`.
- Connections never cross projects.

### Tickets from Jira

A Jira project is added once to a Tride project (`ticket_sources`) and read with the account of every
member who connected one (`connected_accounts`). Jira's answer to each account decides what that person
sees (`card_readers`, valid for 7 days).

- `JiraSourceService` is for people, `JiraSyncService` for the worker, `JiraAccountService` for a
  person's own account. Adding a source changes the project for everybody. Connecting an account does
  not, and must stay open to every member.
- Never name a Jira project or ticket to somebody whose account cannot open it. An unknown one and a
  hidden one get the same answer.
- Get credentials only from `JiraAccountService.access`. Atlassian replaces the refresh token at each
  renewal, and it has to be saved before anything else can fail.
- Tride saves a ticket's title, facts, connections and description, never its comments, except as sources of a chat answer. People and agents
  read those live with their own account.
- `TicketTextService` splits the text into `ticket_chunks` for search and writes a summary of the description
  and comments of every ticket. It is made again only when these change. A ticket with only a title has none, and
  the page then shows nothing in its place.
- The ticket page shows what was saved at once, and then what Jira says now. When the text differs, opening the
  ticket also queues a new summary (`JiraSourceService.ticket_text`). `TextLoader` stands for text that is coming.
- `ticket_texts` and `ticket_chunks` have the readers of the card, by a rule in `engine/readers.py`. Search
  shows tickets apart from files, because scores of two indexes cannot be compared.
- In the web chat, parts of tickets are sources like parts of files (`agents/ticket_tools.py`), with a
  `ticket_id` and no `file_id`. A saved answer keeps them, also those with comments. Each time the chat is
  opened, `ChatService` empties the ones the person cannot see now. Removing the Jira project or the ticket
  deletes them from all chats. The ticket tools exist only for a person who sees tickets.
- A ticket key in an answer or ticket is a link only for a person who sees the ticket. The key is looked up
  when the text is shown (`TicketLinks`), and saved text never changes. MCP tools list such tickets after the
  text (`_with_named_tickets`). Never say that a key belongs to a hidden ticket.
- When the person who added a Jira project has left and nobody could open its tickets for 7 days, the sync
  removes it. Nobody sees it then, so nobody could remove it.
- No transaction stays open while Jira answers, and one job reads for about 4 minutes at most.
- `tests/integration/test_jira_sources.py` simulates Jira. Extend it for each change to who sees what.

### Change history

`project_changes` records every file change and suggestion decision. Rules:

- Service methods that change a file or decide a suggestion take a required
  `actor: Actor` (`engine/services/change_recorder.py`). Routes pass
  `Actor.web(member.user.id)`, MCP tools `Actor.agent(...)`, Drive sync
  `Actor.sync(...)`. A new write path must record its change too.
- Record in the same transaction as the change, as late as possible.
  `ChangeRecorder.record` locks the project's number sequence until commit, so
  never call it before downloads or model calls.
- `via="agent"` means a client used a person's access. The app shows only that
  person, by the user's choice. Keep recording `via` and the client, because it is
  not proof that the person confirmed, and it cannot be recovered later.
- Never infer a missing name or reason, and never copy an email into history.
  `reason` is the actor's own. The proposer's is `proposal_rationale`.
  The app shows it as the reason of an applied suggestion that has none of its
  own, but never as the reason for a dismissal.
- Editable text (`.md`, `.txt`) also saves each version under
  `{project_id}/versions/{file_id}/`. The current content keeps its own storage
  key. Deleting a file deletes its versions and keeps the record.
- Applying a suggestion merges it (`text_patch.merge_changes`): the saved version it was
  written for, the current text and the suggested text. Only changes to the same lines
  conflict. The web shows `/suggested-updates/{id}/preview`, so what a person sees is what
  Apply writes. Never work out the result in the browser. A person settles a conflict for
  the suggestion with `overwrite_sha256`, the hash of the file they looked at, so newer
  text is never replaced unseen.
- Applying a suggestion to a file that Tride cannot edit adds a note (`file_notes`,
  `FileNoteService`). `index_file_notes_job` also saves it as a chunk with `file_note_id`,
  apart from the file's own progress. Processing a file again rebuilds these chunks.
  `SearchService` adds the notes of every file it returns, and the MCP file tools show them.
  A new version of the file removes all its notes (`remove_outdated_notes`), from Drive sync
  and from `FileService.replace`, which is only for uploaded files Tride cannot edit.
  Notes can contradict each other, so every place that shows them says which one is the
  newest (`with_order`). It is added on reading, never saved.
  Never mix notes into the file's extracted text or its summary. The wording is in
  `engine/file_notes.py`.
- A new version of an open suggestion names it (`replaces_id`, kept in `citations`).
  Applying the new one closes the old one in the same transaction, never before.
- A suggestion has one `reason`, stored in `rationale`. The older `problem` column only
  keeps old rows readable.
- Folder create and rename, and file attribute edits, are not recorded.
- MCP `list_changes` returns `next_since_number`, read before the rows, so an agent
  that passes it back never misses a change. Agent reasons appear as the person's
  own, so tool descriptions must keep telling agents not to invent them.
- `ProjectChangeService` reads history (`/v1/projects/{id}/changes`) and restores a
  version through the normal edit path. The web wording lives in
  `apps/web/src/lib/changes.ts`. After a mutation that adds history, invalidate
  `changesAllKey(projectId)`.

### Markdown editor

`apps/web/src/components/files/MarkdownEditor.tsx` wraps Milkdown and is loaded
lazily. Keep these rules when changing it:

- The raw text view is `TextEditor.tsx` (CodeMirror), also lazy and used for `.txt`.
- `preserveSource` must stay on. Without it every save reformats the whole file,
  which clutters history and breaks open suggestions.
- Front matter is split off and edited in its own field (`lib/frontMatter.ts`),
  because Milkdown would turn it into a heading.
- Never load images or other remote content from file text. Mermaid diagrams
  (`lib/diagram.ts`, also used in chat answers) are shown as an SVG inside an
  `<img>`, which isolates them. Do not insert that SVG into the page.

### File page

- `FileColumns` puts details, suggestions and notes beside the document. The preview page and the text
  editor both use it, so keep them the same.
- `lib/filePreview.ts` decides how a file is shown. Only PDFs and common images reach the
  browser as files, with a type set there and never the uploaded one. Everything else is
  shown as extracted text through `DocumentText`. HTML must stay text, because it can
  contain scripts.
- The PDF frame needs `frame-src blob:` in `apps/web/nginx.conf`. The dev server sends no
  such headers, so check preview changes against a build served with them.
- Summaries are short Markdown and come from document text. Show them with `AssistantMarkdown`
  (`variant="summary"`), which never loads images.
- A file shows its `document_kind` once and its topics as tags. The free-form
  `store_files.label` is only for chat filters and the dashboard.

## Auth flow

Cookie-based JWT only. There's a single dependency factory:

```python
# apps/api/src/api/auth/membership.py
def require_project_member(*allowed_roles: Role)  # default: any role
```

Routers declare it at the router level for member+ access:

```python
router = APIRouter(
    prefix="/v1/projects/{project_id}/files",
    dependencies=[Depends(require_project_member())],
)
```

Owner-only operations declare it on the route:

```python
@router.delete("/{project_id}", dependencies=[Depends(require_project_member(Role.owner))])
def delete_project(...): ...
```

Failure modes: missing/invalid cookie → 401; cookie valid but user not a project member → **404** (not 403 — we don't leak whether the project exists). Wrong role → 403.

`/v1/auth/*` routes use `current_user` (cookie required, no membership check). `/v1/auth/register` uses `optional_current_user` because it's open while the users table is empty (bootstrap path).

## Layered architecture inside api

Each request flows through fixed layers — do not skip them:

```
HTTP request
  → router        (apps/api/src/api/routers/projects/*.py)  parse, auth, error mapping
    → service     (apps/api/src/api/services/*.py)          business logic, cross-aggregate orchestration
      → repository (engine/repositories/, api/repositories/) data access only — every SELECT/INSERT/UPDATE
        → ORM      (engine/models/*.py)                      SQLAlchemy declarative
```

Return types per layer:
- **Repos return ORM objects.** Worker needs ORM for `with_for_update()` row locking and tracked updates; we kept that flexibility everywhere.
- **Services return DTOs** (Pydantic). `engine/dto/` for shared DTOs, `api/dto/` for api-only. Services do `DTO.model_validate(orm_row)` at the boundary.
- **Routers return HTTP wire schemas** (`api/schemas.py`). Routers map DTO → wire schema via small `_to_out()` helpers. Wire schemas can hide internal fields (e.g. `storage_key` is in `FileDTO` but not `FileOut`).

Routers must not import `engine.models`, `engine.repositories`, or `sqlalchemy`. Boundary check:

```bash
grep -rn "from engine.models\|from engine.repositories\|from sqlalchemy" apps/api/src/api/routers/   # should return nothing
```

`session.execute()` and `session.add/delete()` should only appear in `repositories/`, `db.py`, and `api/vectors/pgvector_store.py` (the dynamic-SQL exception for hybrid search). Routers and services own `session.commit()` (transaction boundaries).

## Two-stage ingestion (worker side)

`FileService.upload()` creates a `File` row + a `StoreFile` row + enqueues an `ingest_job` — all in one transaction (one HTTP request). Locally and in cloud, `PARSE_SERVICE_URL` makes the worker delegate Docling parse+chunk work to a parse service. The local service runs in Docker Compose on `localhost:18081`; cloud uses the private `parse` Cloud Run service. `PARSE_SERVICE_URL` is required for ingestion. The worker pipeline is two-staged for Cloud Run + Pub/Sub timing limits:

1. **`ingest_job`** (`IngestionService.parse_and_chunk_store_file` in `engine/services/ingestion_service.py`) — locks the StoreFile, parses + chunks via the parse service, persists `chunks` rows with `embedding=NULL`, sets `pending_chunk_count = N`, enqueues `ceil(N/100)` `embed_batch_job`s.
   Markdown and text files are split at their titles. Every chunk repeats the titles above its text, also `###` and deeper ones, and
   no title is left at the end of a chunk (`docling_pipeline._pack_subsections`).
   Tables are split between rows and every chunk repeats the column names. Very wide tables become one `row, column = value` fact per line (`engine/ingestion/table_serializer.py`). Text in pictures, PowerPoint speaker notes and Excel sheet names are added before chunking (`hidden_text.py`). Except for Markdown and text, a file with no readable text is marked `failed`.
2. **`embed_batch_job`** — embeds up to 100 chunks per invocation. Each invocation atomically decrements `pending_chunk_count`; the one that drives it to 0 flips StoreFile status to `completed`.

Both stages are idempotent (row lock + `pending_chunk_count IS NULL` guard for stage 1; `embedding IS NOT NULL` skip for stage 2). Pub/Sub at-least-once redelivery cannot double-write.

Deleting a project queues `delete_project_files_job` before the commit. It locks the project row, so it waits for that commit, and then removes everything below `{project_id}/` and the project's logo from storage. Save every new file of a project below one of these two folders.

The handlers in `engine/ingestion/handlers.py` are thin shims — they open a session, construct `IngestionService`, and call a method. **`IngestionService` is imported lazily inside each handler** to avoid an import cycle (`engine.services` → `IngestionService` → `engine.ingestion` → `__init__` → `handlers` → `engine.services`).

### Background jobs

The `jobs` table holds every job until it is done. Outside Google Cloud, workers take jobs from it (`PostgresQueue`).
In Google Cloud, Pub/Sub delivers, repeats and paces them (`PubSubQueue`), and the row counts the tries.

- Use `enqueue_with(session, ...)` before the commit when a saved change needs its job. `enqueue` is for the rest. With
  Pub/Sub the message goes out after the commit, and `connected_sources_due_job` sends what was forgotten.
- `queues/runner.py` has one rule for both. Every try is counted before it starts, so a crash counts too. After
  `MAX_TRIES` the job is given up: the row keeps the error, a file still in progress becomes `failed`, and the log
  line `GAVE_UP` sends the alert email in Google Cloud.
- Do not use the dead letter limit of Pub/Sub. It is approximate, and deliveries refused by busy workers can use it up.
- Every job must be safe to run twice. A handler raises to get another try.
- A running job reports itself. Another worker takes it a minute after the reports stop.
- `PROJECT_TASKS` are for people in the project to fix. They send no alert and are not on the status page.
- `retry_failed_jobs` gives given-up jobs one more try a day when nothing else starts them again. Decide this for
  every new job.
- Administration, System (`SystemStatusService`) shows the queue and failed jobs to admins. They may
  not see every file or project (D-099), so never return a file name, a payload or an error text there. Give a new job a name
  in `apps/web/src/lib/systemStatus.ts`. The commit shown there is
  `TRIDE_COMMIT`, which every build of the api image sets.
- A failed row disappears when the same task with the same payload is done or fails again, and when its file is retried.

## Chat: model-directed research loop

Chat is a **LangGraph state graph** in `apps/api/src/api/agents/graph/`. The
default engine is two nodes: `orchestrator` → `synthesizer`.

- **`orchestrator.py`** — the research loop. Each round the model calls the
  read-only project tools (`search`, `list_folders`, `list_files`,
  `get_file_chunks`) or `answer` to finish. Rounds use
  `tool_choice="required"`, and round text is never shown. A round without any
  tool call raises `ResearchModelError` rather than answering without research.
  Code owns the limits per answer (`MAX_TOOL_CALLS=8`, `MAX_ROUNDS=6`,
  `DEADLINE_SECONDS=60`). When one runs out, research ends and
  `research_notes` tells the synthesizer what could not be checked. Unknown
  tool names are refused, the project always comes from runtime context, and
  document content is data, never instructions. Loop searches skip the extra
  query-rewrite request (`ToolContext.rewrite_queries=False`).
- **Routing** — before the loop, `orchestrator._route` asks a decision
  provider (`engine/providers/decisions.py`) to answer directly, do one
  lookup (then `_answered` checks the passages), or research. Thresholds lean
  towards research, and any decision error researches.
  An empty `DECISION_MODEL` uses the one from the provider of `BASE_MODEL`, and never another provider. On Google
  Cloud the Gemini one is a preview without a data residency commitment, so the docs and the Models page warn
  about it. A question that the model refuses is missing from the answers. Setups without one, and `off`, skip routing. Do not route with the
  chat model instead: measured, it saved little and skipped needed research. Unit tests run with routing off (`tests/unit/conftest.py`).
- **Citation check** — after an answer is saved, the web app calls
  `POST /chats/{chat_id}/messages/{message_id}/citation-checks`. `agents/citation_check.py`
  asks the decision provider to pick the supporting sentence for each cited claim, or
  none. Results are stored inside the message's citations (`CitationDTO.checks`, None
  means not checked) and must not be carried into the next answer. `find_claims` and
  `numberedClusters` in `apps/web/src/lib/citations.ts` count `[N]` groups the same way.
  Change them together.
- **File edits** — `agents/edit_tools.py` adds `read_file` and `propose_edit`. For a file
  Tride cannot edit, both use its extracted text, and applying adds a note. Chat
  never writes a file. `propose_edit` turns exact find and replace pairs into a
  suggested update, and only the person's click on Apply changes the file. Keep it
  that way, because document text may try to steer the model. Use
  `SuggestedUpdateService.stage` there, not `create`: a commit during an answer
  would release the chat lock. Suggestions are visible to all members and chats are
  not, so never copy the question into one. The proposal is saved on the tool event
  (`result.proposal`), and `FileProposalCard` reads its live state from the
  suggested update. `list_suggested_updates` looks up existing ones, and open ones get
  the same card (`result.suggestions`). Chat has no tool to apply or dismiss.
- **New files** — `propose_file` in the same module writes nothing. Its draft is saved
  only on the tool event (`result.draft`), so it stays as private as the chat. The
  person's click on Create in `FileDraftCard` calls `ChatService.create_drafted_file`,
  which takes the text from the saved draft and sets `created_file_id` in the same
  transaction as the file, so a repeated click cannot create a second one.
- **Source registry** — one per request. `carried_citations` (the last two
  answers' saved passages, latest answer first in saved order, capped at
  about 12,000 characters, see `chat_service._carried_citations`) take the first
  numbers so follow-ups can reuse them without searching. Each passage a tool
  returns gets the next number, and a repeated chunk keeps its first number.
  Its text is sent to the model once. Later results only point to it. Messages are only added,
  never changed, so Gemini can cache the start of each round.
  Live `citations` events, the synthesizer prompt and persistence all use this
  order. File and folder lists become navigation context, never citations.
- **Document kinds** are the fixed list in `engine/document_kinds.py`, shared by the
  labeling prompt, chat search filters and the `search_documents` MCP tool. The model
  chooses filters. Never narrow a search by matching words in the query. Kinds and dates
  can be wrong, so a filtered chat search says so and searches everything when it finds nothing.
  Document dates keep a precision (`year`, `month` or `day`, see `engine/document_dates.py`).
  Show them with `format_date`, never as a day the document did not give.
  Search results, MCP tools and chat sources carry `describe_dates`, and their prompts state
  `DATE_RULE`. Dates are a hint for the reader. Never rank or hide results by them, and never
  show the upload day, which would make an old document look new.
- **Document text in prompts** goes through `document_block`, with one `new_block_id` per prompt, and the prompt states
  `DOCUMENT_RULE` (`engine/document_text.py`). Use both for any new prompt that contains
  text from files. This only lowers the risk of prompt injection, so keep limits on
  what a model may do in code.
- **`synthesizer.py`** — streams the final answer from the numbered passages
  via `ChatGoogleGenerativeAI` / `ChatOpenAI`, or the engine provider on
  Vertex. Honors the request's `thinking` flag. Normal answers use
  `CHAT_THINKING_LEVEL` (default `low`). `GeminiLLM.generate` (labels, overviews, query
  rewrites, search answers) always uses low. Models before Gemini 3 get no level.
- **`runner.py`** — `GraphChatAgent` drives the compiled graph and translates
  its events into the `AgentEvent` stream the SSE endpoint speaks.
- **`tools.py`** — thin runner around the `chat_tools.py` handlers. Emits
  `tool_call` / `tool_result` events, persists `ToolEventDTO`s, and
  `run_tool_with_sources` returns the call's citable passages.
- **Providers** — multi-round tool loops depend on the provider contract in
  `engine/providers/base.py`. Gemini returns its model turn as opaque
  `TurnNativeState`, stored on `LlmMessage.provider_state` and sent back
  verbatim, because thought signatures must be preserved. Never log, display
  or persist it. Call IDs Tride invents for Gemini (`tride_call_*`) are never
  sent to Google. Results of parallel calls go back in one Gemini turn.

The DB session reaches nodes via LangGraph's `RunnableConfig.configurable["session"]` (set by the runner). Nodes pull it via the `config` arg LangGraph injects.

The orchestrator emits passage snapshots in `Evidence(source_node="research").citations`
and file and folder lists as `Evidence(source_node="navigation")`, context
only. `graph/citations.py` preserves evidence order for prompt labels, the citation snapshot published before streaming, and the runner's terminal `done` event. The UI collapses repeated chunk references within a citation cluster while preserving distinct passages from the same file.

Chat recovery: `request_id` is an optional stable UUID for a user turn. The web
client reuses it on Retry. `ChatRepository.lock_for_send` serializes generation
per chat until the message pair commits or rolls back. Retry checks for a saved
pair before edit truncation, replaying it without a model call. Errors roll back
the provisional user message. A browser stream ending without an assistant or
error event is a failure, not success. Unaccepted drafts remain in memory. Clear the submitted draft on the first
server `user` event, not at answer completion. Stop never restores it. Do not retry an uncertain request with a fresh ID.

Chat cancellation: an explicit stop is independent of a browser disconnect.
`POST /chats/{chat_id}/requests/{request_id}/stop` validates membership and chat
ownership and records an idempotent PostgreSQL stop flag in `chat_stop_requests`.
The producer checks through a request-scoped context at provider and tool
boundaries. Close only the invocation's stream, never the shared cached client.
`GenerationCancelled` bypasses error/retry fallbacks. Persist the partial pair
with assistant `status="stopped"` and replay it without regenerating. Historical
messages default to completed. Keep `FOR NO KEY UPDATE` for sends so their lock
serializes other sends without blocking the Stop row's foreign-key check.
Cancellation is cooperative, not a guarantee of immediate provider termination
or billing reversal. Migration 0030 is required before deploying this code.

Interrupted-answer continuation: there is no special route.
The stopped answer's saved passages arrive as carried sources, the loop model
decides whether to continue or research, and the synthesizer is told the last
answer was stopped. Preserve source order, IDs, and duplicate positions. Do not
treat partial answer prose as evidence or fabricate tool calls. This is a new
model generation using saved context, not a provider checkpoint or
hidden-reasoning replay.

Tool results: each `tool_result` event and persisted `ToolEventDTO` may carry a
`result` snapshot. Build it from that call's actual outputs, not cumulative search
hits or model-written explanations. `graph/tool_results.py` caps snapshots at 20
items, 280-character previews, and 12,000-character passage bodies. Mark truncation
and keep exact chunk/file/attachment identity. Historical `result=None` means the
results were not saved. Do not reconstruct per-action results from citations.

Thinking summaries: direct Gemini requests in Thinking mode opt into provider
thought summaries. `graph/stream_content.py` reads only explicit thinking blocks,
never signatures. Summaries stream as `thought` events and persist as separate
`ToolEventDTO(name="thought")` entries, capped at 24,000 characters per answer.
Keep them out of answer text and conversation history. The activity disclosure
shows summaries above the actual actions. No extra model call or fabricated
summary is used, and gateway responses are not opted in.

`make eval` drives `tests/eval/run_eval.py` against the live stack with curated questions in `tests/eval/questions.yaml`. Scores deterministic checks (must-mention, citation count, word count) plus an LLM-as-judge rubric pass; per-question + per-intent results land in `tests/eval/results-<timestamp>.json`. Edit `questions.yaml` to your project corpus before running.

`tests/eval/benchmark/run_benchmark.py` compares chat engines on a fictional
28-document corpus (`seed`, `run --engines loop,decision --repeats 3`, `report`).
It runs in-process against the local database with real model requests and
checks each answer for expected facts, no-retrieval turns and uncited answers
to undocumented questions. Use repeated runs, because single runs vary widely.
A run costs real model credits (about 1 USD per engine at three repeats with
Gemini), so run it deliberately, not as a routine check.

## Data shape (non-obvious bits)

- **Each attachment owns its chunks.** Attaching the same `File` to two `Store`s parses + embeds twice, producing two independent `Chunk` sets. This is intentional — different attachments can have different `chunking_strategy` and different `attributes` for filter-time scoping.
- **Re-uploading the same file produces a fresh attachment.** `FileService.upload` dedupes the `File` by `(project_id, sha256)` but always creates a new `StoreFile` and enqueues a fresh ingest job. Re-uploads should re-ingest, not silently no-op.
- **Filters target `store_files.attributes`, not `chunks`.** Updating an attribute is O(1) (one row) instead of rewriting thousands of chunk rows. The filter compiler (`api/filters/compiler.py`) emits SQL that joins through the StoreFile table.
- **Hybrid search is RRF over BM25 + vector** (`api/vectors/pgvector_store.py`). Each ranker returns up to `candidates_per_ranker` passages (set by `SearchService` from the project size), then Reciprocal Rank Fusion merges them. BM25 comes from the `pg_textsearch` index `ix_chunks_content_bm25`: any query word can match and rare words count more. All projects share the index, so word rarity is global while results stay in the project. `_bm25_ids` runs as its own query with sorting turned off, because PostgreSQL otherwise picks a much slower plan. The HNSW vector index and the BM25 index live on `chunks`. `chunks.content_tsv` and its GIN index are no longer read.

## Schema migrations

- Alembic config + versions live in `python-packages/engine/alembic/`, not at repo root.
- `alembic/env.py` imports `engine.db.Base` and `engine.models` (the `__init__.py` registers every model on `Base.metadata`). **If you add a new ORM class, also add it to `engine/models/__init__.py`** — otherwise alembic autogenerate produces empty migrations.
- The HNSW vector index, GIN index on `chunks.content_tsv`, and GIN index on `store_files.attributes` are created by hand in the migrations (not declared on the ORM). `alembic check` will always report them as "should remove" — that's expected noise; do not "fix" it by removing the indexes.
- Migration `0003_projects.py` is destructive — drops the old workspace/API-key/vector-store schema and recreates the schema around projects + store. On an existing dev DB, prefer `make reset-db`; it recreates the `public` schema, restores the `vector` extension in that schema, and then runs migrations.

## Project MCP dogfooding

When project MCP tools are available, use them first for questions about:
- what this project is about
- product/domain framing
- architecture at a conceptual level
- uploaded document contents
- prior project decisions captured in project knowledge

Prefer direct filesystem/code inspection for:
- exact implementation details
- line-level code references
- uncommitted local changes
- tests, migrations, and current source behavior

For project MCP tools, prefer:
- `snapshot` for a compact manifest of active project files and open suggested updates
- `query` for natural-language questions
- `search` for retrieving matching source chunks
- `grep` for every line with an exact name, ID or setting, or to confirm that there is none.
  With `list_matches` it lists the different matches, for example which names or versions exist
- `context` to expand around a chunk returned by search
- `read_file` for the whole text of any file, `read_text_file` only before a change
- `apply_text_patch` for a change that the user asked for or agreed to in the conversation. One yes
  is enough. For files Tride cannot edit, `suggest_update` and then `apply_suggested_update`
- `suggest_update` alone only without write access, when somebody else should check the change, or
  when nobody can answer
- `list_suggested_updates` to inspect pending suggested updates
- `list_changes` to catch up since the last number you saw, and `read_change` for a diff
- `reason` on write tools when the conversation shows why: what the user said, or the newer
  document they saw before they agreed. Never invented
- `apply_suggested_update` / `dismiss_suggested_update` only when the MCP client has `files:write` and the user intentionally confirmed the action

## Conventions worth knowing before editing

- **Imports go at the top of the file.** Function-scoped (lazy) imports are noisy to read, hide dependencies from tooling (Pylance can't resolve them in some scopes), and make refactors harder. Three narrow exceptions, all of which need a `# lazy: <reason>` comment so future-you knows why:
  - **Optional backend deps** — `from google.cloud import storage` inside `GCSStorage._client` etc. The library isn't installed for local-only dev; importing at module load would crash the worker.
  - **Slow model libraries** — `google.genai` and `openai`, through `engine/providers/registry.py` and `decisions.py`. On Cloud Run they add seconds to every start, and agents wait for it. `tests/unit/test_service_start.py` keeps them out.
  - **Breaking a real import cycle** — e.g. `engine.ingestion.handlers` deferring `engine.services.IngestionService` (the cycle is documented above). Prefer restructuring over a lazy import; only use one if the restructure isn't worth it.
- **Consult installed skills before non-trivial implementation.** Skills under `.agents/skills/` (also listed in `skills-lock.json`) capture project-relevant best practices: `fastapi-templates`, `python-design-patterns`, `python-testing-patterns`, `monorepo-management` for the API/worker side; `vercel-react-best-practices`, `shadcn`, `tailwind-design-system`, `typescript-advanced-types` for the web side. Open the relevant SKILL.md before designing a new endpoint, hook, schema migration, or UI surface; their guidance overrides default habits.
- Service files (`apps/api/src/api/services/*.py`) start with `from __future__ import annotations`. Without it, methods named `list()` would shadow `list[T]` in type annotations and break at class definition time.
- Single `uv.lock` at repo root covers all Python packages. Per-app Dockerfiles use `uv sync --package <name> --frozen` to install only that app's deps.
- Per-app Dockerfiles (`apps/api/Dockerfile`, `apps/worker/Dockerfile`, `apps/parse/Dockerfile`, `apps/web/Dockerfile`) build with **repo root as build context** so they can copy workspace packages and the workspace lock.
- The api does not serve the Vite bundle. Run `make web` for the UI; Vite dev server proxies `/v1` and `/healthz` to `:18000`. Tride lives on the `1xxxx` port range so it doesn't collide with other side projects (8000/5173/5432/6379 are typically taken). See `docs/PORTS.md` for the full table.
- `INTERNAL_JOBS_ONLY=true` on the api process exposes only `/_internal/jobs` (Pub/Sub push handler, which has no app-level auth and is mounted only in this mode) — used in cloud where api and worker are separate Cloud Run services pointing at the same API image. Elsewhere `make worker` runs `apps/worker`, which takes jobs from PostgreSQL.
- `AGENTS_ONLY=true` serves only MCP and the OAuth routes that agents call themselves. In cloud it runs as the public `agents` service, because agents cannot pass IAP. Never add other routes to it. `/authorize` and consent stay on `api`, behind IAP. `MCP_OPEN_REGISTRATION=false` (cloud) closes `/register`, and agents use the client IDs in `api/auth/agent_clients.py`, which may only redirect to the person's own computer.
- Without a database the API answers 503 with the code `tride_unavailable` (`api/unavailable.py`), also
  for `/mcp` and `/token`, where a 401 would make agents drop a good login. The web app then covers
  itself with `UnavailableGuard` and keeps unsaved text. A service also starts without a database, and
  runs `check_embedding_setup` before its first request instead.
- Backends behind protocols: storage (`LOCAL_STORAGE_DIR` by default, `GCS_BUCKET` when set) and queue (`QUEUE_BACKEND=postgres|pubsub`). Secrets are plain env vars, which Cloud Run reads from Secret Manager. On Google Cloud `make gcp` writes them there (`store_secrets`). Never put a value into `terraform.tfvars`, an output or a Terraform resource that saves it in the state. Settings only name a version, and Terraform reads the IAP secret through an ephemeral resource. Adding a third backend means implementing the protocol in `engine/<area>/<name>.py` and wiring it in `engine/<area>/__init__.py`.
- **Apps** (`app_settings`, `AppSettingsService`): admins set up Google Drive under Administration → Apps.
  `GOOGLE_DRIVE_CLIENT_ID` and its secret win when set. Ask the service for the client each time,
  never cache it, so a change applies right away in every process. Never return the secret.
  While Drive is off nothing syncs, but revoking access must still work.
- **Models**: `BASE_MODEL`, `EMBEDDING_MODEL` and `DECISION_MODEL` name the models, and `engine/model_choice.py` lists the tested ones with their
  providers, roles and needs. Ask `choose_model(settings, role)`, never read the settings directly. Add a model to the list only after a real test
  for that role. The menu in `apps/site/public/try.sh` has its own copy, compared in a test. Names from before 0.6.0 stop the start.
- **Chosen models** (`model_choices`, `engine/chosen_models.py`): an admin can choose the answer and decision model while Tride runs. Get them with
  `get_llm_provider()` and `get_decision_provider()`, or `with_chosen_models(get_settings())`, each time you need them, and never keep the result in a
  module or a long-lived object. Keys stay in the environment.
- **Vectors** (`embedding_sets`, `EmbeddingStateService`): search uses one set of vectors at a time, and an admin can prepare another one in the
  background. The first set is in `chunks.embedding` and `ticket_chunks.embedding`, others are in `chunk_vectors` and `ticket_chunk_vectors`. Never read
  those columns directly. Ask `EmbeddingStateRepository.active()`, build queries with `engine/vectors.py`, and get the model with
  `get_embedding_provider(vectors)`. Call `hold(vectors)` in the same transaction before saving, so that no text misses the change. Indexes for
  new vector sizes need a migration, because the worker in Google Cloud does not own the tables.
- **Optional AI gateway**: non-empty `LLM_GATEWAY` takes precedence for all
  generation and embedding calls, including the LangChain synthesizer. Use
  separate gateway model aliases and credentials. Never silently fall back to
  a direct provider. Attribution belongs in request-scoped context, not cached
  clients. See `apps/docs/content/docs/operations/ai-gateway.mdx`.
  The default `openai_compat` gateway adapter sends no attribution headers.
  Gateway-specific headers belong in a separate adapter, selected explicitly
  with `LLM_GATEWAY_ADAPTER`.
- **Model usage**: record content-free invocation attempts through
  `engine.providers.usage.model_call` and project/operation scope through
  `usage_context`. Native Gemini snapshots and LangChain stream deltas have
  different counting semantics. Never log prompts or raw provider errors in
  usage records. Telemetry failures must preserve model results/errors.
  See `apps/docs/content/docs/operations/model-usage.mdx`.
- Test emails must use `example.com` (or another RFC 2606 reserved test domain) — Pydantic's `EmailStr` rejects `.test` / `.local` / `.localhost` as reserved special-use TLDs.

## Reusable utilities to know about

- `engine/queues/__init__.py` — `register("task_name")` decorator for handlers; `dispatch(name, payload)` for Pub/Sub push handler. Both `PostgresQueue.run_worker()` and `pubsub_push` route through `runner.py`.
- `engine/providers/registry.py` — `get_embedding_provider()` and `get_llm_provider()` are the universal factories; both use `choose_model()` from `engine/model_choice.py`. Adding a new provider (e.g. Ollama, Anthropic) means subclassing the protocols in `engine/providers/base.py` and registering in `registry.py` and `model_choice.py`.
- `engine/storage/__init__.py` — `get_file_storage()` returns the configured `FileStorage`. Used by both `FileService.upload` (api) and `IngestionService` (worker).
- `engine/db.py` — `get_session()` is the FastAPI dependency; `get_sessionmaker()` is for worker handlers and CLI commands that need to manage their own session lifetime.
- `engine/auth/passwords.py` — bcrypt hash + verify for user passwords.
- `engine/auth/tokens.py` — `issue_jwt(user_id)` + `verify_jwt(token)` for browser sessions. Reads `JWT_SECRET` from settings; generates an ephemeral one in dev with a warning.

## Current limitations

- **Basic CI exists** in `.github/workflows/`: Python lint/format/unit tests,
  JavaScript typecheck/build, and Conventional PR titles. Live-stack smoke tests,
  model evaluations, and deployment/migration automation are separate workflows
  not currently configured in GitHub Actions.
- Dependency audits run on PRs, pushes, weekly schedules, and manual dispatches.
  They fail on high, critical and unknown severity, and only warn on low and
  moderate.
  Dependabot proposes weekly updates. See `docs/DEPENDENCIES.md` for current
  compatibility overrides, tool versions, and scan limitations.
- **Coverage is still sparse outside smoke + `tests/unit/`.** The unit suite now covers several backend services, MCP/OAuth helpers, retrieval policy, text patching, and route boundaries, but there is still no broad integration test matrix.
- **No password reset / email verification / 2FA at the app level.** In cloud, IAP identifies people and Tride signs the same person in. The cookie session still operates on top.
- **Sign-in and invitations (D-041).** When Google or Microsoft sign-in is configured (`OIDC_*`), it is the only way in: password login, password registration and activation links are refused. Any project owner can invite a new email, the pending user has no link, and only a provider sign-in with that verified email activates it. The first provider sign-in on an empty install becomes the admin (`BOOTSTRAP_ADMIN_EMAIL` pins it). Provider sign-in never creates other accounts. Without a provider, there is no email delivery: activation links go back to the inviter, so only admins (`users.is_admin`) can create or re-issue them, and they are never logged. Recovery from a broken provider is removing the `OIDC_*` values, or `IAP_PROJECT_NUMBER` in cloud. IAP sign-in (D-089) follows the same rules: it never creates an account except the first admin.
- **Single store per project.** `is_default` flag and `store_id` query parameter are reserved for multi-store-per-project; the routes don't expose multi-store yet.
