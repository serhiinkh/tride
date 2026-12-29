from __future__ import annotations

import hmac
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse

from api.auth.cookie import (
    DRIVE_GRANT_COOKIE,
    clear_drive_grant_cookie,
    set_drive_grant_cookie,
)
from api.auth.membership import MemberContext, Role, require_project_member
from api.connector_consent import (
    CONNECTOR_NONCE_COOKIE,
    CONNECTOR_NONCE_PATH,
    consent_redirect,
    decode_state,
    groups_done_url,
)
from api.dependencies import (
    get_app_settings_service,
    get_connected_source_browser_service,
    get_connected_source_service,
    get_google_drive_provider,
    get_google_groups_provider,
    get_google_groups_service,
    get_project_member_repository,
    get_user_repository,
)
from api.routers.projects.file_out import file_out
from api.schemas import (
    ConnectedSourceBrowserOut,
    ConnectedSourceFileEntryOut,
    ConnectedSourceItemOut,
    ConnectedSourceOut,
    GoogleDriveCreateSourcesRequest,
    GoogleDriveFolderOut,
    GoogleDriveFolderPageOut,
    GoogleDriveStatusOut,
)
from api.services import (
    ConnectedSourceBrowserNotFoundError,
    ConnectedSourceBrowserService,
)
from engine.config import get_settings
from engine.connectors import (
    GoogleDriveProvider,
    GoogleGroupsAPIOffError,
    GoogleGroupsForbiddenError,
    GoogleGroupsProvider,
)
from engine.connectors.google_drive import GoogleDriveAPIError
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.repositories import ProjectMemberRepository, UserRepository
from engine.services import (
    Actor,
    AppSettingsService,
    ConnectedSourceAppOffError,
    ConnectedSourceDisconnectForbiddenError,
    ConnectedSourceDTO,
    ConnectedSourceItemNotFoundError,
    ConnectedSourceNotFoundError,
    ConnectedSourceOwnerRemovedError,
    ConnectedSourceReconnectError,
    ConnectedSourceService,
    GoogleGroupsService,
    can_disconnect,
    can_reconnect,
)

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/v1/projects/{project_id}/connected-sources",
    tags=["connected sources"],
)

callback_router = APIRouter(prefix="/v1/connectors", tags=["connected sources"])


