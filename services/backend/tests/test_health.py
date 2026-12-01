from httpx import AsyncClient
from pytest import MonkeyPatch

from app.api import health as health_module
from app.core.config import Settings
from app.main import create_app


async def test_health_returns_ok_and_request_id(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers.get("X-Request-ID")
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"


async def test_health_preserves_caller_request_id(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"X-Request-ID": "req-123"})

    assert response.status_code == 200
    assert response.headers.get("X-Request-ID") == "req-123"


async def test_ready_returns_200_when_all_dependencies_healthy(
    test_settings: Settings,
    monkeypatch: MonkeyPatch,
) -> None:
    app = create_app(settings=test_settings)
    app.state.db_engine = object()
    app.state.redis_pool = object()

    async def ok_dep(*_args: object, **_kwargs: object) -> tuple[bool, str | None]:
        return True, None

    monkeypatch.setattr(health_module, "check_postgres_health", ok_dep)
    monkeypatch.setattr(health_module, "check_redis_health", ok_dep)
    monkeypatch.setattr(health_module, "check_minio_health", ok_dep)

    from httpx import ASGITransport

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as ac:
        response = await ac.get("/api/v1/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["dependencies"]["postgres"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "ok"
    assert body["dependencies"]["minio"]["status"] == "ok"


async def test_ready_returns_503_when_dependency_fails(
    test_settings: Settings,
    monkeypatch: MonkeyPatch,
) -> None:
    app = create_app(settings=test_settings)
    app.state.db_engine = object()
    app.state.redis_pool = object()

    async def ok_dep(*_args: object, **_kwargs: object) -> tuple[bool, str | None]:
        return True, None

    async def failing_dep(*_args: object, **_kwargs: object) -> tuple[bool, str | None]:
        return False, "ConnectionRefusedError"

    monkeypatch.setattr(health_module, "check_postgres_health", failing_dep)
    monkeypatch.setattr(health_module, "check_redis_health", ok_dep)
    monkeypatch.setattr(health_module, "check_minio_health", ok_dep)

    from httpx import ASGITransport

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as ac:
        response = await ac.get("/api/v1/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["postgres"] == {
        "status": "error",
        "detail": "ConnectionRefusedError",
    }
