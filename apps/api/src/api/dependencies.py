"""FastAPI dependency factories for repositories and services.

Each factory binds its target to the request-scoped Session created by
`get_session`. Routers depend on the factory; the session is closed at
request end automatically. Repositories are exposed for any code that
needs raw data access (auth middleware), while services are the normal
entry point for business logic.
"""

from fastapi import Depends
from sqlalchemy.orm import Session

from engine.db import get_session
from engine.repositories import (
    ApiKeyRepository,
    ChunkRepository,
    FileRepository,
    VectorStoreFileRepository,
    VectorStoreRepository,
    WorkspaceRepository,
)


# --- Repositories (used directly by auth middleware) ---


def get_workspace_repository(
    session: Session = Depends(get_session),
) -> WorkspaceRepository:
    return WorkspaceRepository(session)


def get_api_key_repository(session: Session = Depends(get_session)) -> ApiKeyRepository:
    return ApiKeyRepository(session)


def get_file_repository(session: Session = Depends(get_session)) -> FileRepository:
    return FileRepository(session)


def get_vector_store_repository(
    session: Session = Depends(get_session),
) -> VectorStoreRepository:
    return VectorStoreRepository(session)


def get_vector_store_file_repository(
    session: Session = Depends(get_session),
) -> VectorStoreFileRepository:
    return VectorStoreFileRepository(session)


def get_chunk_repository(session: Session = Depends(get_session)) -> ChunkRepository:
    return ChunkRepository(session)


# --- Services (the normal entry point for routers) ---


def get_file_service(session: Session = Depends(get_session)):
    from api.services import FileService

    return FileService(session)


def get_vector_store_service(session: Session = Depends(get_session)):
    from api.services import VectorStoreService

    return VectorStoreService(session)


def get_attachment_service(session: Session = Depends(get_session)):
    from api.services import AttachmentService

    return AttachmentService(session)


def get_search_service(session: Session = Depends(get_session)):
    from api.services import SearchService

    return SearchService(session)
