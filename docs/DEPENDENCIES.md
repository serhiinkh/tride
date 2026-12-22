# Dependency maintenance

Reviewed 2026-12-19 on `chore/dependency-updates`. Validation below was
performed locally before committing. No cloud deployment was performed.

## Documentation framework migration (2026-12-19)

The subsequent Fumadocs migration replaces Nextra in `apps/docs` while preserving
its URLs and local port 15174. Nextra, its theme patch, its private Twoslash
TypeScript 6 compiler, MathJax, and unused KaTeX/minimatch overrides were removed.
The selector-parser override remains for `@tailwindcss/typography` in the web app.
The historical upgrade findings below describe the preceding dependency update;
they are not instructions to restore removed workarounds.

Docs now use Fumadocs UI/Core 17.0.2, MDX 16.1.5, OpenAPI 13.0.0, and a
server-side Mermaid SVG renderer. Node 22.19+ is required (local validation uses
22.24.0). See [apps/docs/README.md](../apps/docs/README.md) for reproduction,
schema export, supported diagrams, and current validation.

## Upgrade scope

The user approved updating to current stable major versions and testing locally.
Both workspace lockfiles and direct dependency minimums/ranges were refreshed.
Key migrations include React 19, Next 16, Vite 8, TypeScript 7, Tailwind 4,
MCP Python SDK 2, Redis client 8, and current FastAPI, SQLAlchemy, model SDKs,
Docling, Ruff, and pytest releases. No database schema changes are required.

Use Python 3.12+, uv 0.14.0+, Node 22.12+ (CI uses Node 22), and the
repository-pinned pnpm 12.30.1 via Corepack. The refreshed uv lockfile requires
the updated uv tool; older installations should update uv before syncing.

## Free scans and update proposals

- [`pnpm audit`](https://pnpm.io/cli/audit) checks the JavaScript lockfile against
  published npm advisories.
- [`uv audit`](https://docs.astral.sh/uv/) checks every Python workspace and
  dependency group in `uv.lock` against OSV, and flags archived or quarantined
  packages. It installs nothing. The command is still experimental, so review its
  output format when raising the uv version pinned in CI.
- [Dependabot](https://docs.github.com/en/code-security/dependabot) checks npm/pnpm,
  uv, and GitHub Actions weekly. Minor/patch updates are grouped by ecosystem;
  majors remain separate review items. Automatic merging is not configured.

High and critical advisories fail the workflow. Low and moderate ones only show a
warning, so review them when they appear. Python severities come from
[OSV](https://osv.dev), and an advisory without a known severity fails.

The dependency-audit workflow runs on PRs, pushes to `main`, Mondays at 07:30 UTC,
and manual dispatches. Configurations take effect after merging to the default
branch. GitHub-hosted CI billing/quotas still depend on repository/account settings.
See [CONTRIBUTING.md](../CONTRIBUTING.md) for reproduction commands.

## Scan results

| Scope | Before | Updated lockfile |
| --- | --- | --- |
| JavaScript | 107 findings: 5 critical, 45 high, 43 moderate, 14 low | Zero known advisories |
| Python | 31 affected packages among 223 registry versions | Zero known advisories across 229 registry versions |

Python versions were checked against PyPI advisory metadata and independently
with `pip-audit`. Advisory counts can include duplicate aliases and multiple
paths to one package; they are not counts of independently exploitable flaws.
`pnpm peers check` reports no missing or incompatible peers. `pnpm outdated
--recursive` reports no newer eligible direct versions under the release-age policy.

These are time-specific dependency scans, not proof of application security.
They do not cover OS packages, container base-image advisories, external model
images, unpublished vulnerabilities, or application authorization logic. In
particular, the parse Dockerfile inherits Docling from a separate upstream image
rather than installing its runtime from `uv.lock`.

## Compatibility changes and temporary workarounds

- Tailwind 4 uses `@tailwindcss/postcss`, CSS imports, and an explicit legacy
  configuration reference. Renamed shadow, blur, shrink, and outline utilities
  preserve the former intent, including forced-color keyboard outlines. Custom
  radius and HSL color tokens remain in the existing configuration. Tailwind 4
  requires modern browsers: Safari 16.4+, Chrome 111+, Firefox 128+.
  See the [official upgrade guide](https://tailwindcss.com/docs/upgrade-guide).
- React 19 element props and TypeScript 7 CSS imports use current typings.
  Vite configuration uses `import.meta.dirname`.
- Nextra's webpack integration uses explicit `--webpack` with Next 16. Its latest
  stable theme has an upstream Zod validation bug. The repository pnpm patch
  includes `children` in layout validation, retaining the current Zod release.
  Remove the patch after an upstream fix:
  [Nextra issue 5036](https://github.com/shuding/nextra/issues/5036).
- Twoslash requires the TypeScript 5/6 compiler API. A package extension and peer
  override give it a private TypeScript 6 dependency; app typechecking uses
  TypeScript 7. Remove this workaround once Twoslash supports that compiler API.
- Scoped KaTeX, selector-parser, and minimatch overrides remove vulnerable
  transitive versions. Recheck upstream ranges before removing each override.
- pnpm enforces a 24-hour minimum release age even for frozen installs. Newly
  published patches (including React Query and React Hook Form releases observed
  during this update) remain behind that protection until eligible. No release-age
  exclusion or advisory suppression was added.
- MCP 2 uses `MCPServer`, transport-level stateless configuration, and snake_case
  Python fields while retaining camelCase JSON on the wire. An authenticated
  transport regression test checks tool results. The SDK now warns about the
  existing opt-in token resource/audience validation; enabling it and migrating
  legacy grants require a separate compatibility/security review.
- Redis 8 introduces a finite default socket timeout. The queue explicitly uses
  an unbounded read timeout for its indefinite blocking pop, preserving the
  existing worker behavior.
- Ruff's former baseline rules are now explicit (`E4`, `E7`, `E9`, `F`). This
  preserves the CI policy across the upstream default-rule expansion without
  combining a repository-wide lint cleanup with dependency maintenance.

`mathjax-full@3.2.2` remains deprecated through Nextra. It has no reported
advisories in this scan; replacing it requires an upstream dependency change.
The web bundle still exceeds Vite's advisory size threshold. Development also
emits a PostCSS plugin warning about the missing `from` option; production
builds pass. Keep this upstream-plugin compatibility warning visible.

## Local validation

- Ruff lint and formatting passed.
- All 150 unit tests passed on Python 3.12 and 3.13, with model downloads disabled.
- A clean JS snapshot passed frozen installation, typecheck before build, and
  both production builds. This also exercised the Nextra patch without an old
  Next build cache.
- API and web Docker images built locally on Linux ARM64. API container startup,
  health, and unauthenticated MCP rejection also passed with networking disabled.
- JavaScript audits, all-workspace Python audit, peer checks, and actionlint passed.
- The Redis worker waited beyond five seconds on an isolated local queue and
  then dispatched a real test message successfully.
- Restarted the API, worker, and web app with updated dependencies. In-browser
  checks passed for the authenticated project list, project form, automatic slug
  generation, and built documentation navigation, with no browser console errors.
  The form was cancelled; no user account or project was created by this check.

The Docling parser/model image and full ingestion, embedding, chat, Drive, and
live-client OAuth flows were not exercised. Unit tests cover chunking and MCP
transport, but do not replace those integration tests. No cloud deployment,
database migration, or production setting was changed.
