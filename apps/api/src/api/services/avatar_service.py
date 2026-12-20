from io import BytesIO
import logging
import warnings
from uuid import UUID, uuid4
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.orm import Session
from api.repositories.avatar_repository import AvatarRepository
from engine.storage import get_file_storage

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 16_000_000
log = logging.getLogger(__name__)


class InvalidAvatarError(ValueError):
    pass


def thumbnail(data: bytes) -> bytes:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise InvalidAvatarError("Choose an image smaller than 2 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise InvalidAvatarError("Choose a PNG, JPEG, or WebP image.")
                if image.width * image.height > MAX_PIXELS:
                    raise InvalidAvatarError("Choose an image with fewer than 16 million pixels.")
                image.load()
                result = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGBA"), (128, 128))
                out = BytesIO()
                result.save(out, format="WEBP", quality=85)
                return out.getvalue()
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise InvalidAvatarError(
            "This image could not be read. Choose a PNG, JPEG, or WebP image."
        ) from exc


class AvatarService:
    def __init__(self, session: Session):
        self.session = session
        self.repo = AvatarRepository(session)
        self.storage = get_file_storage()

    @staticmethod
    def key(kind: str, owner_id: UUID, version: str) -> str:
        return f"avatars/{kind}/{owner_id}/{version}.webp"

    def _cleanup(self, key: str) -> None:
        try:
            self.storage.delete(key)
        except Exception:
            log.warning("Could not remove obsolete avatar object", exc_info=True)

    def update(self, kind: str, owner_id: UUID, data: bytes | None) -> str | None:
        encoded = thumbnail(data) if data is not None else None
        row = self.repo.get(kind, owner_id, lock=True)
        if row is None:
            raise LookupError("Avatar owner not found")
        old = row.avatar_version
        version = uuid4().hex if encoded is not None else None
        key = self.key(kind, owner_id, version) if version else None
        try:
            if key:
                self.storage.put(key, encoded, "image/webp")
            row.avatar_version = version
            self.session.commit()
        except Exception:
            self.session.rollback()
            if key:
                self._cleanup(key)
            raise
        if old:
            self._cleanup(self.key(kind, owner_id, old))
        return row.avatar_url

    def read(self, kind: str, owner_id: UUID, version: str, viewer_id: UUID) -> bytes:
        if kind == "users" and not self.repo.can_view_user(viewer_id, owner_id):
            raise LookupError("Avatar not found")
        row = self.repo.get(kind, owner_id)
        if row is None or row.avatar_version != version:
            raise LookupError("Avatar not found")
        return self.storage.get(self.key(kind, owner_id, version))
