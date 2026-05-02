from functools import cached_property


class GCPSecretProvider:
    def __init__(self, project_id: str) -> None:
        self.project_id = project_id

    @cached_property
    def _client(self):
        from google.cloud import secretmanager

        return secretmanager.SecretManagerServiceClient()

    def get(self, name: str) -> str:
        path = f"projects/{self.project_id}/secrets/{name}/versions/latest"
        return self._client.access_secret_version(name=path).payload.data.decode("utf-8")
