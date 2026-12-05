from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.projects import get_owned_project
from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.domain.analyses import VISION_ANALYSIS_JOB_TYPE, AnalysisCreateRequest
from app.infrastructure.models import Analysis, Asset, AuditEvent, Job, OutboxEvent, Project, User


async def enqueue_analysis(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
    payload: AnalysisCreateRequest,
    settings: Settings,
    idempotency_key: str | None = None,
    request_id: str | None = None,
) -> tuple[Analysis, Job, bool]:
    """Create Analysis, durable Job, and OutboxEvent atomically for an owned asset."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)

    asset_stmt = select(Asset).where(
        Asset.id == payload.asset_id,
        Asset.project_id == project.id,
        Asset.owner_id == owner.id,
    )
    asset = (await session.execute(asset_stmt)).scalar_one_or_none()
    if asset is None:
        raise NotFoundError("Referenced asset not found.")
    if asset.processing_status != "ready" or not asset.normalized_object_key:
        raise UnprocessableEntityError(
            "Asset must complete validation and normalization before running analysis.",
            error_code="asset_not_ready",
        )

    clean_key = idempotency_key.strip() if idempotency_key else None
    if clean_key:
        existing_job_stmt = select(Job).where(
            Job.owner_id == owner.id,
            Job.job_type == VISION_ANALYSIS_JOB_TYPE,
            Job.idempotency_key == clean_key,
        )
        existing_job = (await session.execute(existing_job_stmt)).scalar_one_or_none()
        if existing_job is not None:
            existing_analysis = (
                await session.execute(select(Analysis).where(Analysis.job_id == existing_job.id))
            ).scalar_one_or_none()
            if existing_analysis is not None:
                return existing_analysis, existing_job, False

    job_id = uuid4()
    analysis_id = uuid4()
    vision_model_version = (
        f"{settings.ocr_provider}:{settings.ocr_model_version}_{settings.ocr_lang}"
        f"+{settings.vision_detector_provider}"
    )

    job = Job(
        id=job_id,
        owner_id=owner.id,
        project_id=project.id,
        asset_id=asset.id,
        job_type=VISION_ANALYSIS_JOB_TYPE,
        idempotency_key=clean_key,
        status="queued",
        stage="queued",
        progress=0,
        retries=0,
        max_retries=settings.job_max_retries,
        payload_json={
            "analysis_id": str(analysis_id),
            "asset_id": str(asset.id),
        },
        result_json={},
    )
    analysis = Analysis(
        id=analysis_id,
        project_id=project.id,
        asset_id=asset.id,
        job_id=job_id,
        vision_model_version=vision_model_version,
        ocr_output={},
        detected_regions=[],
        layout_observations={},
        runtime_versions={},
        status="pending",
    )
    outbox = OutboxEvent(
        aggregate_type="job",
        aggregate_id=job_id,
        event_type="job.enqueue",
        payload_json={
            "job_id": str(job_id),
            "task_name": "run_vision_analysis_job",
        },
        status="pending",
    )
    audit = AuditEvent(
        actor_user_id=owner.id,
        action="analysis.requested",
        resource_type="analysis",
        resource_id=analysis_id,
        metadata_json={
            "project_id": str(project.id),
            "asset_id": str(asset.id),
            "job_id": str(job_id),
            "vision_model_version": vision_model_version,
        },
        request_id=request_id,
    )

    session.add(job)
    await session.flush()
    session.add_all([analysis, outbox, audit])
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if clean_key:
            existing_job_stmt = select(Job).where(
                Job.owner_id == owner.id,
                Job.job_type == VISION_ANALYSIS_JOB_TYPE,
                Job.idempotency_key == clean_key,
            )
            existing_job = (await session.execute(existing_job_stmt)).scalar_one_or_none()
            if existing_job is not None:
                existing_analysis = (
                    await session.execute(
                        select(Analysis).where(Analysis.job_id == existing_job.id)
                    )
                ).scalar_one_or_none()
                if existing_analysis is not None:
                    return existing_analysis, existing_job, False
        raise

    await session.refresh(analysis)
    await session.refresh(job)
    return analysis, job, True


async def get_owned_analysis(
    session: AsyncSession,
    *,
    owner: User,
    analysis_id: UUID,
) -> Analysis:
    """Fetch a single analysis only if its parent project is owned by the caller."""
    stmt = (
        select(Analysis)
        .join(Project, Project.id == Analysis.project_id)
        .where(Analysis.id == analysis_id, Project.owner_id == owner.id)
    )
    analysis = (await session.execute(stmt)).scalar_one_or_none()
    if analysis is None:
        raise NotFoundError("Analysis not found.")
    return analysis


async def list_project_analyses(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
) -> tuple[list[Analysis], int]:
    """List analyses belonging to an owned project newest-first."""
    await get_owned_project(session, owner=owner, project_id=project_id)

    total_stmt = select(func.count()).select_from(Analysis).where(Analysis.project_id == project_id)
    total = int((await session.execute(total_stmt)).scalar_one())

    items_stmt = (
        select(Analysis)
        .where(Analysis.project_id == project_id)
        .order_by(Analysis.created_at.desc())
        .limit(50)
    )
    items = list((await session.execute(items_stmt)).scalars().all())
    return items, total
