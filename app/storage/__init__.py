from functools import lru_cache

from app.config import get_settings
from app.storage.base import FileStorage
from app.storage.gcs import GCSFileStorage
from app.storage.local import LocalDiskStorage


@lru_cache
def get_file_storage() -> FileStorage:
    s = get_settings()
    if s.storage_backend == "local":
        return LocalDiskStorage(s.local_storage_dir)
    if s.storage_backend == "gcs":
        if not s.gcs_bucket:
            raise RuntimeError("GCS_BUCKET must be set when STORAGE_BACKEND=gcs")
        return GCSFileStorage(s.gcs_bucket)
    raise RuntimeError(f"unknown storage backend: {s.storage_backend}")
