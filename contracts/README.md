# contracts/

Single source of truth for cross-app API contracts.

## Regenerating `openapi.yaml`

The committed `openapi.yaml` is a placeholder. To replace it with the schema
FastAPI emits:

```sh
uv run --package api python -c "import json,sys; from api.main import app; json.dump(app.openapi(), sys.stdout, indent=2)" > contracts/openapi.json
```

Convert JSON → YAML if you want the YAML form (`yq -P contracts/openapi.json > contracts/openapi.yaml`).

## Generating a TypeScript client

Out of scope for this pass. When `apps/web` needs a typed client, wire
`openapi-typescript` (or similar) into a Turbo task that reads
`contracts/openapi.json` and emits into `contracts/generated/`.