def _require_google_drive_on(
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> None:
    if not apps.google_drive_is_on():
        raise HTTPException(status.HTTP_409_CONFLICT, "Google Drive is turned off.")


@router.get("", response_model=list[ConnectedSourceOut])
def list_connected_sources(
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
    browser: ConnectedSourceBrowserService = Depends(get_connected_source_browser_service),
) -> list[ConnectedSourceOut]:
    shown = browser.visible_source_ids(member.project_id)
    return [
        _to_out(dto, member).model_copy(update={"in_files": dto.id in shown})
        for dto in sources.list(member.project_id)
    ]


@router.get("/{source_id}/items", response_model=ConnectedSourceBrowserOut)
def list_connected_source_items(
    source_id: UUID,
    parent_item_id: UUID | None = Query(default=None),
    member: MemberContext = Depends(require_project_member()),
    browser: ConnectedSourceBrowserService = Depends(get_connected_source_browser_service),
) -> ConnectedSourceBrowserOut:
    try:
        dto = browser.list_items(
            project_id=member.project_id,
            source_id=source_id,
            parent_item_id=parent_item_id,
        )
    except ConnectedSourceBrowserNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source item not found")
    return ConnectedSourceBrowserOut(
        source=_to_out(dto.source, member),
        current_folder=_item_to_out(dto.current_folder) if dto.current_folder else None,
        breadcrumbs=[_item_to_out(item) for item in dto.breadcrumbs],
        folders=[_item_to_out(item) for item in dto.folders],
        file_entries=[
            ConnectedSourceFileEntryOut(
                item=_item_to_out(entry.item),
                file=file_out(entry.file),
            )
            for entry in dto.file_entries
        ],
        files=[file_out(file) for file in dto.files],
    )


@router.get("/google-drive/status", response_model=GoogleDriveStatusOut)
def google_drive_status(
    member: MemberContext = Depends(require_project_member()),
    apps: AppSettingsService = Depends(get_app_settings_service),
) -> GoogleDriveStatusOut:
    """Whether members can connect folders, and connected folders sync."""
    return GoogleDriveStatusOut(is_on=apps.google_drive_is_on())


@router.get("/google-drive/connect", include_in_schema=False)
def connect_google_drive(
    member: MemberContext = Depends(require_project_member()),
    apps: AppSettingsService = Depends(get_app_settings_service),
    drive: GoogleDriveProvider = Depends(get_google_drive_provider),
) -> RedirectResponse:
    """Start Google Drive consent in the popup the folder browser opened
    (SI-006). Google returns to `/v1/connectors/google-drive/callback`."""
    if not apps.google_drive_is_on():
        return RedirectResponse(_done_url(member.project_id, "error", "not_configured"))
    try:
        return consent_redirect(
            drive, {"project_id": str(member.project_id), "user_id": str(member.user.id)}
        )
    except Exception:
        return RedirectResponse(_done_url(member.project_id, "error", "not_configured"))


@router.get(
    "/google-drive/folders",
    response_model=GoogleDriveFolderPageOut,
    dependencies=[Depends(_require_google_drive_on)],
)
def list_google_drive_folders(
    location: str = Query(default="my_drive", max_length=32),
    parent_id: str | None = Query(default=None, max_length=200),
    q: str | None = Query(default=None, max_length=200),
    page_token: str | None = Query(default=None, max_length=2000),
    member: MemberContext = Depends(require_project_member()),
    grant: str | None = Cookie(default=None, alias=DRIVE_GRANT_COOKIE),
    drive: GoogleDriveProvider = Depends(get_google_drive_provider),
) -> GoogleDriveFolderPageOut:
    """Folders for the in-app browser, read with the Drive access the user
    just granted in the popup."""
    credentials = _grant_credentials(grant, member)
    try:
        folders, next_page_token = drive.list_folders(
            credentials=credentials,
            location=location,
            parent_id=parent_id or None,
            query=q or None,
            page_token=page_token or None,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except GoogleDriveAPIError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Google Drive could not be read.")
    return GoogleDriveFolderPageOut(
        folders=[
            GoogleDriveFolderOut(
                id=f.id, name=f.name, is_folder=f.is_folder, shared_drive=f.shared_drive
            )
            for f in folders
        ],
        next_page_token=next_page_token,
    )


@router.post(
    "/google-drive/sources",
    response_model=list[ConnectedSourceOut],
    dependencies=[Depends(_require_google_drive_on)],
)
def create_google_drive_sources(
    body: GoogleDriveCreateSourcesRequest,
    response: Response,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
    grant: str | None = Cookie(default=None, alias=DRIVE_GRANT_COOKIE),
) -> list[ConnectedSourceOut]:
    credentials = _grant_credentials(grant, member)
    try:
        rows = sources.create_google_drive_sources(
            project_id=member.project_id,
            owner_user_id=member.user.id,
            folders=[(folder.id, folder.name) for folder in body.folders],
            credentials=credentials,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Could not create Google Drive source: {exc}",
        )
    clear_drive_grant_cookie(response)
    return [_to_out(dto, member) for dto in rows]


@router.delete("/google-drive/grant", status_code=status.HTTP_204_NO_CONTENT)
def cancel_google_drive_grant(
    response: Response,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
    grant: str | None = Cookie(default=None, alias=DRIVE_GRANT_COOKIE),
) -> None:
    """The folder browser was closed without connecting, so end the Drive access
    the user just granted. Does nothing without a grant for this project."""
    try:
        credentials = _grant_credentials(grant, member)
    except HTTPException:
        return
    sources.release_unused_google_drive_access(user_id=member.user.id, credentials=credentials)
    clear_drive_grant_cookie(response)


@router.post("/{source_id}/sync", response_model=ConnectedSourceOut)
def sync_connected_source(
    source_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> ConnectedSourceOut:
    try:
        return _to_out(sources.enqueue_sync(member.project_id, source_id), member)
    except ConnectedSourceNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source not found")
    except (ConnectedSourceOwnerRemovedError, ConnectedSourceAppOffError) as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))


@router.post(
    "/{source_id}/reconnect",
    response_model=ConnectedSourceOut,
    dependencies=[Depends(_require_google_drive_on)],
)
def reconnect_connected_source(
    source_id: UUID,
    response: Response,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
    grant: str | None = Cookie(default=None, alias=DRIVE_GRANT_COOKIE),
) -> ConnectedSourceOut:
    """Continue a source that stopped syncing, with the Drive access the user just
    granted in the popup."""
    credentials = _grant_credentials(grant, member)
    try:
        dto = sources.reconnect_google_drive_source(
            member.project_id,
            source_id,
            user_id=member.user.id,
            is_project_owner=member.role == Role.owner,
            credentials=credentials,
        )
    except ConnectedSourceNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source not found")
    except ConnectedSourceReconnectError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except GoogleDriveAPIError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Google Drive could not be read.")
    clear_drive_grant_cookie(response)
    return _to_out(dto, member)


@router.post(
    "/{source_id}/items/{item_id}/ignore",
    status_code=status.HTTP_204_NO_CONTENT,
)
def ignore_connected_source_item(
    source_id: UUID,
    item_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> None:
    try:
        sources.ignore_item(
            project_id=member.project_id,
            source_id=source_id,
            item_id=item_id,
            actor=Actor.web(member.user.id),
        )
    except (ConnectedSourceNotFoundError, ConnectedSourceItemNotFoundError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source item not found")


@router.post(
    "/{source_id}/items/{item_id}/restore",
    status_code=status.HTTP_204_NO_CONTENT,
)
def restore_connected_source_item(
    source_id: UUID,
    item_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> None:
    try:
        sources.restore_item(
            project_id=member.project_id,
            source_id=source_id,
            item_id=item_id,
            actor=Actor.web(member.user.id),
        )
    except (ConnectedSourceNotFoundError, ConnectedSourceItemNotFoundError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source item not found")


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_connected_source(
    source_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> None:
    try:
        sources.disconnect(
            member.project_id,
            source_id,
            actor=Actor.web(member.user.id),
            is_project_owner=member.role == Role.owner,
        )
    except ConnectedSourceNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source not found")
    except ConnectedSourceDisconnectForbiddenError as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e))


@callback_router.get("/google-drive/callback")
def google_drive_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    nonce_cookie: str | None = Cookie(default=None, alias=CONNECTOR_NONCE_COOKIE),
    members: ProjectMemberRepository = Depends(get_project_member_repository),
    drive: GoogleDriveProvider = Depends(get_google_drive_provider),
    users: UserRepository = Depends(get_user_repository),
    groups: GoogleGroupsService = Depends(get_google_groups_service),
    google_groups: GoogleGroupsProvider = Depends(get_google_groups_provider),
) -> RedirectResponse:
    """Finish consent in the popup. The Drive credentials go into a short-lived
    HttpOnly grant cookie that the folder browser's requests carry, and the
    popup lands on a page that notifies the app and closes."""
    try:
        payload = decode_state(state or "")
        if payload.get("purpose") == "groups":
            return _clear_nonce(
                _finish_groups(payload, code, error, nonce_cookie, users, groups, google_groups)
            )
        project_id = UUID(str(payload["project_id"]))
        user_id = UUID(str(payload["user_id"]))
        state_nonce = str(payload["nonce"])
    except Exception:
        return _clear_nonce(RedirectResponse(_done_url(None, "error", "invalid_state")))
    if error:
        reason = "cancelled" if error == "access_denied" else "denied"
        return _clear_nonce(RedirectResponse(_done_url(project_id, "error", reason)))
    if not code or not nonce_cookie or not hmac.compare_digest(nonce_cookie, state_nonce):
        return _clear_nonce(RedirectResponse(_done_url(project_id, "error", "invalid_state")))
    if members.find(project_id, user_id) is None:
        return _clear_nonce(RedirectResponse(_done_url(project_id, "error", "not_member")))
    try:
        credentials = drive.exchange_code(code)
    except Exception:
        return _clear_nonce(RedirectResponse(_done_url(project_id, "error", "exchange_failed")))

    grant = _encode_credential_token(
        {
            "project_id": str(project_id),
            "user_id": str(user_id),
            "encrypted_credentials": encrypt_text(_json_dumps(credentials)),
        }
    )
    response = RedirectResponse(_done_url(project_id, "connected"))
    set_drive_grant_cookie(response, grant)
    return _clear_nonce(response)


def _finish_groups(
    payload: dict[str, Any],
    code: str | None,
    error: str | None,
    nonce_cookie: str | None,
    users: UserRepository,
    groups: GoogleGroupsService,
    google: GoogleGroupsProvider,
) -> RedirectResponse:
    if error:
        reason = "cancelled" if error == "access_denied" else "denied"
        return RedirectResponse(groups_done_url("error", reason))
    if not code or not nonce_cookie or not hmac.compare_digest(nonce_cookie, str(payload["nonce"])):
        return RedirectResponse(groups_done_url("error", "invalid_state"))
    user = users.find_by_id(UUID(str(payload["user_id"])))
    if user is None or not user.is_admin:
        return RedirectResponse(groups_done_url("error", "not_admin"))
    try:
        groups.connect(google.exchange_code(code), user_id=user.id)
    except GoogleGroupsAPIOffError:
        return RedirectResponse(groups_done_url("error", "api_off"))
    except GoogleGroupsForbiddenError:
        return RedirectResponse(groups_done_url("error", "no_group_access"))
    except Exception:
        log.warning("could not connect Google groups", exc_info=True)
        return RedirectResponse(groups_done_url("error", "exchange_failed"))
    return RedirectResponse(groups_done_url("connected"))


def _done_url(project_id: UUID | None, outcome: str, reason: str | None = None) -> str:
    """The popup's landing page in the web app (`/connectors/google-drive/done`)."""
    params = {"status": outcome}
    if project_id is not None:
        params["project"] = str(project_id)
    if reason:
        params["reason"] = reason
    return f"/connectors/google-drive/done?{urlencode(params)}"


def _grant_credentials(grant: str | None, member: MemberContext) -> dict[str, Any]:
    """Drive credentials from the grant cookie, bound to this user and project.
    401 tells the browser to open the consent popup again."""
    try:
        payload = _decode_credential_token(grant or "")
        if (
            UUID(str(payload["project_id"])) != member.project_id
            or UUID(str(payload["user_id"])) != member.user.id
        ):
            raise ValueError("grant belongs to another user or project")
        return _json_loads(decrypt_text(str(payload["encrypted_credentials"])))
    except Exception:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Google Drive access is needed. Connect again."
        )


def _clear_nonce(response: RedirectResponse) -> RedirectResponse:
    response.delete_cookie(
        key=CONNECTOR_NONCE_COOKIE,
        path=CONNECTOR_NONCE_PATH,
        httponly=True,
        secure=get_settings().jwt_cookie_secure,
        samesite="lax",
    )
    return response


def _to_out(dto: ConnectedSourceDTO, member: MemberContext) -> ConnectedSourceOut:
    return ConnectedSourceOut(
        id=dto.id,
        project_id=dto.project_id,
        provider=dto.provider,
        display_name=dto.display_name,
        status=dto.status,
        root_external_id=dto.root_external_id,
        root_name=dto.root_name,
        scopes=dto.scopes,
        last_sync_at=dto.last_sync_at,
        next_sync_at=dto.next_sync_at,
        last_error=dto.last_error,
        can_disconnect=can_disconnect(
            dto, user_id=member.user.id, is_project_owner=member.role == Role.owner
        ),
        can_reconnect=can_reconnect(
            dto, user_id=member.user.id, is_project_owner=member.role == Role.owner
        ),
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )


def _item_to_out(dto) -> ConnectedSourceItemOut:
    return ConnectedSourceItemOut(
        id=dto.id,
        connected_source_id=dto.connected_source_id,
        project_id=dto.project_id,
        file_id=dto.file_id,
        item_type=dto.item_type,
        external_id=dto.external_id,
        parent_external_id=dto.parent_external_id,
        name=dto.name,
        display_path=dto.display_path,
        provider_mime_type=dto.provider_mime_type,
        content_mime_type=dto.content_mime_type,
        sync_status=dto.sync_status,
        last_error=dto.last_error,
        trashed=dto.trashed,
        ignored_at=dto.ignored_at,
        ignored_by_user_id=dto.ignored_by_user_id,
        provider_metadata=dto.provider_metadata,
        last_seen_at=dto.last_seen_at,
        last_synced_at=dto.last_synced_at,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )


def _encode_credential_token(payload: dict[str, Any]) -> str:
    settings = get_settings()
    secret = settings.connector_token_secret or settings.jwt_secret or "tride-local-connector-token"
    return jwt.encode(
        {
            **payload,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        secret,
        algorithm="HS256",
    )


def _decode_credential_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    secret = settings.connector_token_secret or settings.jwt_secret or "tride-local-connector-token"
    return jwt.decode(token, secret, algorithms=["HS256"])


def _json_dumps(value: dict[str, Any]) -> str:
    return json.dumps(value)


def _json_loads(value: str) -> dict[str, Any]:
    data = json.loads(value)
    if not isinstance(data, dict):
        raise ValueError("invalid credentials")
    return data
