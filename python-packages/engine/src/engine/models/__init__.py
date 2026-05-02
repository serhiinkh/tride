"""ORM models for the RAG engine.

Importing from `engine.models` (or `engine.models.<aggregate>`) registers
each table on `Base.metadata`. Alembic's env.py imports this package so every
model participates in autogeneration.
"""

from engine.models.base import Base
from engine.models.chunk import Chunk
from engine.models.file import File
from engine.models.project import Project
from engine.models.project_member import ProjectMember, ProjectRole
from engine.models.store import Store
from engine.models.store_file import StoreFile, StoreFileStatus
from engine.models.user import User

__all__ = [
    "Base",
    "Chunk",
    "File",
    "Project",
    "ProjectMember",
    "ProjectRole",
    "Store",
    "StoreFile",
    "StoreFileStatus",
    "User",
]
