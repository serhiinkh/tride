"""The Jira projects that a Tride project reads.

Every member connects their own account under `/v1/connectors/jira`. The routes that add or remove
a Jira project change it for everybody, so they can get their own rule for roles later."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import StringConstraints

from api.auth.membership import MemberContext, Role, require_project_member
from api.dependencies import get_jira_source_service
from api.schemas import (
    JiraProjectOut,
    JiraProjectsAdd,
    JiraSourcesOut,
    JiraTicketOut,
    JiraTicketPageOut,
    JiraTicketTextOut,
)
from engine.connectors.jira import (
    JiraAccessEndedError,
    JiraAPIError,
    JiraBusyError,
    JiraConfigurationError,
)
from engine.services import (
    JiraAccountMissingError,
    JiraOffError,
    JiraSourceForbiddenError,
    JiraSourceNotFoundError,
    JiraSourceService,
)

router = APIRouter(prefix="/v1/projects/{project_id}/jira", tags=["jira"])


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except JiraSourceNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Jira project not found")
    except JiraSourceForbiddenError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    except (
        JiraOffError,
        JiraConfigurationError,
        JiraAccountMissingError,
        JiraAccessEndedError,
    ) as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error))
    except JiraBusyError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Jira is busy. Try again in a minute."
        )
    except (JiraAPIError, httpx.HTTPError):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Jira could not be read.")


@router.get("", response_model=JiraSourcesOut)
def list_jira_sources(
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> JiraSourcesOut:
    dto = jira.overview(
        member.project_id, user_id=member.user.id, is_project_owner=member.role == Role.owner
    )
    return JiraSourcesOut(**asdict(dto))


@router.get("/projects", response_model=list[JiraProjectOut])
def list_jira_projects(
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> list[JiraProjectOut]:
    """What the caller's own Jira account can open."""
    with _errors():
        return [
            JiraProjectOut(**asdict(dto))
            for dto in jira.available(member.project_id, member.user.id)
        ]


@router.post("/sources", status_code=status.HTTP_204_NO_CONTENT)
def add_jira_projects(
    body: JiraProjectsAdd,
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> None:
    with _errors():
        jira.add(member.project_id, member.user.id, [(p.site_id, p.id) for p in body.projects])


@router.post("/sources/{source_id}/sync", status_code=status.HTTP_204_NO_CONTENT)
def sync_jira_project(
    source_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> None:
    with _errors():
        jira.sync_now(member.project_id, source_id, member.user.id)


@router.get("/sources/{source_id}/tickets", response_model=list[JiraTicketOut])
def list_jira_tickets(
    source_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> list[JiraTicketOut]:
    """Tickets that the caller can see in Jira, the newest first."""
    with _errors():
        return [
            JiraTicketOut(**asdict(dto))
            for dto in jira.tickets(
                member.project_id, source_id, member.user.id, limit=limit, offset=offset
            )
        ]


@router.get("/ticket-links", response_model=dict[str, UUID])
def find_jira_tickets(
    key: list[Annotated[str, StringConstraints(max_length=100)]] = Query(max_length=100),
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> dict[str, UUID]:
    """The ticket behind each key such as `SHOP-12`. Keys of no ticket that the caller can see are
    left out."""
    found = jira.tickets_by_key(member.project_id, key)
    return {name: ticket.id for name, ticket in found.items()}


@router.get("/tickets/{ticket_id}", response_model=JiraTicketPageOut)
def get_jira_ticket(
    ticket_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> JiraTicketPageOut:
    """What Tride saved about a ticket, with the tickets and files that belong to it."""
    with _errors():
        return JiraTicketPageOut(**asdict(jira.ticket(member.project_id, ticket_id)))


@router.get("/tickets/{ticket_id}/text", response_model=JiraTicketTextOut)
def get_jira_ticket_text(
    ticket_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> JiraTicketTextOut:
    """Description and comments, read from Jira now with the caller's own account."""
    with _errors():
        return JiraTicketTextOut(
            **asdict(jira.ticket_text(member.project_id, ticket_id, member.user.id))
        )


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_jira_project(
    source_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    jira: JiraSourceService = Depends(get_jira_source_service),
) -> None:
    with _errors():
        jira.remove(
            member.project_id,
            source_id,
            user_id=member.user.id,
            is_project_owner=member.role == Role.owner,
        )
