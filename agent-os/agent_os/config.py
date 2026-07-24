"""Central configuration. Values come from environment / .env with safe defaults.

Secrets are read from the environment and never logged (see observability.redaction).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "staging", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Environment = Field(default="local", alias="AGENT_OS_ENV")

    # Database
    database_url: str = Field(default="sqlite+aiosqlite:///./agentos.db", alias="DATABASE_URL")
    db_echo: bool = Field(default=False, alias="DB_ECHO")

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # Model providers
    model_default_provider: str = Field(default="mock", alias="MODEL_DEFAULT_PROVIDER")
    openai_enabled: bool = Field(default=False, alias="OPENAI_ENABLED")
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_base_url: str | None = Field(default=None, alias="OPENAI_BASE_URL")
    ollama_enabled: bool = Field(default=False, alias="OLLAMA_ENABLED")
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    vllm_enabled: bool = Field(default=False, alias="VLLM_ENABLED")
    vllm_base_url: str = Field(default="http://localhost:8000/v1", alias="VLLM_BASE_URL")

    # Queue / worker
    queue_backend: Literal["memory", "redis", "postgres"] = Field(
        default="memory", alias="QUEUE_BACKEND"
    )
    worker_concurrency: int = Field(default=4, alias="WORKER_CONCURRENCY")
    worker_lease_seconds: int = Field(default=30, alias="WORKER_LEASE_SECONDS")

    # Observability
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_json: bool = Field(default=False, alias="LOG_JSON")
    otel_enabled: bool = Field(default=False, alias="OTEL_ENABLED")
    otel_endpoint: str | None = Field(default=None, alias="OTEL_EXPORTER_OTLP_ENDPOINT")
    metrics_enabled: bool = Field(default=True, alias="METRICS_ENABLED")

    # Security / API
    cors_allow_origins: str = Field(default="*", alias="CORS_ALLOW_ORIGINS")
    dev_default_tenant: str = Field(default="default", alias="DEV_DEFAULT_TENANT")
    dev_default_actor: str = Field(default="dev-user", alias="DEV_DEFAULT_ACTOR")
    max_input_bytes: int = Field(default=262_144, alias="MAX_INPUT_BYTES")

    # Artifacts
    artifact_backend: Literal["local", "s3"] = Field(default="local", alias="ARTIFACT_BACKEND")
    artifact_local_dir: str = Field(default="./_artifacts", alias="ARTIFACT_LOCAL_DIR")
    artifact_s3_bucket: str | None = Field(default=None, alias="ARTIFACT_S3_BUCKET")
    artifact_s3_endpoint_url: str | None = Field(default=None, alias="ARTIFACT_S3_ENDPOINT_URL")

    # Domain discovery
    agent_os_domains: str = Field(default="", alias="AGENT_OS_DOMAINS")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]

    @property
    def domain_paths(self) -> list[str]:
        return [p.strip() for p in self.agent_os_domains.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    """Clear the cache and reload (used by tests that mutate env)."""
    get_settings.cache_clear()
    return get_settings()
