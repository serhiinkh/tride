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

from api.services import (
    AuthService,
    ChatService,
    ConnectedSourceBrowserService,
    FileNoteService,
    FileService,
    FileTextService,
    FolderService,
    ProjectBriefService,
    ProjectChangeService,
    ProjectService,
    SuggestedUpdateService,
    SearchService,
)
from api.services.system_status_service import SystemStatusService
from api.services.model_choice_service import ModelChoiceService
from api.services.usage_service import UsageService
from engine.connectors import GoogleDriveProvider, GoogleGroupsProvider
from engine.connectors.jira import JiraProvider
from engine.db import get_session
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    ProjectMemberRepository,
    ProjectRepository,
    StoreRepository,
    StoreFileRepository,
    UserRepository,
)
from engine.services import (
    AppSettingsService,
    ConnectedSourceService,
    EmbeddingStateService,
    GoogleGroupsService,
    JiraAccountService,
    JiraSourceService,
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


def get_file_service(session: Session = Depends(get_session)) -> FileService:
    return FileService(session)


def get_folder_service(session: Session = Depends(get_session)) -> FolderService:
    return FolderService(session)


def get_search_service(session: Session = Depends(get_session)) -> SearchService:
    return SearchService(session)


def get_project_brief_service(
    session: Session = Depends(get_session),
) -> ProjectBriefService:
    return ProjectBriefService(session)


def get_chat_service(session: Session = Depends(get_session)) -> ChatService:
    return ChatService(session)


def get_file_text_service(session: Session = Depends(get_session)) -> FileTextService:
    return FileTextService(session)


def get_file_note_service(session: Session = Depends(get_session)) -> FileNoteService:
    return FileNoteService(session)


def get_suggested_update_service(
    session: Session = Depends(get_session),
) -> SuggestedUpdateService:
    return SuggestedUpdateService(session)


def get_project_change_service(
    session: Session = Depends(get_session),
) -> ProjectChangeService:
    return ProjectChangeService(session)


def get_connected_source_service(
    session: Session = Depends(get_session),
) -> ConnectedSourceService:
    return ConnectedSourceService(session)


def get_system_status_service(session: Session = Depends(get_session)) -> SystemStatusService:
    return SystemStatusService(session)


def get_app_settings_service(session: Session = Depends(get_session)) -> AppSettingsService:
    return AppSettingsService(session)


def get_google_groups_provider(
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> GoogleGroupsProvider:
    return GoogleGroupsProvider(oauth_client=apps.google_drive_client)


def get_google_groups_service(
    session: Session = Depends(get_session),
    provider: GoogleGroupsProvider = Depends(get_google_groups_provider),
) -> GoogleGroupsService:
    return GoogleGroupsService(session, provider=provider)


def get_google_drive_provider(
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> GoogleDriveProvider:
    return GoogleDriveProvider(oauth_client=apps.google_drive_client)


def get_jira_provider(
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> JiraProvider:
    return JiraProvider(oauth_client=apps.jira_client)


def get_jira_account_service(
    session: Session = Depends(get_session),
    provider: JiraProvider = Depends(get_jira_provider),
) -> JiraAccountService:
    return JiraAccountService(session, provider=provider)


def get_jira_source_service(
    session: Session = Depends(get_session),
    provider: JiraProvider = Depends(get_jira_provider),
) -> JiraSourceService:
    return JiraSourceService(session, provider=provider)


def get_connected_source_browser_service(
    session: Session = Depends(get_session),
) -> ConnectedSourceBrowserService:
    return ConnectedSourceBrowserService(session)


# --- Annotated aliases (use these in router signatures) ---


def get_embedding_state_service(
    session: Session = Depends(get_session),
) -> EmbeddingStateService:
    return EmbeddingStateService(session)


def get_model_choice_service(session: Session = Depends(get_session)) -> ModelChoiceService:
    return ModelChoiceService(session)


def get_usage_service(session: Session = Depends(get_session)) -> UsageService:
    return UsageService(session)


DbSession = Annotated[Session, Depends(get_session)]


def get_avatar_service(session: Session = Depends(get_session)):
    from api.services.avatar_service import AvatarService

    return AvatarService(session)
