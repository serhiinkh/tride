"""Google's consent page in a popup, for folders in a project and for groups."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import jwt
from fastapi import status
from fastapi.responses import RedirectResponse

from engine.config import get_settings
from engine.connectors.google_drive import GoogleAccess

# Binds the Google consent round trip to the browser that started it, so a
# consent link started by someone else cannot attach the victim's Drive to the
# initiator's project (OAuth CSRF). SameSite=Lax because the return from
# Google is a cross-site top-level navigation; the Strict session cookie is
# not sent on it.
CONNECTOR_NONCE_COOKIE = "tride_connector_nonce"
CONNECTOR_NONCE_PATH = "/v1/connectors"
CONNECTOR_STATE_MINUTES = 20


def consent_redirect(google: GoogleAccess, state: dict[str, Any]) -> RedirectResponse:
    """The nonce ties the answer to this browser."""
    nonce = secrets.token_urlsafe(32)
    url = google.authorization_url(state=encode_state({**state, "nonce": nonce}))
    response = RedirectResponse(url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=CONNECTOR_NONCE_COOKIE,
        value=nonce,
        max_age=CONNECTOR_STATE_MINUTES * 60,
        httponly=True,
        secure=get_settings().jwt_cookie_secure,
        samesite="lax",
        path=CONNECTOR_NONCE_PATH,
    )
    return response


def groups_done_url(outcome: str, reason: str | None = None) -> str:
    params = {"status": outcome, "for": "groups"}
    if reason:
        params["reason"] = reason
    return f"/connectors/google-drive/done?{urlencode(params)}"


def encode_state(payload: dict[str, Any]) -> str:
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


def decode_state(token: str) -> dict[str, Any]:
    settings = get_settings()
    secret = settings.connector_token_secret or settings.jwt_secret or "tride-local-oauth-state"
    return jwt.decode(token, secret, algorithms=["HS256"])
