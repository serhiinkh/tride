from functools import cached_property


class GCSFileStorage:
    def __init__(self, bucket_name: str) -> None:
        self.bucket_name = bucket_name

    @cached_property
    def _bucket(self):
        from google.cloud import storage  # imported lazily so local dev needn't install creds

        return storage.Client().bucket(self.bucket_name)

    def put(self, key: str, data: bytes, mime_type: str) -> None:
        self._bucket.blob(key).upload_from_string(data, content_type=mime_type)

    def get(self, key: str) -> bytes:
        from google.api_core.exceptions import NotFound

        try:
            return self._bucket.blob(key).download_as_bytes()
        except NotFound as exc:
            raise FileNotFoundError(key) from exc

    def delete(self, key: str) -> None:
        blob = self._bucket.blob(key)
        if blob.exists():
            blob.delete()

    def delete_folder(self, folder: str) -> None:
        if not folder.strip("/"):
            raise ValueError("a folder is required")
        # The slash keeps `abc` from matching `abcd/...`.
        for blob in self._bucket.list_blobs(prefix=f"{folder.strip('/')}/"):
            self.delete(blob.name)
