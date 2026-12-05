import shutil
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.projects import get_owned_project
from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.domain.assets import validate_object_key
from app.domain.design_spec import DESIGN_SPEC_SCHEMA_VERSION
from app.domain.generations import (
    GENERATION_JOB_TYPE,
    GenerationCreateRequest,
    GenerationRefinementRequest,
    GenerationSourceResponse,
)
from app.generation.interfaces import GENERATION_PROMPT_VERSION, GENERATOR_VERSION
from app.infrastructure.models import (
    Analysis,
    AuditEvent,
    Generation,
    Job,
    OutboxEvent,
    Project,
    User,
)
from app.infrastructure.storage import ObjectStoragePort


async def _allocate_next_generation_version(session: AsyncSession, *, project_id: UUID) -> int:
    """Lock the owning Project row and allocate a strictly monotonic generation version."""
    await session.execute(select(Project.id).where(Project.id == project_id).with_for_update())
    current_max = (
        await session.execute(
            select(func.coalesce(func.max(Generation.version), 0)).where(
                Generation.project_id == project_id
            )
        )
    ).scalar_one()
    return int(current_max) + 1


async def enqueue_generation(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
    payload: GenerationCreateRequest,
    settings: Settings,
    idempotency_key: str | None = None,
    request_id: str | None = None,
) -> tuple[Generation, Job, bool]:
    """Create immutable Generation, durable Job, and OutboxEvent atomically."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)

    analysis_stmt = select(Analysis).where(
        Analysis.id == payload.analysis_id,
        Analysis.project_id == project.id,
    )
    analysis = (await session.execute(analysis_stmt)).scalar_one_or_none()
    if analysis is None:
        raise NotFoundError("Referenced vision analysis not found.")
    if analysis.status != "completed":
        raise UnprocessableEntityError(
            "Vision analysis must complete before generating a DesignSpec.",
            error_code="analysis_not_ready",
        )

    clean_key = idempotency_key.strip() if idempotency_key else None
    if clean_key:
        existing_job_stmt = select(Job).where(
            Job.owner_id == owner.id,
            Job.job_type == GENERATION_JOB_TYPE,
            Job.idempotency_key == clean_key,
        )
        existing_job = (await session.execute(existing_job_stmt)).scalar_one_or_none()
        if existing_job is not None:
            existing_gen = (
                await session.execute(
                    select(Generation).where(Generation.job_id == existing_job.id)
                )
            ).scalar_one_or_none()
            if existing_gen is not None:
                return existing_gen, existing_job, False

    next_version = await _allocate_next_generation_version(session, project_id=project.id)
    job_id = uuid4()
    generation_id = uuid4()

    job = Job(
        id=job_id,
        owner_id=owner.id,
        project_id=project.id,
        asset_id=analysis.asset_id,
        job_type=GENERATION_JOB_TYPE,
        idempotency_key=clean_key,
        status="queued",
        stage="queued",
        progress=0,
        retries=0,
        max_retries=settings.job_max_retries,
        payload_json={
            "generation_id": str(generation_id),
            "analysis_id": str(analysis.id),
            "asset_id": str(analysis.asset_id),
        },
        result_json={},
    )
    generation = Generation(
        id=generation_id,
        project_id=project.id,
        analysis_id=analysis.id,
        parent_generation_id=None,
        job_id=job_id,
        version=next_version,
        spec_schema_version=DESIGN_SPEC_SCHEMA_VERSION,
        design_spec={},
        generator_version=GENERATOR_VERSION,
        provider_name=settings.gemini_provider,
        model_version=(
            "fake-designspec-v1" if settings.gemini_provider == "fake" else settings.gemini_model
        ),
        prompt_version=GENERATION_PROMPT_VERSION,
        status="pending",
    )
    outbox = OutboxEvent(
        aggregate_type="job",
        aggregate_id=job_id,
        event_type="job.enqueue",
        payload_json={
            "job_id": str(job_id),
            "task_name": "run_generation_job",
        },
    )
    audit = AuditEvent(
        actor_user_id=owner.id,
        action="generation.enqueued",
        resource_type="generation",
        resource_id=generation_id,
        metadata_json={
            "project_id": str(project.id),
            "analysis_id": str(analysis.id),
            "version": next_version,
            "job_id": str(job_id),
            "request_id": request_id,
        },
    )
    try:
        # Flush parent Job before dependent Generation/Outbox rows share the transaction.
        session.add(job)
        await session.flush()
        session.add_all([generation, outbox, audit])
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if clean_key:
            existing_job = (
                await session.execute(
                    select(Job).where(
                        Job.owner_id == owner.id,
                        Job.job_type == GENERATION_JOB_TYPE,
                        Job.idempotency_key == clean_key,
                    )
                )
            ).scalar_one_or_none()
            if existing_job is not None:
                existing_gen = (
                    await session.execute(
                        select(Generation).where(Generation.job_id == existing_job.id)
                    )
                ).scalar_one_or_none()
                if existing_gen is not None:
                    return existing_gen, existing_job, False
        raise

    await session.refresh(job)
    await session.refresh(generation)
    return generation, job, True


async def enqueue_refinement(
    session: AsyncSession,
    *,
    owner: User,
    generation_id: UUID,
    payload: GenerationRefinementRequest,
    settings: Settings,
    idempotency_key: str | None = None,
    request_id: str | None = None,
) -> tuple[Generation, Job, bool]:
    """Create a NEW immutable Generation version derived from an existing owned version."""
    parent = await get_owned_generation(session, owner=owner, generation_id=generation_id)
    if parent.status != "completed":
        raise UnprocessableEntityError(
            "Only completed generations can be refined into a new version.",
            error_code="parent_generation_not_ready",
        )
    if parent.analysis_id is None:
        raise UnprocessableEntityError(
            "Parent generation has no linked analysis record.",
            error_code="analysis_unavailable",
        )
    analysis = await session.get(Analysis, parent.analysis_id)
    if analysis is None or analysis.status != "completed":
        raise UnprocessableEntityError(
            "Parent generation's analysis is no longer available.",
            error_code="analysis_not_ready",
        )

    clean_key = idempotency_key.strip() if idempotency_key else None
    if clean_key:
        existing_job_stmt = select(Job).where(
            Job.owner_id == owner.id,
            Job.job_type == GENERATION_JOB_TYPE,
            Job.idempotency_key == clean_key,
        )
        existing_job = (await session.execute(existing_job_stmt)).scalar_one_or_none()
        if existing_job is not None:
            existing_gen = (
                await session.execute(
                    select(Generation).where(Generation.job_id == existing_job.id)
                )
            ).scalar_one_or_none()
            if existing_gen is not None:
                return existing_gen, existing_job, False

    next_version = await _allocate_next_generation_version(session, project_id=parent.project_id)
    job_id = uuid4()
    new_generation_id = uuid4()
    clean_instruction = payload.instruction.strip()

    job = Job(
        id=job_id,
        owner_id=owner.id,
        project_id=parent.project_id,
        asset_id=analysis.asset_id,
        job_type=GENERATION_JOB_TYPE,
        idempotency_key=clean_key,
        status="queued",
        stage="queued",
        progress=0,
        retries=0,
        max_retries=settings.job_max_retries,
        payload_json={
            "generation_id": str(new_generation_id),
            "analysis_id": str(analysis.id),
            "asset_id": str(analysis.asset_id),
            "parent_generation_id": str(parent.id),
        },
        result_json={},
    )
    generation = Generation(
        id=new_generation_id,
        project_id=parent.project_id,
        analysis_id=analysis.id,
        parent_generation_id=parent.id,
        job_id=job_id,
        version=next_version,
        spec_schema_version=DESIGN_SPEC_SCHEMA_VERSION,
        design_spec={},
        generator_version=GENERATOR_VERSION,
        provider_name=settings.gemini_provider,
        model_version=(
            "fake-designspec-v1" if settings.gemini_provider == "fake" else settings.gemini_model
        ),
        prompt_version=GENERATION_PROMPT_VERSION,
        status="pending",
        refinement_notes=clean_instruction,
    )
    outbox = OutboxEvent(
        aggregate_type="job",
        aggregate_id=job_id,
        event_type="job.enqueue",
        payload_json={
            "job_id": str(job_id),
            "task_name": "run_generation_job",
        },
    )
    audit = AuditEvent(
        actor_user_id=owner.id,
        action="generation.refinement_enqueued",
        resource_type="generation",
        resource_id=new_generation_id,
        metadata_json={
            "project_id": str(parent.project_id),
            "parent_generation_id": str(parent.id),
            "version": next_version,
            "job_id": str(job_id),
            "request_id": request_id,
        },
    )
    session.add(job)
    await session.flush()
    session.add_all([generation, outbox, audit])
    await session.commit()
    await session.refresh(job)
    await session.refresh(generation)
    return generation, job, True


async def list_project_generations(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
) -> tuple[list[Generation], int]:
    """List immutable generation versions belonging to an owned project, newest version first."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)
    stmt = (
        select(Generation)
        .where(Generation.project_id == project.id)
        .order_by(Generation.version.desc())
    )
    items = list((await session.execute(stmt)).scalars().all())
    return items, len(items)


