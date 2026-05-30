from functools import lru_cache

from engine.config import get_settings
from engine.storage.base import FileStorage
from engine.storage.gcs import GCSFileStorage
from engine.storage.local import LocalDiskStorage


@lru_cache
def get_file_storage() -> FileStorage:
    s = get_settings()
    if s.gcs_bucket:
        return GCSFileStorage(s.gcs_bucket)
    return LocalDiskStorage(s.local_storage_dir)
