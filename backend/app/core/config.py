from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_issuer: str = Field(default="society-management-platform", min_length=1)
    jwt_audience: str = Field(default="society-management-api", min_length=1)
    jwt_access_token_expire_minutes: int = Field(default=15, gt=0, le=60)
    auth_refresh_session_days: int = Field(default=7, gt=0, le=90)
    auth_login_max_attempts: int = Field(default=20, gt=0, le=1000)
    auth_login_window_seconds: int = Field(default=60, gt=0, le=3600)
    gate_public_key_dir: Path | None = None
    gate_private_key_dir: Path | None = None
    gate_qr_kid: str | None = None
    gate_snapshot_kid: str | None = None
    offline_policy_version: int = Field(default=1, ge=1)
    offline_window_minutes: int = Field(default=30, gt=0, le=1440)
    offline_upload_hours: int = Field(default=24, gt=0, le=168)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )


settings = Settings()
