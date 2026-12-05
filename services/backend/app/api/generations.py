import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, status

from app.api.dependencies import (
    CurrentUserDep,
    DbSessionDep,
    ObjectStorageDep,
    RedisPoolDep,
    SettingsDep,
)
from app.application import generations as generation_service
from app.application.outbox import dispatch_pending_outbox_events
from app.core.errors import ErrorResponse
from app.core.logging import request_id_ctx
from app.domain.generations import (
    GenerationCreateRequest,
    GenerationEnqueueResponse,
    GenerationListResponse,
    GenerationRefinementRequest,
    GenerationResponse,
    GenerationSourceResponse,
)
from app.domain.jobs import JobResponse

logger = logging.getLogger(__name__)

generations_router = APIRouter(
    prefix="/generations",
    tags=["generations"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

project_generations_router = APIRouter(
    prefix="/projects/{project_id}/generations",
    tags=["generations"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@project_generations_router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Generate an immutable DesignSpec and deterministic React project from an analysis",
)
async def create_project_generation(
    project_id: UUID,
    payload: GenerationCreateRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    redis_pool: RedisPoolDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> GenerationEnqueueResponse:
    """Create immutable Generation + durable Job + OutboxEvent atomically and dispatch."""
    generation, job, created = await generation_service.enqueue_generation(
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
                "Best-effort immediate outbox dispatch failed for generation job %s: %s",
                job.id,
                type(exc).__name__,
            )
    return GenerationEnqueueResponse(
        generation=GenerationResponse.model_validate(generation),
        job=JobResponse.model_validate(job),
    )


@project_generations_router.get(
    "",
    summary="List immutable DesignSpec generation versions for an owned project",
)
async def list_project_generations(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> GenerationListResponse:
    """List immutable generation versions belonging to the caller's project."""
    items, total = await generation_service.list_project_generations(
        session,
        owner=current_user,
        project_id=project_id,
    )
    return GenerationListResponse(
        items=[GenerationResponse.model_validate(item) for item in items],
        total=total,
    )


@generations_router.get(
    "/{generation_id}",
    summary="Get an owned immutable DesignSpec generation record",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_generation(
    generation_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> GenerationResponse:
    """Return full DesignSpec and generation provenance metadata for an owned generation."""
    generation = await generation_service.get_owned_generation(
        session,
        owner=current_user,
        generation_id=generation_id,
    )
    return GenerationResponse.model_validate(generation)


@generations_router.get(
    "/{generation_id}/source",
    summary="Retrieve deterministically rendered React template source for an owned generation",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_generation_source(
    generation_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
) -> GenerationSourceResponse:
    """Return rendered src/App.tsx, canonical design-spec.json, and file manifest."""
    return await generation_service.get_generation_source(
        session,
        storage=storage,
        owner=current_user,
        generation_id=generation_id,
    )


@generations_router.post(
    "/{generation_id}/refinements",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create a new immutable refined DesignSpec generation version from a parent",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def create_generation_refinement(
    generation_id: UUID,
    payload: GenerationRefinementRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    redis_pool: RedisPoolDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> GenerationEnqueueResponse:
    """Create a new versioned Generation referencing parent_generation_id without mutation."""
    generation, job, created = await generation_service.enqueue_refinement(
        session,
        owner=current_user,
        generation_id=generation_id,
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
                "Best-effort immediate outbox dispatch failed for refinement job %s: %s",
                job.id,
                type(exc).__name__,
            )
    return GenerationEnqueueResponse(
        generation=GenerationResponse.model_validate(generation),
        job=JobResponse.model_validate(job),
    )
