import asyncio
import hashlib
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.generations import get_owned_generation
from app.application.projects import get_owned_project
from app.builds.docker_runner import get_build_runner
from app.builds.exporter import build_safe_zip_bytes
from app.builds.preview import create_signed_preview_url
from app.builds.validators import MAX_BUILD_OUTPUT_FILE_BYTES
from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.domain.assets import validate_object_key
from app.domain.builds import (
    BUILD_JOB_TYPE,
    BuildLogsResponse,
    ExportResponse,
    PreviewSessionResponse,
)
from app.infrastructure.models import AuditEvent, Build, Job, OutboxEvent, Project, User
from app.infrastructure.storage import ObjectStoragePort


async def enqueue_build(
    session: AsyncSession,
    *,
    owner: User,
    generation_id: UUID,
    settings: Settings,
    idempotency_key: str | None = None,
    request_id: str | None = None,
) -> tuple[Build, Job, bool]:
    """Create Build, durable Job, and OutboxEvent atomically for a completed Generation."""
    generation = await get_owned_generation(session, owner=owner, generation_id=generation_id)
    if generation.status != "completed" or not generation.rendered_prefix:
        raise UnprocessableEntityError(
            "Generation must complete deterministic rendering before building.",
            error_code="generation_not_ready",
        )

    # Validate sandbox policy upfront in production so blocked setups fail closed immediately.
    get_build_runner(settings)

    clean_key = idempotency_key.strip() if idempotency_key else None
    if clean_key:
        existing_job = (
            await session.execute(
                select(Job).where(
                    Job.owner_id == owner.id,
                    Job.job_type == BUILD_JOB_TYPE,
                    Job.idempotency_key == clean_key,
                )
            )
        ).scalar_one_or_none()
        if existing_job is not None:
            existing_build = (
                await session.execute(select(Build).where(Build.job_id == existing_job.id))
            ).scalar_one_or_none()
            if existing_build is not None:
                return existing_build, existing_job, False

    job_id = uuid4()
    build_id = uuid4()

    job = Job(
        id=job_id,
        owner_id=owner.id,
        project_id=generation.project_id,
        asset_id=None,
        job_type=BUILD_JOB_TYPE,
        idempotency_key=clean_key,
        status="queued",
        stage="queued",
        progress=0,
        retries=0,
        max_retries=settings.job_max_retries,
        payload_json={
            "build_id": str(build_id),
            "generation_id": str(generation.id),
            "project_id": str(generation.project_id),
        },
        result_json={},
    )
    build = Build(
        id=build_id,
        project_id=generation.project_id,
        generation_id=generation.id,
        job_id=job_id,
        build_image_version=settings.build_sandbox_image,
        sandbox_mode=settings.build_runner_mode,
        isolation_verified=False,
        status="pending",
    )
    outbox = OutboxEvent(
        aggregate_type="job",
        aggregate_id=job_id,
        event_type="job.enqueue",
        payload_json={
            "job_id": str(job_id),
            "task_name": "run_build_job",
        },
    )
    audit = AuditEvent(
        actor_user_id=owner.id,
        action="build.enqueued",
        resource_type="build",
        resource_id=build_id,
        metadata_json={
            "project_id": str(generation.project_id),
            "generation_id": str(generation.id),
            "job_id": str(job_id),
            "sandbox_mode": settings.build_runner_mode,
            "request_id": request_id,
        },
    )
    try:
        session.add(job)
        await session.flush()
        session.add_all([build, outbox, audit])
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if clean_key:
            existing_job = (
                await session.execute(
                    select(Job).where(
                        Job.owner_id == owner.id,
                        Job.job_type == BUILD_JOB_TYPE,
                        Job.idempotency_key == clean_key,
                    )
                )
            ).scalar_one_or_none()
            if existing_job is not None:
                existing_build = (
                    await session.execute(select(Build).where(Build.job_id == existing_job.id))
                ).scalar_one_or_none()
                if existing_build is not None:
                    return existing_build, existing_job, False
        raise

    await session.refresh(job)
    await session.refresh(build)
    return build, job, True


async def get_owned_build(
    session: AsyncSession,
    *,
    owner: User,
    build_id: UUID,
) -> Build:
    """Return a Build only when its parent Project belongs to owner."""
    stmt = (
        select(Build)
        .join(Project, Project.id == Build.project_id)
        .where(Build.id == build_id, Project.owner_id == owner.id)
    )
    build = (await session.execute(stmt)).scalar_one_or_none()
    if build is None:
        raise NotFoundError("Build not found.")
    return build


