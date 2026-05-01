"""Operator CLI: workspace + API key management.

Usage:
    python -m app.admin create-workspace --name default
    python -m app.admin create-api-key --workspace default [--label dev]
    python -m app.admin list-workspaces
    python -m app.admin list-api-keys --workspace default
"""

from __future__ import annotations

import typer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth.api_key import generate_api_key, hash_key
from app.db import get_sessionmaker
from app.models import ApiKey, Workspace

app = typer.Typer(no_args_is_help=True)


@app.command("create-workspace")
def create_workspace(name: str = typer.Option("default", "--name")) -> None:
    Session = get_sessionmaker()
    with Session() as session:
        ws = Workspace(name=name)
        session.add(ws)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = session.execute(select(Workspace).where(Workspace.name == name)).scalar_one()
            typer.echo(f"workspace already exists: {existing.id}")
            return
        typer.echo(f"created workspace {name}: {ws.id}")


@app.command("create-api-key")
def create_api_key(
    workspace: str = typer.Option("default", "--workspace"),
    label: str | None = typer.Option(None, "--label"),
) -> None:
    Session = get_sessionmaker()
    with Session() as session:
        ws = session.execute(
            select(Workspace).where(Workspace.name == workspace)
        ).scalar_one_or_none()
        if ws is None:
            ws = Workspace(name=workspace)
            session.add(ws)
            session.commit()
            typer.echo(f"(auto-created workspace {workspace}: {ws.id})")

        full, prefix = generate_api_key()
        row = ApiKey(
            workspace_id=ws.id, prefix=prefix, hashed_key=hash_key(full), label=label
        )
        session.add(row)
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
    Session = get_sessionmaker()
    with Session() as session:
        for ws in session.execute(select(Workspace).order_by(Workspace.created_at)).scalars():
            typer.echo(f"{ws.id}  {ws.name}")


@app.command("list-api-keys")
def list_api_keys(workspace: str = typer.Option("default", "--workspace")) -> None:
    Session = get_sessionmaker()
    with Session() as session:
        ws = session.execute(select(Workspace).where(Workspace.name == workspace)).scalar_one()
        rows = session.execute(
            select(ApiKey).where(ApiKey.workspace_id == ws.id).order_by(ApiKey.created_at)
        ).scalars()
        for r in rows:
            typer.echo(f"{r.id}  prefix={r.prefix}  label={r.label or '-'}")


if __name__ == "__main__":
    app()
