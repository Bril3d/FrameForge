import asyncio
import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from arq import Retry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.outbox import dispatch_pending_outbox_events
from app.core.config import get_settings
from app.infrastructure.models import Analysis, Asset, AuditEvent, Job, utc_now
from app.infrastructure.storage import ObjectStoragePort, S3ObjectStorage
from app.vision.detector import get_region_detector
from app.vision.ocr import get_ocr_provider
from app.vision.pipeline import VisionPipeline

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


async def run_vision_analysis_job(ctx: dict[str, Any], job_id_str: str) -> dict[str, Any]:
    """Execute CPU-bound OCR + region/layout pipeline in the ARQ worker."""
    session_factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    settings = get_settings()
    storage: ObjectStoragePort = ctx.get("storage") or S3ObjectStorage(settings)
    pipeline: VisionPipeline = ctx.get("vision_pipeline") or VisionPipeline(
        ocr_provider=get_ocr_provider(settings),
        region_detector=get_region_detector(settings),
    )

    job_id = UUID(job_id_str)
    job_try = int(ctx.get("job_try", 1))

    async with session_factory() as session:
        job = (
            await session.execute(select(Job).where(Job.id == job_id).with_for_update())
        ).scalar_one_or_none()
        if job is None:
            return {"status": "missing", "skipped": True}
        if job.status in {"completed", "failed", "cancelled"}:
            return {"status": job.status, "skipped": True}

        analysis_id_raw = job.payload_json.get("analysis_id")
        asset_id_raw = job.payload_json.get("asset_id") or (
            str(job.asset_id) if job.asset_id else None
        )
        if not analysis_id_raw or not asset_id_raw:
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "INVALID_ANALYSIS_JOB_PAYLOAD"
            job.error_detail = "Missing analysis_id or asset_id in job payload."
            job.completed_at = utc_now()
            await session.commit()
            return {"status": "failed", "skipped": False}

        analysis_id = UUID(str(analysis_id_raw))
        asset_id = UUID(str(asset_id_raw))
        analysis = await session.get(Analysis, analysis_id)
        asset = await session.get(Asset, asset_id)
        if analysis is None or asset is None or not asset.normalized_object_key:
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "ANALYSIS_ASSET_UNAVAILABLE"
            job.error_detail = "Normalized asset for analysis was not found."
            job.completed_at = utc_now()
            if analysis is not None:
                analysis.status = "failed"
                analysis.error_code = "ANALYSIS_ASSET_UNAVAILABLE"
            await session.commit()
            return {"status": "failed", "skipped": False}

        if job.started_at is None:
            job.started_at = utc_now()
        job.status = "running"
        job.stage = "loading_normalized_asset"
        job.progress = max(job.progress, 15)
        job.error_code = None
        job.error_detail = None
        analysis.status = "running"
        normalized_key = asset.normalized_object_key
        img_width = int(asset.width or 1)
        img_height = int(asset.height or 1)
        max_retries = job.max_retries
        owner_id = job.owner_id
        project_id = job.project_id
        await session.commit()

    work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_vision_"))
    norm_path = work_dir / "normalized.png"
    started_perf = time.perf_counter()

    try:
        try:
            await storage.download_to_file_bounded(
                normalized_key,
                norm_path,
                max_bytes=settings.upload_max_bytes,
            )

            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}
                job.stage = "running_ocr"
                job.progress = 45
                await session.commit()

            bundle = await asyncio.to_thread(
                pipeline.run,
                norm_path,
                width=img_width,
                height=img_height,
            )
            duration_ms = max(1, int((time.perf_counter() - started_perf) * 1000))
        except Exception as exc:
            logger.warning(
                "Vision analysis attempt %s failed for job %s: %s",
                job_try,
                job_id,
                type(exc).__name__,
            )
            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                analysis = await session.get(Analysis, analysis_id)
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}

                if not isinstance(exc, NotImplementedError) and job_try <= max_retries:
                    job.retries = job_try
                    job.status = "retrying"
                    job.stage = "retry_scheduled"
                    job.error_code = "VISION_PROCESSING_RETRY"
                    job.error_detail = f"Attempt {job_try} failed ({type(exc).__name__}); retrying."
                    await session.commit()
                    raise Retry(defer=job_try * 2) from exc

                err_code = (
                    "DETECTOR_NOT_IMPLEMENTED"
                    if isinstance(exc, NotImplementedError)
                    else "VISION_PROCESSING_FAILED"
                )
                job.retries = min(job_try, max_retries)
                job.status = "failed"
                job.stage = "failed"
                job.error_code = err_code
                job.error_detail = f"Vision pipeline failed ({type(exc).__name__})."
                job.completed_at = utc_now()
                if analysis is not None:
                    analysis.status = "failed"
                    analysis.error_code = err_code
                session.add(
                    AuditEvent(
                        actor_user_id=owner_id,
                        action="analysis.failed",
                        resource_type="analysis",
                        resource_id=analysis_id,
                        metadata_json={"job_id": str(job_id), "error_code": err_code},
                    )
                )
                await session.commit()
                return {"status": "failed", "skipped": False}

        async with session_factory() as session:
            job = (
                await session.execute(select(Job).where(Job.id == job_id).with_for_update())
            ).scalar_one_or_none()
            analysis = await session.get(Analysis, analysis_id)
            if job is None or analysis is None or job.status in {"completed", "failed"}:
                return {"status": "skipped", "skipped": True}

            analysis.vision_model_version = bundle.vision_model_version
            analysis.ocr_output = bundle.ocr_output.model_dump()
            analysis.detected_regions = [r.model_dump() for r in bundle.detected_regions]
            analysis.layout_observations = bundle.layout_observations.model_dump()
            analysis.runtime_versions = bundle.runtime_versions.model_dump()
            analysis.duration_ms = duration_ms
            analysis.status = "completed"
            analysis.error_code = None

            job.status = "completed"
            job.stage = "completed"
            job.progress = 100
            job.error_code = None
            job.error_detail = None
            job.completed_at = utc_now()
            job.result_json = {
                "analysis_id": str(analysis.id),
                "duration_ms": duration_ms,
                "ocr_block_count": bundle.ocr_output.block_count,
                "region_count": len(bundle.detected_regions),
                "vision_model_version": bundle.vision_model_version,
            }
            session.add(
                AuditEvent(
                    actor_user_id=owner_id,
                    action="analysis.completed",
                    resource_type="analysis",
                    resource_id=analysis.id,
                    metadata_json={
                        "project_id": str(project_id) if project_id else None,
                        "job_id": str(job.id),
                        "duration_ms": duration_ms,
                        "ocr_block_count": bundle.ocr_output.block_count,
                        "region_count": len(bundle.detected_regions),
                    },
                )
            )
            await session.commit()

        return {"status": "completed", "skipped": False, "analysis_id": str(analysis_id)}
    finally:
        await asyncio.to_thread(shutil.rmtree, work_dir, True)
