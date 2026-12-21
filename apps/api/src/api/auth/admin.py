from fastapi import Depends, HTTPException, status

from api.auth.cookie import current_user
from engine.dto import UserDTO


def require_admin(user: UserDTO = Depends(current_user)) -> UserDTO:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "system administrator access required")
    return user
