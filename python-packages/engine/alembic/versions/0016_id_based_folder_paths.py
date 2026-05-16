"""id based folder paths

Revision ID: 0016
Revises: 0015
Create Date: 2026-05-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0016"
down_revision: Union[str, None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_folders_project_parent_name")
    op.execute("DROP INDEX IF EXISTS uq_folders_project_root_name")
    _rewrite_paths(id_based=True)


def downgrade() -> None:
    _rewrite_paths(id_based=False)
    op.execute(
        "CREATE UNIQUE INDEX uq_folders_project_root_name "
        "ON folders (project_id, name) "
        "WHERE parent_folder_id IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_folders_project_parent_name "
        "ON folders (project_id, parent_folder_id, name) "
        "WHERE parent_folder_id IS NOT NULL"
    )


def _rewrite_paths(*, id_based: bool) -> None:
    conn = op.get_bind()
    rows = list(
        conn.execute(
            sa.text("SELECT id, parent_folder_id, name FROM folders")
        ).mappings()
    )
    by_id = {row["id"]: row for row in rows}
    cache: dict[object, str] = {}

    def path_for(folder_id: object, seen: set[object] | None = None) -> str:
        if folder_id in cache:
            return cache[folder_id]
        if seen is None:
            seen = set()
        if folder_id in seen:
            raise RuntimeError("cycle detected in folder hierarchy")
        seen.add(folder_id)

        row = by_id[folder_id]
        parent_id = row["parent_folder_id"]
        parent_path = "/" if parent_id is None else path_for(parent_id, seen)
        segment = str(folder_id) if id_based else str(row["name"])
        path = f"{parent_path}{segment}/"
        cache[folder_id] = path
        return path

    for row in rows:
        conn.execute(
            sa.text("UPDATE folders SET path = :path WHERE id = :id"),
            {"id": row["id"], "path": path_for(row["id"])},
        )

    conn.execute(sa.text("UPDATE files SET folder_path = '/' WHERE folder_id IS NULL"))
    for folder_id, path in cache.items():
        conn.execute(
            sa.text("UPDATE files SET folder_path = :path WHERE folder_id = :id"),
            {"id": folder_id, "path": path},
        )
