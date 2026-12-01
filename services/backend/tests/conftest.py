import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated settings for unit tests."""
    return Settings(
        environment="test",
        log_level="WARNING",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        redis_url="redis://localhost:6379/1",
        s3_endpoint_url="http://localhost:9000",
    )


@pytest.fixture
async def client(test_settings: Settings) -> AsyncClient:
    """Provide an HTTPX AsyncClient against the FastAPI app without lifespan I/O."""
    app = create_app(settings=test_settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client
