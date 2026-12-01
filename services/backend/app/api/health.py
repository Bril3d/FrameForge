import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.infrastructure.db import check_postgres_health
from app.infrastructure.redis import check_redis_health
from app.infrastructure.storage import check_minio_health

router = APIRouter(tags=["health"])


def get_app_settings(request: Request) -> Settings:
    """Resolve settings attached to the FastAPI application state."""
    state_settings = getattr(request.app.state, "settings", None)
    if isinstance(state_settings, Settings):
        return state_settings
    return get_settings()


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


class HealthResponse(BaseModel):
    """Liveness response payload."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str


class DependencyHealth(BaseModel):
    """Status of a single backing dependency."""

    status: Literal["ok", "error"]
    detail: str | None = None


class ReadinessDependencies(BaseModel):
    """Health statuses of required backing services."""

    postgres: DependencyHealth
    redis: DependencyHealth
    minio: DependencyHealth


class ReadinessResponse(BaseModel):
    """Readiness response payload."""

    status: Literal["ready", "degraded"]
    dependencies: ReadinessDependencies


@router.get("/health", summary="Liveness probe")
async def health_check(settings: SettingsDep) -> HealthResponse:
    """Return process liveness status without external I/O."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )


@router.get(
    "/ready",
    summary="Readiness probe",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def readiness_check(
    request: Request,
    response: Response,
    settings: SettingsDep,
) -> ReadinessResponse:
    """Verify connectivity to PostgreSQL, Redis, and MinIO."""
    engine = getattr(request.app.state, "db_engine", None)
    redis_pool = getattr(request.app.state, "redis_pool", None)

    pg_task = (
        check_postgres_health(engine)
        if engine is not None
        else asyncio.sleep(0, result=(False, "engine_not_initialized"))
    )
    redis_task = check_redis_health(redis_pool)
    minio_task = check_minio_health(
        settings.s3_endpoint_url,
        timeout_seconds=settings.readiness_timeout_seconds,
    )

    (pg_ok, pg_err), (redis_ok, redis_err), (minio_ok, minio_err) = await asyncio.gather(
        pg_task,
        redis_task,
        minio_task,
    )

    all_ready = pg_ok and redis_ok and minio_ok
    if not all_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if all_ready else "degraded",
        dependencies=ReadinessDependencies(
            postgres=DependencyHealth(status="ok" if pg_ok else "error", detail=pg_err),
            redis=DependencyHealth(status="ok" if redis_ok else "error", detail=redis_err),
            minio=DependencyHealth(status="ok" if minio_ok else "error", detail=minio_err),
        ),
    )
