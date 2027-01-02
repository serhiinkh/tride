from dataclasses import asdict
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse

from api.auth.admin import require_admin
from api.connector_consent import consent_redirect, groups_done_url
from api.dependencies import (
    get_app_settings_service,
    get_embedding_state_service,
    get_google_drive_provider,
    get_google_groups_provider,
    get_google_groups_service,
    get_model_choice_service,
    get_system_status_service,
    get_usage_service,
)
from api.schemas import (
    EmbeddingStatusOut,
    GoogleClientCheckOut,
    GoogleDriveAppOut,
    GoogleDriveAppUpdate,
    GoogleGroupsOut,
    JiraAppOut,
    JiraAppUpdate,
    ModelStateOut,
    RoleChoiceIn,
    RoleChoiceOut,
    SystemStatusOut,
    UsageProjectOut,
    UsageReportOut,
)
from api.services.model_choice_service import (
    ModelChoiceService,
    ModelDoesNotAnswerError,
    ModelNotOfferedError,
)
from api.services.system_status_service import SystemStatusService
from api.services.usage_service import UsageService
from engine.connectors import GoogleDriveProvider, GoogleGroupsProvider
from engine.connectors.google_drive import GoogleDriveConfigurationError
from engine.dto import UserDTO
from engine.services import (
    AppManagedByServerError,
    AppSettingsInvalidError,
    AppSettingsService,
    EmbeddingChangeError,
    EmbeddingStateService,
    GoogleGroupsService,
)

router = APIRouter(
    prefix="/v1/admin", tags=["administration"], dependencies=[Depends(require_admin)]
)


@router.get("/usage", response_model=UsageReportOut)
def get_usage(
    days: int = Query(default=30, ge=1, le=90),
    project_id: UUID | None = None,
    unattributed: bool = False,
    svc: UsageService = Depends(get_usage_service),
) -> UsageReportOut:
    if project_id is not None and unattributed:
        raise HTTPException(422, "Choose a project or unattributed calls, not both")
    return UsageReportOut.model_validate(
        svc.get(project_id, days, unattributed=unattributed).model_dump()
    )


@router.get("/models", response_model=list[ModelStateOut])
def get_model_states(svc: UsageService = Depends(get_usage_service)) -> list[ModelStateOut]:
    return [ModelStateOut(**asdict(state)) for state in svc.model_states()]


@router.get("/model-choices", response_model=list[RoleChoiceOut])
def get_model_choices(
    choices: ModelChoiceService = Depends(get_model_choice_service),
) -> list[RoleChoiceOut]:
    """Empty behind an AI gateway, which decides by itself."""
    return [RoleChoiceOut.model_validate(asdict(choice)) for choice in choices.list()]


@router.put("/model-choices/{role}", response_model=list[RoleChoiceOut])
def save_model_choice(
    role: Literal["base", "decision"],
    body: RoleChoiceIn,
    admin: UserDTO = Depends(require_admin),
    choices: ModelChoiceService = Depends(get_model_choice_service),
) -> list[RoleChoiceOut]:
    """Sends the model one tiny request first, and changes nothing when it does not answer."""
    try:
        choices.save(role, body.model, admin.id)
    except ModelNotOfferedError as error:
        raise HTTPException(422, str(error))
    except ModelDoesNotAnswerError as error:
        raise HTTPException(409, str(error))
    return [RoleChoiceOut.model_validate(asdict(choice)) for choice in choices.list()]


@router.get("/embeddings", response_model=EmbeddingStatusOut)
def get_embeddings(
    embeddings: EmbeddingStateService = Depends(get_embedding_state_service),
) -> EmbeddingStatusOut:
    return EmbeddingStatusOut.model_validate(asdict(embeddings.status()))


@router.post("/embeddings/prepare", response_model=EmbeddingStatusOut)
def prepare_embeddings(
    embeddings: EmbeddingStateService = Depends(get_embedding_state_service),
) -> EmbeddingStatusOut:
    """Sends the stored texts to the embedding model in the settings. Search changes to it when
    all of them are ready. Also goes on after the work stopped."""
    try:
        embeddings.start()
    except EmbeddingChangeError as error:
        raise HTTPException(409, str(error))
    return EmbeddingStatusOut.model_validate(asdict(embeddings.status()))


@router.post("/embeddings/cancel", response_model=EmbeddingStatusOut)
def cancel_embeddings(
    embeddings: EmbeddingStateService = Depends(get_embedding_state_service),
) -> EmbeddingStatusOut:
    embeddings.cancel()
    return EmbeddingStatusOut.model_validate(asdict(embeddings.status()))


