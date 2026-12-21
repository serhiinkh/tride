from __future__ import annotations

import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote
from uuid import UUID

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import (
    get_connected_source_browser_service,
    get_connected_source_service,
    get_project_member_repository,
)
from api.schemas import (
    AttachmentOut,
    ConnectedSourceBrowserOut,
    ConnectedSourceFileEntryOut,
    ConnectedSourceItemOut,
    ConnectedSourceOut,
    ConnectorAuthorizeOut,
    FileOut,
    GoogleDriveCreateSourcesRequest,
    GoogleDriveExchangeCodeOut,
    GoogleDriveExchangeCodeRequest,
    GoogleDrivePickerConfigOut,
    GoogleDriveAuthorizeRequest,
)
from api.services import (
    ConnectedSourceBrowserNotFoundError,
    ConnectedSourceBrowserService,
)
from engine.config import get_settings
from engine.connectors import GoogleDriveProvider
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.repositories import ProjectMemberRepository
from engine.services import (
    ConnectedSourceConfigurationError,
    ConnectedSourceDTO,
    ConnectedSourceItemNotFoundError,
    ConnectedSourceNotFoundError,
    ConnectedSourceOwnerRemovedError,
    ConnectedSourceService,
    ConnectedSourceSyncError,
)

router = APIRouter(
    prefix="/v1/projects/{project_id}/connected-sources",
    tags=["connected sources"],
)

callback_router = APIRouter(prefix="/v1/connectors", tags=["connected sources"])

# Binds the Google consent round trip to the browser that started it, so a
# consent link started by someone else cannot attach the victim's Drive to the
# initiator's project (OAuth CSRF). SameSite=Lax because the return from
# Google is a cross-site top-level navigation; the Strict session cookie is
# not sent on it.
CONNECTOR_NONCE_COOKIE = "tride_connector_nonce"
CONNECTOR_NONCE_PATH = "/v1/connectors"
CONNECTOR_STATE_MINUTES = 20


@router.get("", response_model=list[ConnectedSourceOut])
def list_connected_sources(
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> list[ConnectedSourceOut]:
    return [_to_out(dto) for dto in sources.list(member.project_id)]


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
        source=_to_out(dto.source),
        current_folder=_item_to_out(dto.current_folder) if dto.current_folder else None,
        breadcrumbs=[_item_to_out(item) for item in dto.breadcrumbs],
        folders=[_item_to_out(item) for item in dto.folders],
        file_entries=[
            ConnectedSourceFileEntryOut(
                item=_item_to_out(entry.item),
                file=_file_dto_to_out(entry.file),
            )
            for entry in dto.file_entries
        ],
        files=[_file_dto_to_out(file) for file in dto.files],
    )


@router.get("/google-drive/picker-config", response_model=GoogleDrivePickerConfigOut)
def google_drive_picker_config(
    _: MemberContext = Depends(require_project_member()),
) -> GoogleDrivePickerConfigOut:
    settings = get_settings()
    missing = [
        name
        for name, value in (
            ("GOOGLE_DRIVE_CLIENT_ID", settings.google_drive_client_id),
            ("GOOGLE_DRIVE_PICKER_API_KEY", settings.google_drive_picker_api_key),
            ("GCP_PROJECT_ID", settings.gcp_project_id),
        )
        if not value
    ]
    if missing:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Google Drive Picker is not configured: {', '.join(missing)}",
        )
    return GoogleDrivePickerConfigOut(
        client_id=settings.google_drive_client_id,
        api_key=settings.google_drive_picker_api_key,
        app_id=settings.gcp_project_id,
        scope="https://www.googleapis.com/auth/drive.readonly",
    )


@router.post("/google-drive/exchange-code", response_model=GoogleDriveExchangeCodeOut)
def exchange_google_drive_code(
    body: GoogleDriveExchangeCodeRequest,
    member: MemberContext = Depends(require_project_member()),
) -> GoogleDriveExchangeCodeOut:
    try:
        credentials = GoogleDriveProvider().exchange_code(body.code, redirect_uri="postmessage")
    except Exception as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Google Drive authorization failed: {exc}",
        )
    return GoogleDriveExchangeCodeOut(
        access_token=str(credentials["access_token"]),
        expires_at=credentials.get("expires_at"),
        credential_token=_encode_credential_token(
            {
                "project_id": str(member.project_id),
                "user_id": str(member.user.id),
                "encrypted_credentials": encrypt_text(_json_dumps(credentials)),
            }
        ),
    )


