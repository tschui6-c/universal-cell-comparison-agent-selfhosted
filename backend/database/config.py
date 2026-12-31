"""Application settings loaded strictly from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "Universal Cell Comparison Agent (UCCA)"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    jwt_secret_key: str = "dev-only-change-in-production-min-32-chars-key"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    encryption_master_key: str = ""
    seed_demo_users: bool = True

    database_url: str = "postgresql+psycopg2://ucca:ucca_dev_password_change_me@127.0.0.1:5432/ucca_db"
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"
    enable_celery_async: bool = False

    storage_backend: str = "local"
    local_storage_path: str = str(REPO_ROOT / "data" / "storage")
    s3_endpoint_url: str = ""
    s3_bucket_name: str = "ucca-datasets"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_region: str = "us-east-1"

    max_upload_mb: int = 100
    url_fetch_timeout_seconds: int = 15
    url_fetch_max_redirects: int = 3
    url_fetch_max_bytes: int = 52428800
    allow_http_public_urls: bool = False

    default_execution_env: str = "user_local"
    max_concurrent_cpu_jobs: int = 4
    gpu_cloud_enabled: bool = False
    gpu_cloud_provider: str = ""
    gpu_cloud_endpoint: str = ""
    gpu_cloud_api_key: str = ""
    gpu_cloud_gpu_model: str = ""
    gpu_cloud_budget_usd: float = 100.0

    institution_server_enabled: bool = False
    institution_ssh_host: str = ""
    institution_ssh_user: str = ""
    institution_queue_system: str = "slurm"

    external_llm_enabled: bool = False
    external_llm_provider: str = ""
    external_llm_model: str = ""
    external_llm_api_key: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def storage_root(self) -> Path:
        p = Path(self.local_storage_path)
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
