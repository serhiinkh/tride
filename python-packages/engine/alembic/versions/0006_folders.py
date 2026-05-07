"""folders + files.folder_id / folder_path for hierarchical organization

Revision ID: 0006
Revises: 0005
Create Date: 2026-05-07

Files used to live flat under a project. This migration adds a real
`folders` table (Google-Drive-style: parent_folder_id + name) and a
denormalized `path` column so we can render a breadcrumb without recursive
queries. Files gain `folder_id` (FK, nullable for root) and a denormalized
`folder_path` so chat citations carry folder context for the LLM.

Path conventions:
- Root files: `folder_path = '/'`, `folder_id = NULL`
- Inside `Acme/`: `folder_path = '/Acme/'` (leading + trailing slash)
- Nested:  `folder_path = '/Acme/q1/'`

Renaming a folder rewrites `folders.path` and all descendant `files.folder_path`
in the same transaction (see FolderService.rename).

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "folders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("path", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    # Postgres treats NULLs as distinct in unique constraints, so two root
    # folders named "Acme" wouldn't conflict via a normal UNIQUE. Split into
    # two partial indexes — one for root, one for nested.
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

    # Directory-listing query: "all immediate children of folder X in project P".
    op.create_index(
        "ix_folders_project_parent",
        "folders",
        ["project_id", "parent_folder_id"],
    )

    op.add_column(
        "files",
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column(
        "files",
        sa.Column(
            "folder_path",
            sa.Text,
            nullable=False,
            server_default="/",
        ),
    )
    op.create_index("ix_files_folder_id", "files", ["folder_id"])


def downgrade() -> None:
    op.drop_index("ix_files_folder_id", table_name="files")
    op.drop_column("files", "folder_path")
    op.drop_column("files", "folder_id")
    op.drop_index("ix_folders_project_parent", table_name="folders")
    op.execute("DROP INDEX IF EXISTS uq_folders_project_parent_name")
    op.execute("DROP INDEX IF EXISTS uq_folders_project_root_name")
    op.drop_table("folders")