@router.post("/google-drive/sources", response_model=list[ConnectedSourceOut])
def create_google_drive_sources(
    body: GoogleDriveCreateSourcesRequest,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> list[ConnectedSourceOut]:
    try:
        payload = _decode_credential_token(body.credential_token)
        project_id = UUID(str(payload["project_id"]))
        user_id = UUID(str(payload["user_id"]))
        if project_id != member.project_id or user_id != member.user.id:
            raise ValueError("credential token does not match project or user")
        credentials = _json_loads(decrypt_text(str(payload["encrypted_credentials"])))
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
    return [_to_out(dto) for dto in rows]


@router.post("/google-drive/authorize", response_model=ConnectorAuthorizeOut)
def authorize_google_drive(
    body: GoogleDriveAuthorizeRequest,
    response: Response,
    member: MemberContext = Depends(require_project_member()),
) -> ConnectorAuthorizeOut:
    nonce = secrets.token_urlsafe(32)
    state = _encode_state(
        {
            "project_id": str(member.project_id),
            "user_id": str(member.user.id),
            "root_external_id": body.folder_id,
            "root_name": body.folder_name,
            "nonce": nonce,
        }
    )
    try:
        url = GoogleDriveProvider().authorization_url(state=state)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Google Drive connector is not configured: {exc}",
        )
    response.set_cookie(
        key=CONNECTOR_NONCE_COOKIE,
        value=nonce,
        max_age=CONNECTOR_STATE_MINUTES * 60,
        httponly=True,
        secure=get_settings().jwt_cookie_secure,
        samesite="lax",
        path=CONNECTOR_NONCE_PATH,
    )
    return ConnectorAuthorizeOut(authorization_url=url)


@router.post("/{source_id}/sync", response_model=ConnectedSourceOut)
def sync_connected_source(
    source_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
) -> ConnectedSourceOut:
    try:
        return _to_out(sources.enqueue_sync(member.project_id, source_id))
    except ConnectedSourceNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source not found")
    except ConnectedSourceOwnerRemovedError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))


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
            ignored_by_user_id=member.user.id,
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
        sources.disconnect(member.project_id, source_id)
    except ConnectedSourceNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connected source not found")


@callback_router.get("/google-drive/callback")
def google_drive_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    nonce_cookie: str | None = Cookie(default=None, alias=CONNECTOR_NONCE_COOKIE),
    sources: ConnectedSourceService = Depends(get_connected_source_service),
    members: ProjectMemberRepository = Depends(get_project_member_repository),
) -> RedirectResponse:
    settings = get_settings()
    settings_url = f"{settings.web_base_url.rstrip('/')}/projects"
    if error:
        return RedirectResponse(f"{settings_url}?connector_error={quote(error, safe='')}")
    if not code or not state:
        return RedirectResponse(f"{settings_url}?connector_error=missing_oauth_response")

    try:
        payload = _decode_state(state)
        project_id = UUID(str(payload["project_id"]))
        user_id = UUID(str(payload["user_id"]))
        root_external_id = str(payload["root_external_id"])
        root_name = payload.get("root_name")
        state_nonce = str(payload["nonce"])
    except Exception:
        return _clear_nonce(RedirectResponse(f"{settings_url}?connector_error=invalid_state"))

    if not nonce_cookie or not hmac.compare_digest(nonce_cookie, state_nonce):
        return _clear_nonce(RedirectResponse(f"{settings_url}?connector_error=invalid_state"))

    if members.find(project_id, user_id) is None:
        return _clear_nonce(RedirectResponse(f"{settings_url}?connector_error=project_not_found"))

    try:
        credentials = GoogleDriveProvider().exchange_code(code)
        sources.create_google_drive_source(
            project_id=project_id,
            owner_user_id=user_id,
            root_external_id=root_external_id,
            root_name=str(root_name) if root_name else None,
            credentials=credentials,
        )
    except (
        ConnectedSourceConfigurationError,
        ConnectedSourceSyncError,
        Exception,
    ):
        return _clear_nonce(
            RedirectResponse(
                f"{settings.web_base_url.rstrip('/')}/projects/{project_id}/settings/sources"
                "?connector_error=google_drive"
            )
        )

    return _clear_nonce(
        RedirectResponse(
            f"{settings.web_base_url.rstrip('/')}/projects/{project_id}/settings/sources"
            "?connected_source=google_drive"
        )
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


def _to_out(dto: ConnectedSourceDTO) -> ConnectedSourceOut:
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


def _file_dto_to_out(dto) -> FileOut:
    return FileOut(
        id=dto.id,
        project_id=dto.project_id,
        folder_id=dto.folder_id,
        folder_path=dto.folder_path,
        folder_display_path=dto.folder_display_path,
        filename=dto.filename,
        mime_type=dto.mime_type,
        byte_size=dto.byte_size,
        sha256=dto.sha256,
        source_type=dto.source_type,
        source_provider=dto.source_provider,
        external_id=dto.external_id,
        created_at=dto.created_at,
        archived_at=dto.archived_at,
        tags=dto.tags,
        attachments=[
            AttachmentOut(
                id=a.id,
                store_id=a.store_id,
                status=a.status,
                attributes=a.attributes,
                chunking_strategy=a.chunking_strategy,
                pending_chunk_count=a.pending_chunk_count,
                error=a.error,
                summary=a.summary,
                label=a.label,
                summary_error=a.summary_error,
                created_at=a.created_at,
                completed_at=a.completed_at,
            )
            for a in dto.attachments
        ],
    )


def _encode_state(payload: dict[str, Any]) -> str:
    settings = get_settings()
    secret = settings.connector_token_secret or settings.jwt_secret or "tride-local-oauth-state"
    return jwt.encode(
        {
            **payload,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=CONNECTOR_STATE_MINUTES),
        },
        secret,
        algorithm="HS256",
    )


def _decode_state(token: str) -> dict[str, Any]:
    settings = get_settings()
    secret = settings.connector_token_secret or settings.jwt_secret or "tride-local-oauth-state"
    return jwt.decode(token, secret, algorithms=["HS256"])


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
