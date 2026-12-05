from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.projects import get_owned_project
from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.domain.jobs import DEMO_JOB_TYPE, DemoJobCreateRequest
from app.infrastructure.models import Asset, AuditEvent, Job, OutboxEvent, User


async def enqueue_demo_job(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
    payload: DemoJobCreateRequest,
    settings: Settings,
    idempotency_key: str | None = None,
    request_id: str | None = None,
) -> tuple[Job, bool]:
    """Create a durable Job and transactional OutboxEvent atomically."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)

    if payload.asset_id is not None:
        asset_stmt = select(Asset).where(
            Asset.id == payload.asset_id,
            Asset.project_id == project.id,
            Asset.owner_id == owner.id,
        )
        asset = (await session.execute(asset_stmt)).scalar_one_or_none()
        if asset is None:
            raise NotFoundError("Referenced asset not found.")
        if asset.processing_status != "ready":
            raise UnprocessableEntityError(
                "Referenced asset must complete validation before starting a job.",
                error_code="asset_not_ready",
            )

    clean_key = idempotency_key.strip() if idempotency_key else None
    if clean_key:
        existing_stmt = select(Job).where(
            Job.owner_id == owner.id,
            Job.job_type == DEMO_JOB_TYPE,
            Job.idempotency_key == clean_key,
        )
        existing = (await session.execute(existing_stmt)).scalar_one_or_none()
        if existing is not None:
            return existing, False

    job_id = uuid4()
    job = Job(
        id=job_id,
        owner_id=owner.id,
        project_id=project.id,
        asset_id=payload.asset_id,
        job_type=DEMO_JOB_TYPE,
        idempotency_key=clean_key,
        status="queued",
        stage="queued",
        progress=0,
        retries=0,
        max_retries=settings.job_max_retries,
        payload_json={
            "simulate_failures": payload.simulate_failures,
            "step_delay_ms": payload.step_delay_ms,
        },
        result_json={},
    )
    outbox = OutboxEvent(
        aggregate_type="job",
        aggregate_id=job_id,
        event_type="job.enqueue",
        payload_json={
            "job_id": str(job_id),
            "task_name": "run_demo_job",
        },
        status="pending",
    )
    audit = AuditEvent(
        actor_user_id=owner.id,
        action="job.created",
        resource_type="job",
        resource_id=job_id,
        metadata_json={
            "project_id": str(project.id),
            "job_type": DEMO_JOB_TYPE,
            "asset_id": str(payload.asset_id) if payload.asset_id else None,
        },
        request_id=request_id,
    )

    session.add_all([job, outbox, audit])
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if clean_key:
            existing_stmt = select(Job).where(
                Job.owner_id == owner.id,
                Job.job_type == DEMO_JOB_TYPE,
                Job.idempotency_key == clean_key,
            )
            existing = (await session.execute(existing_stmt)).scalar_one_or_none()
            if existing is not None:
                return existing, False
        raise

    await session.refresh(job)
    return job, True


async def get_owned_job(
    session: AsyncSession,
    *,
    owner: User,
    job_id: UUID,
) -> Job:
    """Fetch a single job only if owned by the caller."""
    stmt = select(Job).where(Job.id == job_id, Job.owner_id == owner.id)
    job = (await session.execute(stmt)).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Job not found.")
    return job


async def list_project_jobs(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Job], int]:
    """List jobs belonging to an owned project ordered newest-first."""
    await get_owned_project(session, owner=owner, project_id=project_id)

    total_stmt = (
        select(func.count())
        .select_from(Job)
        .where(Job.project_id == project_id, Job.owner_id == owner.id)
    )
    total = int((await session.execute(total_stmt)).scalar_one())

    items_stmt = (
        select(Job)
        .where(Job.project_id == project_id, Job.owner_id == owner.id)
        .order_by(Job.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(items_stmt)).scalars().all())
    return items, total
