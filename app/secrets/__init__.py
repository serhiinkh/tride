from functools import lru_cache

from app.config import get_settings
from app.secrets.base import SecretProvider
from app.secrets.env import EnvSecretProvider
from app.secrets.gcp import GCPSecretProvider


@lru_cache
def get_secret_provider() -> SecretProvider:
    s = get_settings()
    if s.secrets_backend == "env":
        return EnvSecretProvider()
    if s.secrets_backend == "gcp":
        if not s.gcp_project_id:
            raise RuntimeError("GCP_PROJECT_ID must be set when SECRETS_BACKEND=gcp")
        return GCPSecretProvider(s.gcp_project_id)
    raise RuntimeError(f"unknown secrets backend: {s.secrets_backend}")
