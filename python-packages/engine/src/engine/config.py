from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # core
    database_url: str = "postgresql+psycopg://rag:rag@localhost:5432/rag"
    embedding_dim: int = 768
    max_file_bytes: int = 50 * 1024 * 1024

    # providers
    embedding_provider: Literal["gemini"] = "gemini"
    llm_provider: Literal["gemini"] = "gemini"
    gemini_api_key: str = ""
    gemini_embed_model: str = "gemini-embedding-001"
    gemini_llm_model: str = "gemini-2.5-flash"

    # backends
    storage_backend: Literal["local", "gcs"] = "local"
    queue_backend: Literal["redis", "pubsub"] = "redis"
    secrets_backend: Literal["env", "gcp"] = "env"
    auth_backend: Literal["api_key"] = "api_key"

    # local backends
    local_storage_dir: str = "./data/files"
    redis_url: str = "redis://localhost:6379/0"

    # gcp backends
    gcs_bucket: str = ""
    pubsub_project: str = ""
    pubsub_topic: str = "rag-jobs"
    pubsub_oidc_audience: str = ""
    gcp_project_id: str = ""

    # worker mode
    worker_mode: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
