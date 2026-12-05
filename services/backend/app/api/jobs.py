import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, status

from app.api.dependencies import (
    CurrentUserDep,
    DbSessionDep,
    RedisPoolDep,
    SettingsDep,
)
from app.application import jobs as job_service
from app.application.outbox import dispatch_pending_outbox_events
from app.core.errors import ErrorResponse
from app.core.logging import request_id_ctx
from app.domain.jobs import DemoJobCreateRequest, JobListResponse, JobResponse

logger = logging.getLogger(__name__)

jobs_router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

project_jobs_router = APIRouter(
    prefix="/projects/{project_id}/jobs",
    tags=["jobs"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@project_jobs_router.post(
    "/demo",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create durable Phase 4 demo job and enqueue via transactional outbox",
)
async def create_demo_job(
    project_id: UUID,
    payload: DemoJobCreateRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    redis_pool: RedisPoolDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> JobResponse:
    """Persist a durable Job + OutboxEvent transactionally and trigger outbox dispatch."""
    job, created = await job_service.enqueue_demo_job(
        session,
        owner=current_user,
        project_id=project_id,
        payload=payload,
        settings=settings,
        idempotency_key=idempotency_key,
        request_id=request_id_ctx.get(),
    )
    if created and redis_pool is not None:
        # Best-effort immediate enqueue; worker cron outbox dispatcher remains authoritative.
        try:
            await dispatch_pending_outbox_events(session, redis_pool, limit=10)
            await session.refresh(job)
        except Exception as exc:
            logger.warning(
                "Best-effort immediate outbox dispatch failed for job %s: %s",
                job.id,
                type(exc).__name__,
            )
    return JobResponse.model_validate(job)


@jobs_router.get(
    "/{job_id}",
    summary="Poll owned background job status",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_job(
    job_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> JobResponse:
    """Return durable job state only if owned by the authenticated caller."""
    job = await job_service.get_owned_job(session, owner=current_user, job_id=job_id)
    return JobResponse.model_validate(job)


@project_jobs_router.get(
    "",
    summary="List background jobs for an owned project",
)
async def list_project_jobs(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListResponse:
    """List jobs belonging to an owned project newest-first."""
    items, total = await job_service.list_project_jobs(
        session,
        owner=current_user,
        project_id=project_id,
        limit=limit,
        offset=offset,
    )
    return JobListResponse(
        items=[JobResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
