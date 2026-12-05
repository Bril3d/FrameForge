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
from app.application import builds as build_service
from app.application.outbox import dispatch_pending_outbox_events
from app.builds.docker_runner import SandboxBlockedError
from app.core.errors import AppError, ErrorResponse
from app.core.logging import request_id_ctx
from app.domain.builds import (
    BuildEnqueueResponse,
    BuildListResponse,
    BuildLogsResponse,
    BuildResponse,
    ExportResponse,
    PreviewSessionResponse,
)
from app.domain.jobs import JobResponse

logger = logging.getLogger(__name__)

builds_router = APIRouter(
    prefix="/builds",
    tags=["builds"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

project_builds_router = APIRouter(
    prefix="/projects/{project_id}/builds",
    tags=["builds"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

generation_builds_router = APIRouter(
    prefix="/generations/{generation_id}",
    tags=["builds"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@generation_builds_router.post(
    "/builds",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run an isolated build container on a completed immutable Generation",
)
async def create_generation_build(
    generation_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    redis_pool: RedisPoolDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> BuildEnqueueResponse:
    """Create Build + durable Job + OutboxEvent atomically and dispatch."""
    try:
        build, job, created = await build_service.enqueue_build(
            session,
            owner=current_user,
            generation_id=generation_id,
            settings=settings,
            idempotency_key=idempotency_key,
            request_id=request_id_ctx.get(),
        )
    except SandboxBlockedError as exc:
        err = AppError(str(exc), error_code=exc.error_code)
        err.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        raise err from exc

    if created and redis_pool is not None:
        try:
            await dispatch_pending_outbox_events(session, redis_pool, limit=10)
            await session.refresh(job)
        except Exception as exc:
            logger.warning(
                "Best-effort immediate outbox dispatch failed for build job %s: %s",
                job.id,
                type(exc).__name__,
            )
    return BuildEnqueueResponse(
        build=BuildResponse.model_validate(build),
        job=JobResponse.model_validate(job),
    )


@project_builds_router.get(
    "",
    summary="List isolated build records for an owned project",
)
async def list_project_builds(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> BuildListResponse:
    """List builds belonging to an owned project."""
    items, total = await build_service.list_project_builds(
        session,
        owner=current_user,
        project_id=project_id,
    )
    return BuildListResponse(
        items=[BuildResponse.model_validate(item) for item in items],
        total=total,
    )


@builds_router.get(
    "/{build_id}",
    summary="Get an owned build record",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_build(
    build_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> BuildResponse:
    """Return build status and artifact metadata for an owned build."""
    build = await build_service.get_owned_build(session, owner=current_user, build_id=build_id)
    return BuildResponse.model_validate(build)


@builds_router.get(
    "/{build_id}/preview-session",
    summary="Mint short-lived isolated preview URL for a completed build",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_build_preview_session(
    build_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    settings: SettingsDep,
) -> PreviewSessionResponse:
    """Return a short-lived signed capability URL on the isolated preview origin."""
    return await build_service.get_preview_session(
        session,
        owner=current_user,
        build_id=build_id,
        settings=settings,
    )


@builds_router.get(
    "/{build_id}/logs",
    summary="Fetch sanitized build runner logs for an owned build",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_build_logs(
    build_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
) -> BuildLogsResponse:
    """Fetch bounded build runner log transcript from private artifact storage."""
    return await build_service.get_build_logs(
        session,
        storage=storage,
        owner=current_user,
        build_id=build_id,
    )


@generation_builds_router.post(
    "/exports",
    status_code=status.HTTP_201_CREATED,
    summary="Generate and store a safe ZIP export of an owned Generation",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def create_generation_export(
    generation_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> ExportResponse:
    """Package approved React source files into a path-safe ZIP without secrets or logs."""
    return await build_service.create_generation_export(
        session,
        storage=storage,
        owner=current_user,
        generation_id=generation_id,
        settings=settings,
        request_id=request_id_ctx.get(),
    )