@router.delete("/embeddings/{set_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_old_embeddings(
    set_id: int,
    embeddings: EmbeddingStateService = Depends(get_embedding_state_service),
) -> None:
    """Deletes vectors that search does not use, in the background."""
    try:
        embeddings.delete_old(set_id)
    except EmbeddingChangeError as error:
        raise HTTPException(409, str(error))


@router.get("/usage/projects", response_model=list[UsageProjectOut])
def usage_projects(svc: UsageService = Depends(get_usage_service)) -> list[UsageProjectOut]:
    return [UsageProjectOut.model_validate(project.model_dump()) for project in svc.projects()]


@router.get("/system", response_model=SystemStatusOut)
def get_system_status(
    system: SystemStatusService = Depends(get_system_status_service),
) -> SystemStatusOut:
    return SystemStatusOut.model_validate(asdict(system.get()))


@router.get("/apps/google-drive", response_model=GoogleDriveAppOut)
def get_google_drive_app(
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> GoogleDriveAppOut:
    return GoogleDriveAppOut(**asdict(apps.google_drive()))


@router.put("/apps/google-drive", response_model=GoogleDriveAppOut)
def save_google_drive_app(
    body: GoogleDriveAppUpdate,
    admin: UserDTO = Depends(require_admin),
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> GoogleDriveAppOut:
    """The answer never contains the secret."""
    try:
        saved = apps.save_google_drive(
            enabled=body.enabled,
            client_id=body.client_id,
            client_secret=body.client_secret,
            user_id=admin.id,
        )
    except AppManagedByServerError as error:
        raise HTTPException(409, str(error))
    except AppSettingsInvalidError as error:
        raise HTTPException(422, str(error))
    return GoogleDriveAppOut(**asdict(saved))


@router.get("/apps/google-drive/check", response_model=GoogleClientCheckOut)
def check_google_client(
    apps: AppSettingsService = Depends(get_app_settings_service),
    google: GoogleDriveProvider = Depends(get_google_drive_provider),
) -> GoogleClientCheckOut:
    """Asks Google. Without an answer the state is unknown, which is not a problem to show."""
    if not apps.google_drive_is_on():
        return GoogleClientCheckOut(problem=None)
    try:
        return GoogleClientCheckOut(problem="refused" if google.client_is_refused() else None)
    except GoogleDriveConfigurationError:
        return GoogleClientCheckOut(problem="unreadable")
    except httpx.HTTPError:
        return GoogleClientCheckOut(problem=None)


@router.get("/apps/google-drive/groups", response_model=GoogleGroupsOut)
def get_google_groups(
    groups: GoogleGroupsService = Depends(get_google_groups_service),
) -> GoogleGroupsOut:
    return GoogleGroupsOut(**asdict(groups.state()))


@router.get("/apps/google-drive/groups/connect", include_in_schema=False)
def connect_google_groups(
    admin: UserDTO = Depends(require_admin),
    apps: AppSettingsService = Depends(get_app_settings_service),
    google: GoogleGroupsProvider = Depends(get_google_groups_provider),
) -> RedirectResponse:
    """Opened in a popup. Google returns to the address that connecting a folder uses, so the
    Google client needs no second one."""
    if not apps.google_drive_is_on():
        return RedirectResponse(groups_done_url("error", "not_configured"))
    try:
        return consent_redirect(google, {"purpose": "groups", "user_id": str(admin.id)})
    except Exception:
        return RedirectResponse(groups_done_url("error", "not_configured"))


@router.delete("/apps/google-drive/groups", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_google_groups(
    groups: GoogleGroupsService = Depends(get_google_groups_service),
) -> None:
    groups.disconnect()


@router.get("/apps/jira", response_model=JiraAppOut)
def get_jira_app(apps: AppSettingsService = Depends(get_app_settings_service)) -> JiraAppOut:
    return JiraAppOut(**asdict(apps.jira()))


@router.put("/apps/jira", response_model=JiraAppOut)
def save_jira_app(
    body: JiraAppUpdate,
    admin: UserDTO = Depends(require_admin),
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> JiraAppOut:
    """The answer never contains the secret."""
    try:
        saved = apps.save_jira(
            enabled=body.enabled,
            client_id=body.client_id,
            client_secret=body.client_secret,
            user_id=admin.id,
        )
    except AppSettingsInvalidError as error:
        raise HTTPException(422, str(error))
    return JiraAppOut(**asdict(saved))
