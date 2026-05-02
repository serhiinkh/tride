"""Operator CLI — currently a stub.

The previous workspace + API-key commands are gone (workspaces no longer
exist; API-key auth has been replaced by cookie-based user sessions). The
package is kept so future admin commands have a place to land.

Usage (from repo root):
    uv run --package cli python -m cli.main --help
"""

from __future__ import annotations

import typer

app = typer.Typer(no_args_is_help=True)


if __name__ == "__main__":
    app()
