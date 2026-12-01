import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_settings_parses_comma_separated_cors_origins_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://127.0.0.1:3000, http://localhost:3000")
    settings = Settings()
    assert settings.cors_origins == ["http://127.0.0.1:3000", "http://localhost:3000"]


def test_settings_parses_comma_separated_cors_origins() -> None:
    settings = Settings(cors_origins="http://127.0.0.1:3000, http://localhost:3000")
    assert settings.cors_origins == ["http://127.0.0.1:3000", "http://localhost:3000"]


def test_settings_normalizes_log_level() -> None:
    settings = Settings(log_level="debug")
    assert settings.log_level == "DEBUG"


def test_settings_rejects_invalid_log_level() -> None:
    with pytest.raises(ValidationError):
        Settings(log_level="VERBOSE")


def test_settings_rejects_disallowed_jwt_algorithms() -> None:
    with pytest.raises(ValidationError):
        Settings(auth_allowed_algorithms="HS256")
    with pytest.raises(ValidationError):
        Settings(auth_allowed_algorithms="none")
