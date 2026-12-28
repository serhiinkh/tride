from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from api.auth.admin import require_admin
from api.dependencies import get_app_settings_service, get_usage_service
from api.schemas import (
    GoogleDriveAppOut,
    GoogleDriveAppUpdate,
    UsageProjectOut,
    UsageReportOut,
)
from api.services.usage_service import UsageService
from engine.dto import UserDTO
from engine.services import (
    AppManagedByServerError,
    AppSettingsInvalidError,
    AppSettingsService,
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


@router.get("/usage/projects", response_model=list[UsageProjectOut])
def usage_projects(svc: UsageService = Depends(get_usage_service)) -> list[UsageProjectOut]:
    return [UsageProjectOut.model_validate(project.model_dump()) for project in svc.projects()]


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
