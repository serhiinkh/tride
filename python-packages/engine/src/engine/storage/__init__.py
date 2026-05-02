from functools import lru_cache

from engine.config import get_settings
from engine.storage.base import FileStorage
from engine.storage.gcs import GCSFileStorage
from engine.storage.local import LocalDiskStorage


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
