"""JWT issuance and verification for browser sessions.

The token carries `sub` (the user_id as string) and `exp`. We deliberately do
NOT cache user data in the token — every request still does a `users` lookup
so admin/role changes take effect immediately.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt

from engine.config import get_settings

log = logging.getLogger(__name__)

_ALGORITHM = "HS256"
_ephemeral_secret: str | None = None


class InvalidTokenError(Exception):
    """Raised on malformed, expired, or signature-invalid tokens."""


def issue_jwt(user_id: UUID) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_expiry_minutes)).timestamp()),
    }
    return jwt.encode(payload, _secret(), algorithm=_ALGORITHM)


def verify_jwt(token: str) -> UUID:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[_ALGORITHM])
    except jwt.PyJWTError as e:
        raise InvalidTokenError(str(e)) from e
    sub = payload.get("sub")
    if not sub:
        raise InvalidTokenError("token missing 'sub'")
    try:
        return UUID(sub)
    except ValueError as e:
        raise InvalidTokenError(f"token sub is not a UUID: {sub}") from e


def issue_signed(payload: dict, *, audience: str, ttl: timedelta) -> str:
    """Sign a short-lived token for a purpose other than sessions.

    The audience keeps purposes apart: `verify_signed` requires it, and
    session tokens never carry one.
    """
    now = datetime.now(timezone.utc)
    claims = {**payload, "aud": audience, "iat": int(now.timestamp())}
    claims["exp"] = int((now + ttl).timestamp())
    return jwt.encode(claims, _secret(), algorithm=_ALGORITHM)


def verify_signed(token: str, *, audience: str) -> dict:
    try:
        return jwt.decode(token, _secret(), algorithms=[_ALGORITHM], audience=audience)
    except jwt.PyJWTError as e:
        raise InvalidTokenError(str(e)) from e


def _secret() -> str:
    """Returns the configured JWT secret, generating an ephemeral one if unset.

    Ephemeral secrets are fine for local dev (sessions just don't survive
    restarts). In production set JWT_SECRET via env so tokens stay valid across
    deploys.
    """
    global _ephemeral_secret
    s = get_settings().jwt_secret
    if s:
        return s
    if _ephemeral_secret is None:
        _ephemeral_secret = secrets.token_urlsafe(32)
        log.warning(
            "JWT_SECRET is unset; using an ephemeral secret. "
            "Sessions will not survive process restarts. "
            "Set JWT_SECRET in your environment for stable sessions."
        )
    return _ephemeral_secret