async def get_owned_generation(
    session: AsyncSession,
    *,
    owner: User,
    generation_id: UUID,
) -> Generation:
    """Return a Generation only when its parent Project belongs to owner."""
    stmt = (
        select(Generation)
        .join(Project, Project.id == Generation.project_id)
        .where(
            Generation.id == generation_id,
            Project.owner_id == owner.id,
        )
    )
    generation = (await session.execute(stmt)).scalar_one_or_none()
    if generation is None:
        raise NotFoundError("Generation not found.")
    return generation


async def get_generation_source(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    generation_id: UUID,
) -> GenerationSourceResponse:
    """Retrieve safely rendered React TSX and DesignSpec JSON artifacts for an owned generation."""
    generation = await get_owned_generation(session, owner=owner, generation_id=generation_id)
    if generation.status != "completed" or not generation.rendered_prefix:
        raise UnprocessableEntityError(
            "Generation output has not completed rendering yet.",
            error_code="generation_not_ready",
        )

    prefix = generation.rendered_prefix.rstrip("/")
    app_key = validate_object_key(f"{prefix}/src/App.tsx", expected_prefix="generated")
    spec_key = validate_object_key(f"{prefix}/src/design-spec.json", expected_prefix="generated")

    tmp_dir = Path(tempfile.mkdtemp(prefix="ff_src_"))
    try:
        app_path = tmp_dir / "App.tsx"
        spec_path = tmp_dir / "design-spec.json"
        await storage.download_to_file_bounded(app_key, app_path, max_bytes=1024 * 1024)
        await storage.download_to_file_bounded(spec_key, spec_path, max_bytes=1024 * 1024)
        app_tsx = app_path.read_text(encoding="utf-8")
        design_spec_json = spec_path.read_text(encoding="utf-8")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    manifest_files = generation.rendered_manifest_json.get("files", {})
    files_meta = [
        {"path": path, **meta}
        for path, meta in sorted(manifest_files.items())
        if isinstance(meta, dict)
    ]
    return GenerationSourceResponse(
        generation_id=generation.id,
        version=generation.version,
        app_tsx=app_tsx,
        design_spec_json=design_spec_json,
        files=files_meta,
    )
