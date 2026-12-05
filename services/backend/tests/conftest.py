import os
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.core.security import JWKSVerifier
from app.infrastructure.db import Base, create_engine, create_session_factory
from app.infrastructure.models import User  # noqa: F401
from app.main import create_app
from tests.fakes import FakeArqRedis, InMemoryObjectStorage
from tests.test_auth import _generate_ed25519_keypair, _sign_token

DEFAULT_TEST_DB_URL = (
    "postgresql+asyncpg://frameforge:frameforge_dev_password@127.0.0.1:5433/frameforge_test"
)
DEFAULT_ADMIN_PG_DSN = "postgresql://frameforge:frameforge_dev_password@127.0.0.1:5433/postgres"


_SCHEMA_RESET_DONE = False


async def _ensure_test_database() -> None:
    admin_dsn = os.getenv("TEST_ADMIN_DATABASE_URL", DEFAULT_ADMIN_PG_DSN)
    db_name = os.getenv("TEST_DATABASE_NAME", "frameforge_test")
    conn = await asyncpg.connect(admin_dsn)
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1",
            db_name,
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await conn.close()


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated settings for tests."""
    return Settings(
        environment="test",
        log_level="WARNING",
        database_url=os.getenv("TEST_DATABASE_URL", DEFAULT_TEST_DB_URL),
        redis_url="redis://localhost:6379/1",
        s3_endpoint_url="http://localhost:9000",
        gemini_provider="fake",
        auth_jwks_url="http://auth.local/api/auth/jwks",
        auth_issuer="http://127.0.0.1:3000",
        auth_audience="frameforge-api",
    )


@pytest.fixture
async def db_engine(test_settings: Settings) -> AsyncIterator[AsyncEngine]:
    """Ensure clean PostgreSQL test schema per test module/case."""
    global _SCHEMA_RESET_DONE
    await _ensure_test_database()
    engine = create_engine(test_settings.database_url)
    async with engine.begin() as conn:
        if not _SCHEMA_RESET_DONE:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.run_sync(Base.metadata.create_all)
            _SCHEMA_RESET_DONE = True
        else:
            await conn.execute(
                text(
                    "TRUNCATE TABLE workflow_checkpoint_writes, workflow_checkpoint_blobs, "
                    "workflow_checkpoints, workflow_runs, outbox_events, audit_events, "
                    "evaluation_runs, builds, generations, analyses, jobs, assets, projects, users "
                    "RESTART IDENTITY CASCADE"
                )
            )
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Provide an async SQLAlchemy session against real PostgreSQL."""
    session_factory = create_session_factory(db_engine)
    async with session_factory() as session:
        yield session


@pytest.fixture
def jwks_keypair() -> tuple[Any, dict[str, Any]]:
    """Generate a fresh Ed25519 keypair and JWK for JWT verification tests."""
    return _generate_ed25519_keypair(kid="test-key-1")


@pytest.fixture
def fake_storage() -> InMemoryObjectStorage:
    """Provide an in-memory ObjectStoragePort fake for isolated backend tests."""
    return InMemoryObjectStorage()


@pytest.fixture
def fake_redis() -> FakeArqRedis:
    """Provide a fake ARQ Redis pool with `_job_id` deduplication."""
    return FakeArqRedis()


@pytest.fixture
async def test_app(
    test_settings: Settings,
    db_engine: AsyncEngine,
    jwks_keypair: tuple[Any, dict[str, Any]],
    fake_storage: InMemoryObjectStorage,
    fake_redis: FakeArqRedis,
) -> Any:
    """Provide a FastAPI app wired to real PostgreSQL and an in-memory Ed25519 JWKS."""
    _, jwk = jwks_keypair

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(test_settings, jwks_fetcher=fetch_jwks)
    app = create_app(
        settings=test_settings,
        jwks_verifier=verifier,
        object_storage=fake_storage,
    )
    app.state.db_engine = db_engine
    app.state.session_factory = create_session_factory(db_engine)
    app.state.redis_pool = fake_redis
    return app


@pytest.fixture
async def client(test_app: Any) -> AsyncIterator[AsyncClient]:
    """Unauthenticated HTTPX AsyncClient."""
    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://testserver",
    ) as async_client:
        yield async_client


@pytest.fixture
async def auth_client_a(
    test_app: Any,
    jwks_keypair: tuple[Any, dict[str, Any]],
) -> AsyncIterator[AsyncClient]:
    """Authenticated HTTPX client for User A using a real signed EdDSA JWT."""
    private_key, _ = jwks_keypair
    token = _sign_token(
        private_key,
        kid="test-key-1",
        sub="better-auth-user-a",
        extra_claims={"email": "usera@example.com", "name": "User A", "scope": "projects:write"},
    )
    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {token}"},
    ) as async_client:
        yield async_client


@pytest.fixture
async def auth_client_b(
    test_app: Any,
    jwks_keypair: tuple[Any, dict[str, Any]],
) -> AsyncIterator[AsyncClient]:
    """Authenticated HTTPX client for User B using a real signed EdDSA JWT."""
    private_key, _ = jwks_keypair
    token = _sign_token(
        private_key,
        kid="test-key-1",
        sub="better-auth-user-b",
        extra_claims={"email": "userb@example.com", "name": "User B", "scope": "projects:write"},
    )
    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {token}"},
    ) as async_client:
        yield async_client
