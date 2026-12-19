"""Export the API contract for documentation without starting services."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from api.main import create_app

DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "apps/docs/public/openapi.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Fail if the checked-in export is stale"
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    schema = create_app().openapi()
    if "/v1/projects" not in schema.get("paths", {}):
        parser.error("Public API routes are missing; export with INTERNAL_JOBS_ONLY=false")
    rendered = json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.check:
        if not args.output.exists() or args.output.read_text() != rendered:
            parser.exit(
                1, "OpenAPI export is stale. Run make export-openapi and commit the result.\n"
            )
        print("OpenAPI export matches the current API.")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered)
    print(f"Exported {len(schema['paths'])} API paths to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
