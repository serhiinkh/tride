# Local Ports

Tride uses the `1xxxx` port range for local development so it avoids common
defaults used by other projects.

| Service | URL | Purpose |
| --- | --- | --- |
| API | `http://localhost:18000` | FastAPI HTTP surface and MCP endpoint |
| Web | `http://localhost:15173` | Vite browser app |
| Docs | `http://localhost:15174` | Fumadocs documentation site |
| Landing page | `http://localhost:15175` | Public landing page, only with `pnpm --filter @tride/site dev` |
| Parse | `http://localhost:18081` | Docling parse service |
| Postgres | `localhost:15432` | Local database |
| Graph | `localhost:17687` | Optional graph database, only with `make graph` |

Every service only accepts connections from this computer. Keep it that way for new ones.

The root `Makefile` loads `.env` and derives process ports from URL values
such as `API_URL`, `WEB_URL`, `DOCS_URL`, and `PARSE_SERVICE_URL`.
