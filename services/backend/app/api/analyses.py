import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, status

from app.api.dependencies import (
    CurrentUserDep,
    DbSessionDep,
    RedisPoolDep,
    SettingsDep,
)
from app.application import analyses as analysis_service
from app.application.outbox import dispatch_pending_outbox_events
from app.core.errors import ErrorResponse
from app.core.logging import request_id_ctx
from app.domain.analyses import (
    AnalysisCreateRequest,
    AnalysisEnqueueResponse,
    AnalysisListResponse,
    AnalysisResponse,
)
from app.domain.jobs import JobResponse

logger = logging.getLogger(__name__)

analyses_router = APIRouter(
    prefix="/analyses",
    tags=["analyses"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

project_analyses_router = APIRouter(
    prefix="/projects/{project_id}/analyses",
    tags=["analyses"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@project_analyses_router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request Vision Engine OCR and layout analysis on a normalized asset",
)
async def create_project_analysis(
    project_id: UUID,
    payload: AnalysisCreateRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    redis_pool: RedisPoolDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> AnalysisEnqueueResponse:
    """Create Analysis + durable Job + OutboxEvent atomically and dispatch to worker."""
    analysis, job, created = await analysis_service.enqueue_analysis(
        session,
        owner=current_user,
        project_id=project_id,
        payload=payload,
        settings=settings,
        idempotency_key=idempotency_key,
        request_id=request_id_ctx.get(),
    )
    if created and redis_pool is not None:
        try:
            await dispatch_pending_outbox_events(session, redis_pool, limit=10)
            await session.refresh(job)
        except Exception as exc:
            logger.warning(
                "Best-effort immediate outbox dispatch failed for analysis job %s: %s",
                job.id,
                type(exc).__name__,
            )
    return AnalysisEnqueueResponse(
        analysis=AnalysisResponse.model_validate(analysis),
        job=JobResponse.model_validate(job),
    )


@project_analyses_router.get(
    "",
    summary="List Vision Engine analyses for an owned project",
)
async def list_project_analyses(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> AnalysisListResponse:
    """List analyses owned by the caller within the given project."""
    items, total = await analysis_service.list_project_analyses(
        session,
        owner=current_user,
        project_id=project_id,
    )
    return AnalysisListResponse(
        items=[AnalysisResponse.model_validate(item) for item in items],
        total=total,
    )


@analyses_router.get(
    "/{analysis_id}",
    summary="Get owned Vision Engine analysis observations",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_analysis(
    analysis_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> AnalysisResponse:
    """Fetch an owned analysis record."""
    analysis = await analysis_service.get_owned_analysis(
        session,
        owner=current_user,
        analysis_id=analysis_id,
    )
    return AnalysisResponse.model_validate(analysis)
