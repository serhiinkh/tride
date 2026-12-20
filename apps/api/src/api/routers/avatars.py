from uuid import UUID
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from api.schemas import AvatarOut
from api.auth.cookie import current_user
from api.auth.membership import MemberContext, Role, require_project_member
from api.dependencies import get_avatar_service
from api.services.avatar_service import AvatarService, InvalidAvatarError, MAX_UPLOAD_BYTES
from engine.dto import UserDTO

router = APIRouter(tags=["avatars"])


def save(service: AvatarService, kind: str, owner_id: UUID, file: UploadFile | None) -> AvatarOut:
    try:
        data = file.file.read(MAX_UPLOAD_BYTES + 1) if file else None
        return AvatarOut(avatar_url=service.update(kind, owner_id, data))
    except InvalidAvatarError as exc:
        raise HTTPException(422, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, "Avatar not found") from exc


@router.post("/v1/me/avatar", response_model=AvatarOut)
def upload_user(
    file: UploadFile = File(...),
    user: UserDTO = Depends(current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    return save(service, "users", user.id, file)


@router.delete("/v1/me/avatar", response_model=AvatarOut)
def remove_user(
    user: UserDTO = Depends(current_user), service: AvatarService = Depends(get_avatar_service)
):
    return save(service, "users", user.id, None)


@router.post("/v1/projects/{project_id}/avatar", response_model=AvatarOut)
def upload_project(
    file: UploadFile = File(...),
    member: MemberContext = Depends(require_project_member(Role.owner)),
    service: AvatarService = Depends(get_avatar_service),
):
    return save(service, "projects", member.project_id, file)


@router.delete("/v1/projects/{project_id}/avatar", response_model=AvatarOut)
def remove_project(
    member: MemberContext = Depends(require_project_member(Role.owner)),
    service: AvatarService = Depends(get_avatar_service),
):
    return save(service, "projects", member.project_id, None)


def image(
    service: AvatarService, kind: str, owner_id: UUID, version: UUID, viewer: UUID, request: Request
):
    try:
        data = service.read(kind, owner_id, version.hex, viewer)
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(404, "Avatar not found") from exc
    etag = f'"{version.hex}"'
    headers = {
        "Cache-Control": "private, max-age=300",
        "ETag": etag,
        "Vary": "Cookie",
        "X-Content-Type-Options": "nosniff",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type="image/webp", headers=headers)


@router.get("/v1/users/{user_id}/avatar/{version}")
def user_image(
    user_id: UUID,
    version: UUID,
    request: Request,
    user: UserDTO = Depends(current_user),
    service: AvatarService = Depends(get_avatar_service),
):
    return image(service, "users", user_id, version, user.id, request)


@router.get("/v1/projects/{project_id}/avatar/{version}")
def project_image(
    version: UUID,
    request: Request,
    member: MemberContext = Depends(require_project_member()),
    service: AvatarService = Depends(get_avatar_service),
):
    return image(service, "projects", member.project_id, version, member.user.id, request)
