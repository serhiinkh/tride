"""project slugs

Revision ID: 0011
Revises: 0010
Create Date: 2026-05-16
"""

import re
from typing import Sequence, Union
from uuid import UUID

import sqlalchemy as sa
from alembic import op


revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


projects = sa.table(
    "projects",
    sa.column("id", sa.UUID()),
    sa.column("name", sa.String()),
    sa.column("slug", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    op.add_column("projects", sa.Column("slug", sa.String(length=64), nullable=True))

    bind = op.get_bind()
    used: set[str] = set()
    for row in bind.execute(
        sa.select(projects.c.id, projects.c.name).order_by(projects.c.created_at)
    ).mappings():
        project_id = row["id"]
        if not isinstance(project_id, UUID):
            project_id = UUID(str(project_id))
        base = _slugify(row["name"] or "project")
        slug = base
        if slug in used:
            suffix = project_id.hex[:8]
            slug = f"{base[: 63 - len(suffix)].rstrip('-')}-{suffix}"
        used.add(slug)
        bind.execute(
            projects.update()
            .where(projects.c.id == project_id)
            .values(slug=slug)
        )

    op.alter_column("projects", "slug", existing_type=sa.String(length=64), nullable=False)
    op.create_index("ix_projects_slug", "projects", ["slug"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_projects_slug", table_name="projects")
    op.drop_column("projects", "slug")


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    if len(slug) < 3:
        slug = f"project-{slug}" if slug else "project"
    return slug[:64].strip("-")
