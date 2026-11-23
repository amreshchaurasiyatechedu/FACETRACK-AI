from functools import lru_cache
import secrets

from cryptography.fernet import Fernet
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "FaceTrack AI"
    environment: str = "development"
    secret_key: str = ""
    face_encryption_key: str | None = None
    database_url: str = "sqlite:///./facetrack.db"
    redis_url: str = "redis://localhost:6379/0"
    access_token_minutes: int = 60
    refresh_token_days: int = 30
    face_model: str = "Facenet512"
    face_distance_threshold: float = 0.30
    max_image_bytes: int = 5 * 1024 * 1024
    max_liveness_upload_bytes: int = 12 * 1024 * 1024
    max_gps_accuracy_meters: float = Field(default=100, gt=0, le=1000, allow_inf_nan=False)
    cors_origins: str = "http://localhost:5173"
    bootstrap_admin_email: str = "admin@example.com"
    bootstrap_admin_password: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    frontend_base_url: str = "http://localhost:5173"
    login_rate_limit: int = 5
    login_rate_window_minutes: int = 15

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_deployment_secrets(self) -> "Settings":
        placeholder_secret = self.secret_key.strip().lower().startswith(("replace-", "change-me"))
        if self.face_encryption_key is not None:
            try:
                Fernet(self.face_encryption_key.encode("ascii"))
            except (ValueError, UnicodeEncodeError) as exc:
                raise ValueError("FACE_ENCRYPTION_KEY must be a valid Fernet key") from exc
        if self.environment.lower() == "production":
            if len(self.secret_key) < 32 or placeholder_secret or self.face_encryption_key is None:
                raise ValueError(
                    "Production requires a non-placeholder 32-character SECRET_KEY and FACE_ENCRYPTION_KEY"
                )
        elif not self.secret_key or placeholder_secret:
            self.secret_key = secrets.token_urlsafe(48)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
