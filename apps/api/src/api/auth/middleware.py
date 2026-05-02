from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api.dependencies import get_api_key_repository
from engine.auth.api_key import lookup_prefix, verify_key
from engine.repositories import ApiKeyRepository

_bearer = HTTPBearer(auto_error=False)


def auth_dependency(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    api_keys: ApiKeyRepository = Depends(get_api_key_repository),
) -> UUID:
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")

    full = creds.credentials
    prefix = lookup_prefix(full)
    for k in api_keys.list_by_prefix(prefix):
        if verify_key(full, k.hashed_key):
            request.state.workspace_id = k.workspace_id
            return k.workspace_id
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid api key")
