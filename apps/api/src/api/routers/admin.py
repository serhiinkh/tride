from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from api.auth.admin import require_admin
from api.dependencies import get_usage_service
from api.schemas import UsageProjectOut, UsageReportOut
from api.services.usage_service import UsageService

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
