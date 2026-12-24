"""Project brief for the empty chat: overview, label counts, suggested questions."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_project_brief_service
from api.schemas import BriefLabelOut, ProjectBriefOut
from api.services import ProjectBriefDTO, ProjectBriefService

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["brief"],
)


@router.get("/brief", response_model=ProjectBriefOut)
def get_brief(
    member: MemberContext = Depends(require_project_member()),
    svc: ProjectBriefService = Depends(get_project_brief_service),
) -> ProjectBriefOut:
    return _to_out(svc.get(member.project_id))


def _to_out(dto: ProjectBriefDTO) -> ProjectBriefOut:
    return ProjectBriefOut(
        status=dto.status,
        file_count=dto.file_count,
        ready_file_count=dto.ready_file_count,
        labels=[BriefLabelOut(label=item.label, count=item.count) for item in dto.labels],
        title=dto.title,
        overview=dto.overview,
        questions=dto.questions,
        generated_at=dto.generated_at,
        stale=dto.stale,
    )
