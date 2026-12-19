# Tride documentation

The main documentation app uses Next.js, Fumadocs UI/Core/MDX, static browser
search, Mermaid diagrams, and a generated OpenAPI reference. Its workspace name
is `@tride/docs`; development stays on port 15174.

## Run and build

Use Node `^22.19.0 || >=24.0.0` and the repository's Corepack pnpm version.
The migration was validated with Node 22.24.0 and pnpm 12.30.1.

From the repository root:

```bash
corepack pnpm install --frozen-lockfile
make docs
corepack pnpm typecheck
corepack pnpm build
```

For the production server after building:

```bash
corepack pnpm --filter @tride/docs start --hostname 127.0.0.1 --port 15174
```

Open <http://127.0.0.1:15174/>. JavaScript installation and docs builds do not
need a running API, database, Python environment, or hosted search service.

## Author content

Pages live in `content/docs/`; folder `meta.json` files define navigation order
and labels. Keep frontmatter titles/descriptions and existing URLs and heading
anchors stable. `lib/source.ts` combines MDX pages and generated API pages.

Search downloads a static index from `/api/search` and searches in the browser.
Revisit this approach if the documentation becomes substantially larger.

Use fenced `mermaid` blocks for diagrams. `beautiful-mermaid` renders SVG on the
server, using the active theme's colors. Flowchart and sequence examples live in
`content/docs/architecture.mdx`. This renderer supports a subset of Mermaid;
unsupported syntax fails the build. Only repository-owned MDX may supply diagrams.
No browser Mermaid runtime or user-uploaded diagram input is used.

## Refresh the API reference

`public/openapi.json` is a deterministic export from FastAPI's public application.
It currently covers 63 operations across 49 paths, grouped by tag. After changing
an API route or wire schema, install the locked API environment and run:

```bash
make export-openapi
INTERNAL_JOBS_ONLY=false uv run --package api python scripts/export_openapi.py --check
```

Commit the schema with the API change. Python CI runs the freshness check and
fails on a stale or missing snapshot. Exporting constructs the app without
running its lifespan, starting services, applying migrations, or making model calls.

The reference displays parameters, request bodies, response schemas and code
samples. Request execution is disabled; there is no request proxy or credential
storage. The intro explains cookie sessions, membership checks, API base URLs,
and the current schema's missing cookie security declaration. MCP OAuth is a
separate interface and is not included in this REST schema.

## Migration validation

All 18 original MDX page URLs and heading anchor IDs were preserved. The app now
has 20 MDX guides plus 63 generated operation pages. All 84 public docs/search
routes returned HTTP 200 in the local production build.

A clean frozen install, all workspace typechecks and both production builds
passed. Browser checks covered navigation, static search, keyboard results,
themes, mobile layout, diagrams, and API schemas. The dependency audit reported
zero known advisories, with no peer or engine conflicts on Node 22.24.0. The web
Docker build passed after removing the obsolete patch-directory copy.

Nextra, its theme patch, and Twoslash/KaTeX/minimatch workarounds were removed.
The remaining selector-parser security override serves the web app's typography
dependency. See `docs/DEPENDENCIES.md` for audit limits. Local validation does not
establish hosted deployment readiness or API integration correctness.
