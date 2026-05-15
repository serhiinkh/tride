from __future__ import annotations

from fastapi import HTTPException, status

from engine.models import Project
from engine.repositories import ProjectRepository


def resolve_project_ref_or_404(project_ref: str, projects: ProjectRepository) -> Project:
    project = projects.get_by_ref(project_ref)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return project
