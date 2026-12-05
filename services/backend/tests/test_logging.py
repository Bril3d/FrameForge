import json
import logging

from app.core.logging import JsonLogFormatter


def test_json_log_formatter_redacts_secrets_and_dsns() -> None:
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg=(
            "Connecting with postgresql+asyncpg://frameforge:supersecret@localhost:5432/db "
            "and Authorization: Bearer eyJhbGciOiJFZERTQSJ9.secret.sig "
            "url=http://127.0.0.1:9000/b/k?X-Amz-Credential=AKIASECRET&X-Amz-Signature=deadbeef"
        ),
        args=(),
        exc_info=None,
    )
    record.token = "raw-jwt-token"
    record.password = "my-secret-password"
    record.safe_id = "proj-123"

    rendered = formatter.format(record)
    payload = json.loads(rendered)

    assert "supersecret" not in rendered
    assert "eyJhbGciOiJFZERTQSJ9" not in rendered
    assert "AKIASECRET" not in rendered
    assert "deadbeef" not in rendered
    assert "raw-jwt-token" not in rendered
    assert "my-secret-password" not in rendered
    assert payload["safe_id"] == "proj-123"
    assert payload["token"] == "[REDACTED]"
    assert payload["password"] == "[REDACTED]"
