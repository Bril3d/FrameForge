import logging

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import JsonLogFormatter, redact_text
from app.core.rate_limit import SlidingWindowRateLimiter
from app.main import create_app


def _valid_prod_kwargs() -> dict[str, object]:
    return {
        "environment": "production",
        "database_url": "postgresql+asyncpg://appuser:super-strong-db-pass-987@postgres:5432/frameforge",
        "s3_endpoint_url": "https://acct.r2.cloudflarestorage.com",
        "s3_presign_endpoint_url": "https://acct.r2.cloudflarestorage.com",
        "s3_access_key_id": "r2-access-key-prod",
        "s3_secret_access_key": "super-secret-r2-key-value-987654321",
        "preview_origin": "https://preview.example.com",
        "preview_signing_secret": "a" * 40,
        "build_runner_mode": "docker_isolated",
        "gemini_provider": "gemini",
        "gemini_api_key": "AIzaSyExampleKeyPlaceholder1234567890",
        "cors_origins": ["https://app.example.com"],
        "app_origins": ["https://app.example.com"],
    }


def test_production_settings_rejects_dev_secrets_stub_runner_and_http_origins() -> None:
    # Valid hardened production config succeeds
    valid = Settings(**_valid_prod_kwargs())
    assert valid.environment == "production"

    # Reject dev password leak in production
    with pytest.raises(ValidationError):
        Settings(
            **{
                **_valid_prod_kwargs(),
                "database_url": "postgresql+asyncpg://frameforge:frameforge_dev_password@postgres:5432/frameforge",
            }
        )

    # Reject local_dev_stub build runner in production
    with pytest.raises(ValidationError):
        Settings(**{**_valid_prod_kwargs(), "build_runner_mode": "local_dev_stub"})

    # Reject plain http preview origin in production
    with pytest.raises(ValidationError):
        Settings(**{**_valid_prod_kwargs(), "preview_origin": "http://127.0.0.1:4100"})

    # Reject wildcard CORS origin
    with pytest.raises(ValidationError):
        Settings(**{**_valid_prod_kwargs(), "cors_origins": ["*"]})


def test_logging_redacts_gemini_keys_bearer_tokens_and_secret_fields() -> None:
    sample = (
        "Failed calling Gemini AIzaSySecretTokenValue1234567890 "
        "with Bearer eyJhbGciOiJFZERTQSJ9.abc"
    )
    redacted = redact_text(sample)
    assert "AIzaSySecretTokenValue" not in redacted
    assert "eyJhbGciOiJFZERTQSJ9" not in redacted
    assert "[REDACTED_API_KEY]" in redacted
    assert "[REDACTED]" in redacted

    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="x.py",
        lineno=1,
        msg="checked config",
        args=(),
        exc_info=None,
    )
    record.preview_signing_secret = "top-secret-signing-value"
    formatted = formatter.format(record)
    assert "top-secret-signing-value" not in formatted


@pytest.mark.asyncio
async def test_production_disables_openapi_adds_security_headers_and_enforces_rate_limits() -> None:
    prod_settings = Settings(
        **{
            **_valid_prod_kwargs(),
            "rate_limit_enabled": True,
            "rate_limit_requests_per_minute": 5,
        }
    )
    limiter = SlidingWindowRateLimiter(window_seconds=60)
    app = create_app(settings=prod_settings, rate_limiter=limiter)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        docs_res = await ac.get("/docs")
        assert docs_res.status_code == 404
        openapi_res = await ac.get("/openapi.json")
        assert openapi_res.status_code == 404

        health_res = await ac.get("/api/v1/health")
        assert health_res.status_code == 200
        assert health_res.headers["x-content-type-options"] == "nosniff"
        assert health_res.headers["x-frame-options"] == "DENY"

        # /docs and /openapi.json already consumed 2 of the 5 GET tokens/min for this client IP
        for _ in range(3):
            ok_res = await ac.get("/api/v1/projects")
            assert ok_res.status_code == 401
        blocked = await ac.get("/api/v1/projects")
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
        assert blocked.json()["error"] == "rate_limit_exceeded"