async def list_project_builds(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
) -> tuple[list[Build], int]:
    """List builds belonging to an owned project, newest first."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)
    stmt = select(Build).where(Build.project_id == project.id).order_by(Build.created_at.desc())
    items = list((await session.execute(stmt)).scalars().all())
    return items, len(items)


async def get_preview_session(
    session: AsyncSession,
    *,
    owner: User,
    build_id: UUID,
    settings: Settings,
) -> PreviewSessionResponse:
    """Mint a short-lived capability URL for an owned completed build on PREVIEW_ORIGIN."""
    build = await get_owned_build(session, owner=owner, build_id=build_id)
    if build.status != "completed" or not build.artifact_prefix:
        raise UnprocessableEntityError(
            "Build must complete before opening an isolated preview.",
            error_code="build_not_ready",
        )
    signed = create_signed_preview_url(
        settings=settings,
        project_id=build.project_id,
        generation_id=build.generation_id,
        build_id=build.id,
    )
    return PreviewSessionResponse(
        build_id=build.id,
        generation_id=build.generation_id,
        preview_url=signed.preview_url,
        expires_at=datetime.fromtimestamp(signed.expires_epoch, tz=UTC),
        sandbox_attributes=list(signed.sandbox_attributes),
        csp_policy=signed.csp_policy,
        sandbox_mode=build.sandbox_mode,
        isolation_verified=build.isolation_verified,
    )


async def get_build_logs(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    build_id: UUID,
) -> BuildLogsResponse:
    """Fetch bounded build runner log text for an owned build."""
    build = await get_owned_build(session, owner=owner, build_id=build_id)
    if not build.logs_object_key:
        raise UnprocessableEntityError(
            "Build logs are not available yet.", error_code="logs_unavailable"
        )

    log_key = validate_object_key(build.logs_object_key, expected_prefix="artifacts")
    tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_logs_"))
    try:
        dest = tmp_dir / "build.log"
        await storage.download_to_file_bounded(log_key, dest, max_bytes=MAX_BUILD_OUTPUT_FILE_BYTES)
        log_text = await asyncio.to_thread(dest.read_text, encoding="utf-8", errors="replace")
    finally:
        await asyncio.to_thread(shutil.rmtree, tmp_dir, True)
    return BuildLogsResponse(build_id=build.id, log_text=log_text)


async def create_generation_export(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    generation_id: UUID,
    settings: Settings,
    request_id: str | None = None,
) -> ExportResponse:
    """Package approved rendered generation source files into a safe ZIP archive in exports/."""
    generation = await get_owned_generation(session, owner=owner, generation_id=generation_id)
    if generation.status != "completed" or not generation.rendered_prefix:
        raise UnprocessableEntityError(
            "Generation must complete before exporting ZIP archive.",
            error_code="generation_not_ready",
        )

    prefix = generation.rendered_prefix.rstrip("/")
    manifest_files = generation.rendered_manifest_json.get("files", {})
    if not isinstance(manifest_files, dict) or not manifest_files:
        raise UnprocessableEntityError(
            "Generation rendered manifest is empty.", error_code="manifest_empty"
        )

    files_map: dict[str, bytes] = {}
    tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_exp_"))
    try:
        for idx, rel_path in enumerate(sorted(manifest_files.keys())):
            obj_key = validate_object_key(f"{prefix}/{rel_path}", expected_prefix="generated")
            local_file = tmp_dir / f"file_{idx}"
            await storage.download_to_file_bounded(
                obj_key,
                local_file,
                max_bytes=MAX_BUILD_OUTPUT_FILE_BYTES,
            )
            files_map[rel_path] = await asyncio.to_thread(local_file.read_bytes)

        zip_bytes, included_files = build_safe_zip_bytes(files_map)
        export_id = uuid4()
        export_key = validate_object_key(
            f"exports/{generation.project_id}/{generation.id}/{export_id}.zip",
            expected_prefix="exports",
        )
        zip_path = tmp_dir / "export.zip"
        await asyncio.to_thread(zip_path.write_bytes, zip_bytes)
        await storage.upload_from_file(export_key, zip_path, content_type="application/zip")
    finally:
        await asyncio.to_thread(shutil.rmtree, tmp_dir, True)

    download_url = await storage.create_presigned_get_url(
        key=export_key,
        expires_in_seconds=settings.s3_presign_download_ttl_seconds,
    )
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.s3_presign_download_ttl_seconds)
    archive_sha = hashlib.sha256(zip_bytes).hexdigest()

    session.add(
        AuditEvent(
            actor_user_id=owner.id,
            action="generation.exported",
            resource_type="generation",
            resource_id=generation.id,
            metadata_json={
                "project_id": str(generation.project_id),
                "export_id": str(export_id),
                "object_key": export_key,
                "sha256": archive_sha,
                "byte_size": len(zip_bytes),
                "file_count": len(included_files),
                "request_id": request_id,
            },
        )
    )
    await session.commit()

    return ExportResponse(
        export_id=export_id,
        generation_id=generation.id,
        project_id=generation.project_id,
        object_key=export_key,
        download_url=download_url,
        sha256=archive_sha,
        byte_size=len(zip_bytes),
        file_count=len(included_files),
        included_files=included_files,
        expires_at=expires_at,
    )
