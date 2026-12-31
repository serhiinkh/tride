"""Every person connects their own Jira account. Opened in a popup, like Google Drive."""

from __future__ import annotations

import hmac
import logging
from dataclasses import asdict
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Query, status
from fastapi.responses import RedirectResponse

from api.auth.cookie import current_user
from api.connector_consent import (
    CONNECTOR_NONCE_COOKIE,
    CONNECTOR_NONCE_PATH,
    consent_redirect,
    decode_state,
)
from api.dependencies import (
    get_app_settings_service,
    get_jira_account_service,
    get_jira_provider,
    get_user_repository,
)
from api.schemas import JiraAccountOut
from engine.connectors.jira import JiraProvider
from engine.dto import UserDTO
from engine.repositories import UserRepository
from engine.services import AppSettingsService, JiraAccountService, JiraSiteMissingError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/connectors/jira", tags=["connected accounts"])


@router.get("", response_model=JiraAccountOut)
def get_jira_account(
    user: UserDTO = Depends(current_user),
    accounts: JiraAccountService = Depends(get_jira_account_service),
) -> JiraAccountOut:
    return JiraAccountOut(**asdict(accounts.state(user.id)))


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_jira_account(
    user: UserDTO = Depends(current_user),
    accounts: JiraAccountService = Depends(get_jira_account_service),
) -> None:
    accounts.disconnect(user.id)


@router.get("/connect", include_in_schema=False)
def connect_jira_account(
    user: UserDTO = Depends(current_user),
    apps: AppSettingsService = Depends(get_app_settings_service),
    jira: JiraProvider = Depends(get_jira_provider),
) -> RedirectResponse:
    if not apps.jira_is_on():
        return _done("not_configured")
    try:
        return consent_redirect(jira, {"purpose": "jira", "user_id": str(user.id)})
    except Exception:
        log.warning("could not start the Jira sign-in", exc_info=True)
        return _done("not_configured")


@router.get("/callback", include_in_schema=False)
def jira_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    nonce_cookie: str | None = Cookie(default=None, alias=CONNECTOR_NONCE_COOKIE),
    users: UserRepository = Depends(get_user_repository),
    apps: AppSettingsService = Depends(get_app_settings_service),
    accounts: JiraAccountService = Depends(get_jira_account_service),
) -> RedirectResponse:
    """The session cookie is not sent here, because the request comes from Atlassian. The
    signed state names the person, and the nonce cookie proves that it is the same browser."""
    try:
        payload = decode_state(state or "")
        user_id = UUID(str(payload["user_id"]))
        nonce = str(payload["nonce"])
        is_jira = payload.get("purpose") == "jira"
    except Exception:
        return _done("invalid_state")
    if not is_jira or not nonce_cookie or not hmac.compare_digest(nonce_cookie, nonce):
        return _done("invalid_state")
    if error:
        return _done("cancelled" if error == "access_denied" else "denied")
    if not code or users.find_by_id(user_id) is None:
        return _done("invalid_state")
    if not apps.jira_is_on():
        return _done("not_configured")
    try:
        accounts.connect(user_id, code)
    except JiraSiteMissingError:
        return _done("no_site")
    except Exception:
        log.warning("could not connect a Jira account", exc_info=True)
        return _done("exchange_failed")
    return _done(None)


def _done(reason: str | None) -> RedirectResponse:
    """The popup's landing page in the web app."""
    params = {"status": "error", "reason": reason} if reason else {"status": "connected"}
    response = RedirectResponse(
        f"/connectors/jira/done?{urlencode(params)}", status_code=status.HTTP_302_FOUND
    )
    response.delete_cookie(CONNECTOR_NONCE_COOKIE, path=CONNECTOR_NONCE_PATH)
    return response
