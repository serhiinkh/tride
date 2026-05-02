from functools import lru_cache

from engine.config import get_settings
from engine.secrets.base import SecretProvider
from engine.secrets.env import EnvSecretProvider
from engine.secrets.gcp import GCPSecretProvider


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
