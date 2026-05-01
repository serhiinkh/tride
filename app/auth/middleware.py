from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.api_key import lookup_prefix, verify_key
from app.db import get_session
from app.models import ApiKey

_bearer = HTTPBearer(auto_error=False)


def auth_dependency(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> UUID:
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")

    full = creds.credentials
    prefix = lookup_prefix(full)
    candidates = session.execute(
        select(ApiKey).where(ApiKey.prefix == prefix)
    ).scalars().all()
    for k in candidates:
        if verify_key(full, k.hashed_key):
            request.state.workspace_id = k.workspace_id
            return k.workspace_id
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid api key")
