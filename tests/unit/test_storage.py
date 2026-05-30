from __future__ import annotations

import pytest

from engine.config import get_settings
from engine.storage import get_file_storage
from engine.storage.gcs import GCSFileStorage
from engine.storage.local import LocalDiskStorage


@pytest.fixture(autouse=True)
def clear_storage_settings() -> None:
    get_settings.cache_clear()
    get_file_storage.cache_clear()
    yield
    get_settings.cache_clear()
    get_file_storage.cache_clear()


def test_storage_uses_gcs_when_bucket_is_configured(monkeypatch) -> None:
    monkeypatch.setenv("GCS_BUCKET", "tride-files")

    storage = get_file_storage()

    assert isinstance(storage, GCSFileStorage)
    assert storage.bucket_name == "tride-files"


def test_storage_falls_back_to_local_dir_when_bucket_is_empty(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("GCS_BUCKET", "")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))

    storage = get_file_storage()

    assert isinstance(storage, LocalDiskStorage)
    assert storage.root == tmp_path
