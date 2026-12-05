import asyncio
import logging
from typing import Any
from uuid import UUID

from arq import Retry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.outbox import dispatch_pending_outbox_events
from app.infrastructure.models import Asset, AuditEvent, Job, utc_now

logger = logging.getLogger(__name__)


async def ping(_ctx: dict[str, Any]) -> str:
    """Minimal smoke task verifying ARQ worker execution."""
    return "pong"


async def dispatch_outbox_cron(ctx: dict[str, Any]) -> int:
    """Periodic worker task draining pending outbox events into ARQ."""
    session_factory: async_sessionmaker[AsyncSession] | None = ctx.get("session_factory")
    redis_pool = ctx.get("redis")
    if session_factory is None or redis_pool is None:
        return 0
    async with session_factory() as session:
        return await dispatch_pending_outbox_events(session, redis_pool)


async def run_demo_job(ctx: dict[str, Any], job_id_str: str) -> dict[str, Any]:
    """Execute the Phase 4 harmless demo job with idempotency and bounded retries."""
    session_factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    job_id = UUID(job_id_str)
    job_try = int(ctx.get("job_try", 1))

    async with session_factory() as session:
        stmt = select(Job).where(Job.id == job_id).with_for_update()
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None:
            logger.warning("Worker received unknown job_id %s", job_id)
            return {"status": "missing", "skipped": True}

        if job.status in {"completed", "failed", "cancelled"}:
            return {"status": job.status, "skipped": True}

        if job.started_at is None:
            job.started_at = utc_now()
        job.status = "running"
        job.stage = "queue_claimed"
        job.progress = max(job.progress, 20)
        job.error_code = None
        job.error_detail = None

        simulate_failures = int(job.payload_json.get("simulate_failures", 0) or 0)
        step_delay_ms = int(job.payload_json.get("step_delay_ms", 250) or 0)
        max_retries = job.max_retries
        asset_id = job.asset_id
        await session.commit()

    if step_delay_ms > 0:
        await asyncio.sleep(step_delay_ms / 1000.0)

    # Check simulated recoverable/exhausted failures deterministically by job_try
    if job_try <= simulate_failures:
        async with session_factory() as session:
            stmt = select(Job).where(Job.id == job_id).with_for_update()
            job = (await session.execute(stmt)).scalar_one_or_none()
            if job is None or job.status in {"completed", "failed"}:
                return {"status": "skipped", "skipped": True}

            if job_try <= max_retries:
                job.retries = job_try
                job.status = "retrying"
                job.stage = "retry_scheduled"
                job.error_code = "DEMO_TRANSIENT_FAILURE"
                job.error_detail = (
                    f"Simulated transient failure on attempt {job_try}/{max_retries + 1}."
                )
                await session.commit()
                defer_seconds = 1 if step_delay_ms > 0 else 0
                raise Retry(defer=defer_seconds)

            job.retries = max_retries
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "DEMO_MAX_RETRIES_EXCEEDED"
            job.error_detail = (
                f"Job permanently failed after exhausting {max_retries} bounded retries."
            )
            job.completed_at = utc_now()
            session.add(
                AuditEvent(
                    actor_user_id=job.owner_id,
                    action="job.failed",
                    resource_type="job",
                    resource_id=job.id,
                    metadata_json={
                        "error_code": job.error_code,
                        "retries": job.retries,
                    },
                )
            )
            await session.commit()
            return {"status": "failed", "skipped": False}

    # Intermediate progress update
    asset_summary: dict[str, Any] | None = None
    async with session_factory() as session:
        stmt = select(Job).where(Job.id == job_id).with_for_update()
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None or job.status in {"completed", "failed"}:
            return {"status": "skipped", "skipped": True}

        if asset_id is not None:
            asset = await session.get(Asset, asset_id)
            if asset is not None:
                asset_summary = {
                    "asset_id": str(asset.id),
                    "mime_type": asset.normalized_mime_type or asset.mime_type,
                    "width": asset.width,
                    "height": asset.height,
                    "checksum_sha256": asset.checksum_sha256,
                    "normalized_object_key": asset.normalized_object_key,
                }

        job.stage = "verifying_asset_metadata"
        job.progress = 60
        await session.commit()

    if step_delay_ms > 0:
        await asyncio.sleep(step_delay_ms / 1000.0)

    # Final completion update
    async with session_factory() as session:
        stmt = select(Job).where(Job.id == job_id).with_for_update()
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None or job.status in {"completed", "failed"}:
            return {"status": "skipped", "skipped": True}

        job.status = "completed"
        job.stage = "completed"
        job.progress = 100
        job.error_code = None
        job.error_detail = None
        job.completed_at = utc_now()
        job.result_json = {
            "demo": True,
            "attempt": job_try,
            "asset": asset_summary,
            "message": "Phase 4 durable queue & normalized asset check completed.",
        }
        session.add(
            AuditEvent(
                actor_user_id=job.owner_id,
                action="job.completed",
                resource_type="job",
                resource_id=job.id,
                metadata_json={"project_id": str(job.project_id) if job.project_id else None},
            )
        )
        await session.commit()

    return {"status": "completed", "skipped": False}
