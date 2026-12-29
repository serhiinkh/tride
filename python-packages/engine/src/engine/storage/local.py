import shutil
from pathlib import Path


class LocalDiskStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        # Allow nested keys like "<workspace_id>/<file_id>"
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def put(self, key: str, data: bytes, mime_type: str) -> None:
        self._path(key).write_bytes(data)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.exists():
            path.unlink()

    def delete_folder(self, folder: str) -> None:
        path = (self.root / folder).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError(f"not a folder inside the storage: {folder!r}")
        if path.exists():
            shutil.rmtree(path)
