import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_DISALLOWED_JWT_ALGORITHMS = {"none", "HS256", "HS384", "HS512"}


def _parse_str_list(value: str | list[str]) -> list[str]:
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        return [item.strip() for item in stripped.split(",") if item.strip()]
    return [str(item).strip() for item in value if str(item).strip()]


class Settings(BaseSettings):
    """Application runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "FrameForge AI API"
    app_version: str = "0.1.0"
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = (
        "postgresql+asyncpg://frameforge:frameforge_dev_password@localhost:5433/frameforge"
    )
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_presign_endpoint_url: str | None = None
    s3_access_key_id: str = "frameforge_minio"
    s3_secret_access_key: str = "frameforge_minio_dev_password"
    s3_bucket_name: str = "frameforge-dev"
    s3_region: str = "us-east-1"
    s3_addressing_style: Literal["path", "virtual", "auto"] = "path"
    s3_presign_upload_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    s3_presign_download_ttl_seconds: int = Field(default=300, ge=30, le=3600)

    upload_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    upload_max_width: int = Field(default=8192, ge=64, le=16384)
    upload_max_height: int = Field(default=8192, ge=64, le=16384)
    upload_max_pixels: int = Field(default=33_554_432, ge=1024, le=100_000_000)

    job_max_retries: int = Field(default=2, ge=0, le=5)
    outbox_poll_interval_seconds: int = Field(default=2, ge=1, le=60)

    ocr_provider: Literal["paddleocr"] = "paddleocr"
    ocr_model_version: str = "PP-OCRv6"
    ocr_lang: str = "en"
    vision_detector_provider: Literal["heuristic_cv_ocr", "custom_yolo"] = "heuristic_cv_ocr"
    vision_yolo_checkpoint_path: str | None = None

    gemini_provider: Literal["gemini", "fake"] = "gemini"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-4-hydrogen"
    gemini_temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    gemini_thinking_level: Literal["low", "medium", "high"] = "medium"
    gemini_max_output_tokens: int = Field(default=32768, ge=1024, le=65536)
    gemini_max_input_image_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    gemini_timeout_seconds: float = Field(default=60.0, gt=1.0, le=300.0)
    gemini_max_repair_iterations: int = Field(default=2, ge=0, le=2)
    react_template_dir: str | None = None

    build_runner_mode: Literal["docker_isolated", "local_dev_stub"] = "local_dev_stub"
    build_sandbox_image: str = "frameforge-build-sandbox:1.0"
    build_timeout_seconds: int = Field(default=60, ge=5, le=300)
    build_cpus: str = "1.0"
    build_memory_limit: str = "512m"
    build_pids_limit: int = Field(default=64, ge=16, le=512)

    preview_origin: str = "http://127.0.0.1:4100"
    preview_signing_secret: str = "frameforge-dev-preview-signing-secret-change-me"
    preview_token_ttl_seconds: int = Field(default=900, ge=30, le=3600)
    app_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    auth_jwks_url: str = "http://127.0.0.1:3000/api/auth/jwks"
    auth_issuer: str = "http://127.0.0.1:3000"
    auth_audience: str = "frameforge-api"
    auth_allowed_algorithms: Annotated[list[str], NoDecode] = ["EdDSA", "RS256", "ES256"]
    auth_required_scopes: Annotated[list[str], NoDecode] = []
    auth_jwks_cache_ttl_seconds: int = Field(default=300, ge=0)
    auth_leeway_seconds: int = Field(default=10, ge=0, le=60)

    cors_origins: Annotated[list[str], NoDecode] = [
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ]
    readiness_timeout_seconds: float = Field(default=2.0, gt=0.0, le=30.0)
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = Field(default=120, ge=5, le=10000)
    rate_limit_mutation_per_minute: int = Field(default=30, ge=1, le=2000)
    trusted_proxy_headers: bool = False

    @field_validator("cors_origins", "app_origins", "auth_required_scopes", mode="before")
    @classmethod
    def parse_string_list(cls, value: str | list[str]) -> list[str]:
        """Support JSON arrays or comma-separated lists in environment variables."""
        return _parse_str_list(value)

    @field_validator("auth_allowed_algorithms", mode="before")
    @classmethod
    def parse_and_validate_algorithms(cls, value: str | list[str]) -> list[str]:
        """Ensure only asymmetric JWT signature algorithms are permitted."""
        algs = _parse_str_list(value)
        if not algs:
            raise ValueError("auth_allowed_algorithms must not be empty")
        for alg in algs:
            if alg.lower() == "none" or alg.upper() in _DISALLOWED_JWT_ALGORITHMS:
                raise ValueError(f"Disallowed JWT algorithm: {alg}")
        return algs

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        """Normalize log level to uppercase and reject unknown values."""
        normalized = value.strip().upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if normalized not in allowed:
            raise ValueError(f"Unsupported log level: {value}")
        return normalized

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Fail fast if production runs with development secrets, stub sandboxes, or wildcards."""
        for origin in (*self.cors_origins, *self.app_origins):
            if origin == "*":
                raise ValueError("Wildcard '*' origin is disallowed in CORS/APP_ORIGINS.")

        if self.environment != "production":
            return self

        forbidden_fragments = (
            "frameforge_dev_password",
            "frameforge_minio_dev_password",
            "change-me",
            "local-preview-secret",
        )
        sensitive_fields = (
            ("database_url", self.database_url),
            ("s3_secret_access_key", self.s3_secret_access_key),
            ("preview_signing_secret", self.preview_signing_secret),
        )
        for field_name, value in sensitive_fields:
            lowered = value.lower()
            if any(fragment in lowered for fragment in forbidden_fragments):
                raise ValueError(
                    f"{field_name} cannot retain development placeholder values in production."
                )

        if len(self.preview_signing_secret.strip()) < 32:
            raise ValueError("preview_signing_secret must be at least 32 characters in production.")
        if self.build_runner_mode != "docker_isolated":
            raise ValueError("build_runner_mode must be 'docker_isolated' in production.")
        if self.gemini_provider == "gemini" and not (self.gemini_api_key or "").strip():
            raise ValueError(
                "gemini_api_key is required when gemini_provider='gemini' in production."
            )
        if not self.preview_origin.startswith("https://"):
            raise ValueError("preview_origin must use https:// in production.")
        presign_target = self.s3_presign_endpoint_url or self.s3_endpoint_url
        if not presign_target.startswith("https://"):
            raise ValueError(
                "External object-storage presign endpoint must use https:// in production."
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
