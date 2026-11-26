"""Application configuration using Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Ledgerline"
    app_env: str = "development"
    app_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"

    database_url: str = "postgresql://ledgerline_app:change_me_runtime@localhost:5432/ledgerline"
    migration_database_url: str = (
        "postgresql://ledgerline_migrator:change_me_migrator@localhost:5432/ledgerline"
    )

    session_secret: str = "replace_with_32_byte_hex_secret_for_local_dev_only"
    session_ttl_hours: int = 24
    reset_token_ttl_minutes: int = 30
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    cors_allowed_origins: str = "http://localhost:8000,http://localhost:5173"

    max_upload_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_upload_rows: int = 100_000
    max_export_rows: int = 100_000

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = False
    smtp_from_email: str = "noreply@ledgerline.local"

    scheduler_interval_seconds: int = 3600
    scheduler_run_on_startup: bool = False

    # Rate limit defaults
    auth_rate_limit_max_attempts: int = 8
    auth_rate_limit_window_seconds: int = 300

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip().rstrip("/") for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def migrations_dir(self) -> Path:
        return BASE_DIR / "migrations"

    @property
    def frontend_dist_dir(self) -> Path:
        return BASE_DIR / "frontend" / "dist"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
