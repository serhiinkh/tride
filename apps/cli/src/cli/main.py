"""Operator CLI: workspace + API key management.

Usage (from repo root):
    uv run --package cli python -m cli.main create-workspace --name default
    uv run --package cli python -m cli.main create-api-key --workspace default [--label dev]
    uv run --package cli python -m cli.main list-workspaces
    uv run --package cli python -m cli.main list-api-keys --workspace default
"""

from __future__ import annotations

import typer
from sqlalchemy.exc import IntegrityError

from engine.auth.api_key import generate_api_key, hash_key
from engine.db import get_sessionmaker
from engine.models import ApiKey, Workspace
from cli.repositories import WorkspaceRepository
from engine.repositories import ApiKeyRepository

app = typer.Typer(no_args_is_help=True)


@app.command("create-workspace")
def create_workspace(name: str = typer.Option("default", "--name")) -> None:
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        workspaces = WorkspaceRepository(session)
        ws = Workspace(name=name)
        workspaces.add(ws)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = workspaces.find_by_name(name)
            assert existing is not None
            typer.echo(f"workspace already exists: {existing.id}")
            return
        typer.echo(f"created workspace {name}: {ws.id}")


@app.command("create-api-key")
def create_api_key(
    workspace: str = typer.Option("default", "--workspace"),
    label: str | None = typer.Option(None, "--label"),
) -> None:
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        workspaces = WorkspaceRepository(session)
        api_keys = ApiKeyRepository(session)

        ws = workspaces.find_by_name(workspace)
        if ws is None:
            ws = Workspace(name=workspace)
            workspaces.add(ws)
            session.commit()
            typer.echo(f"(auto-created workspace {workspace}: {ws.id})")

        full, prefix = generate_api_key()
        row = ApiKey(
            workspace_id=ws.id, prefix=prefix, hashed_key=hash_key(full), label=label
        )
        api_keys.add(row)
        session.commit()

        typer.echo("")
        typer.echo("API key (shown once — save it now):")
        typer.echo(f"  {full}")
        typer.echo("")
        typer.echo(f"workspace : {workspace} ({ws.id})")
        typer.echo(f"key id    : {row.id}")
        if label:
            typer.echo(f"label     : {label}")


@app.command("list-workspaces")
def list_workspaces() -> None:
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        workspaces = WorkspaceRepository(session)
        for ws in workspaces.list_all():
            typer.echo(f"{ws.id}  {ws.name}")


@app.command("list-api-keys")
def list_api_keys(workspace: str = typer.Option("default", "--workspace")) -> None:
    sessionmaker = get_sessionmaker()
    with sessionmaker() as session:
        workspaces = WorkspaceRepository(session)
        api_keys = ApiKeyRepository(session)

        ws = workspaces.find_by_name(workspace)
        if ws is None:
            typer.echo(f"workspace not found: {workspace}")
            raise typer.Exit(1)

        for r in api_keys.list_by_workspace(ws.id):
            typer.echo(f"{r.id}  prefix={r.prefix}  label={r.label or '-'}")


if __name__ == "__main__":
    app()
