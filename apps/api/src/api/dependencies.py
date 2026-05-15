"""FastAPI dependency factories for repositories and services.

Each factory binds its target to the request-scoped Session created by
`get_session`. Routers depend on the factory; the session is closed at
request end automatically.

`Annotated` type aliases at the bottom let routers write
`session: DbSession` / `user: CurrentUser` instead of repeating
`Depends(get_session)` / `Depends(current_user)` everywhere.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from api.repositories import StoreRepository
from api.services import (
    AuthService,
    ChatService,
    FileService,
    FolderService,
    ProjectService,
    ProjectTokenService,
    SearchService,
)
from engine.db import get_session
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    ProjectMemberRepository,
    ProjectRepository,
    ProjectTokenRepository,
    StoreFileRepository,
    UserRepository,
)


# --- repositories ---


def get_user_repository(session: Session = Depends(get_session)) -> UserRepository:
    return UserRepository(session)


def get_project_repository(
    session: Session = Depends(get_session),
) -> ProjectRepository:
    return ProjectRepository(session)


def get_project_member_repository(
    session: Session = Depends(get_session),
) -> ProjectMemberRepository:
    return ProjectMemberRepository(session)


def get_project_token_repository(
    session: Session = Depends(get_session),
) -> ProjectTokenRepository:
    return ProjectTokenRepository(session)


def get_file_repository(session: Session = Depends(get_session)) -> FileRepository:
    return FileRepository(session)


def get_store_file_repository(
    session: Session = Depends(get_session),
) -> StoreFileRepository:
    return StoreFileRepository(session)


def get_store_repository(session: Session = Depends(get_session)) -> StoreRepository:
    return StoreRepository(session)


def get_chunk_repository(session: Session = Depends(get_session)) -> ChunkRepository:
    return ChunkRepository(session)


# --- services ---


def get_auth_service(session: Session = Depends(get_session)) -> AuthService:
    return AuthService(session)


def get_project_service(session: Session = Depends(get_session)) -> ProjectService:
    return ProjectService(session)


def get_project_token_service(
    session: Session = Depends(get_session),
) -> ProjectTokenService:
    return ProjectTokenService(session)


def get_file_service(session: Session = Depends(get_session)) -> FileService:
    return FileService(session)


def get_folder_service(session: Session = Depends(get_session)) -> FolderService:
    return FolderService(session)


def get_search_service(session: Session = Depends(get_session)) -> SearchService:
    return SearchService(session)


def get_chat_service(session: Session = Depends(get_session)) -> ChatService:
    return ChatService(session)


# --- Annotated aliases (use these in router signatures) ---


DbSession = Annotated[Session, Depends(get_session)]
