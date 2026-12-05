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
from app.builds.docker_runner import (
    BuildSandboxPort,
    SandboxBlockedError,
    get_build_runner,
)
from app.builds.validators import (
    ALLOWED_BUILD_INPUT_PATHS,
    MAX_BUILD_INPUT_FILE_BYTES,
    SandboxSecurityError,
)
from app.core.config import get_settings
from app.domain.analyses import VisionAnalysisBundle
from app.domain.assets import validate_object_key
from app.domain.design_spec import DesignSpec
from app.generation.gemini import get_design_spec_provider
from app.generation.interfaces import (
    DesignSpecGenerationError,
    DesignSpecGeneratorPort,
    GenerationContext,
)
from app.generation.renderer import DeterministicReactRenderer, RenderSecurityError
from app.infrastructure.models import (
    Analysis,
    Asset,
    AuditEvent,
    Build,
    Generation,
    Job,
    Project,
    utc_now,
)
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


def _assert_spec_asset_refs_allowed(spec: DesignSpec, allowed_asset_id: UUID) -> None:
    """Reject any `asset:<uuid>` reference not belonging to the approved asset."""
    expected_ref = f"asset:{allowed_asset_id}"

    def _walk(node: Any) -> None:
        for attr in ("asset_ref", "image_asset_ref"):
            val = getattr(node, attr, None)
            if isinstance(val, str) and val.startswith("asset:") and val != expected_ref:
                raise RenderSecurityError(f"Unauthorized asset reference in DesignSpec: {val}")
        for child in getattr(node, "children", None) or []:
            _walk(child)

    _walk(spec.root)


async def run_generation_job(ctx: dict[str, Any], job_id_str: str) -> dict[str, Any]:
    """Generate a validated DesignSpec via Gemini/fake provider and render React output."""
    session_factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    settings = get_settings()
    storage: ObjectStoragePort = ctx.get("storage") or S3ObjectStorage(settings)
    renderer: DeterministicReactRenderer = ctx.get("react_renderer") or DeterministicReactRenderer(
        template_dir=settings.react_template_dir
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

        generation_id_raw = job.payload_json.get("generation_id")
        analysis_id_raw = job.payload_json.get("analysis_id")
        asset_id_raw = job.payload_json.get("asset_id") or (
            str(job.asset_id) if job.asset_id else None
        )
        if not generation_id_raw or not analysis_id_raw or not asset_id_raw:
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "INVALID_GENERATION_JOB_PAYLOAD"
            job.error_detail = "Missing generation_id, analysis_id, or asset_id in payload."
            job.completed_at = utc_now()
            await session.commit()
            return {"status": "failed", "skipped": False}

        generation_id = UUID(str(generation_id_raw))
        analysis_id = UUID(str(analysis_id_raw))
        asset_id = UUID(str(asset_id_raw))

        generation = await session.get(Generation, generation_id)
        analysis = await session.get(Analysis, analysis_id)
        asset = await session.get(Asset, asset_id)
        project = await session.get(Project, job.project_id) if job.project_id else None

        if (
            generation is None
            or analysis is None
            or asset is None
            or project is None
            or not asset.normalized_object_key
        ):
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "GENERATION_INPUT_UNAVAILABLE"
            job.error_detail = "Required generation inputs are missing or incomplete."
            job.completed_at = utc_now()
            if generation is not None:
                generation.status = "failed"
                generation.error_code = "GENERATION_INPUT_UNAVAILABLE"
            await session.commit()
            return {"status": "failed", "skipped": False}

        previous_spec: dict[str, Any] | None = None
        if generation.parent_generation_id is not None:
            parent_gen = await session.get(Generation, generation.parent_generation_id)
            if parent_gen is not None and parent_gen.design_spec:
                previous_spec = parent_gen.design_spec

        if job.started_at is None:
            job.started_at = utc_now()
        job.status = "running"
        job.stage = "loading_vision_context"
        job.progress = max(job.progress, 15)
        job.error_code = None
        job.error_detail = None
        generation.status = "running"

        normalized_key = asset.normalized_object_key
        asset_mime_type = asset.normalized_mime_type or "image/png"
        project_name = project.name
        refinement_prompt = generation.refinement_notes
        max_retries = job.max_retries
        owner_id = job.owner_id
        project_id = job.project_id

        vision_bundle = VisionAnalysisBundle.model_validate(
            {
                "vision_model_version": analysis.vision_model_version,
                "ocr_output": analysis.ocr_output,
                "detected_regions": analysis.detected_regions,
                "layout_observations": analysis.layout_observations,
                "runtime_versions": analysis.runtime_versions,
            }
        )
        await session.commit()

    work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_gen_"))
    norm_path = work_dir / "normalized.png"
    render_dir = work_dir / "rendered"
    render_dir.mkdir(parents=True, exist_ok=True)
    started_perf = time.perf_counter()

    try:
        try:
            provider: DesignSpecGeneratorPort = ctx.get(
                "design_spec_provider"
            ) or get_design_spec_provider(settings)
            await storage.download_to_file_bounded(
                normalized_key,
                norm_path,
                max_bytes=settings.upload_max_bytes,
            )
            image_bytes = await asyncio.to_thread(norm_path.read_bytes)

            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}
                job.stage = "generating_design_spec"
                job.progress = 40
                await session.commit()

            gen_ctx = GenerationContext(
                project_id=project_id or generation.project_id,
                project_name=project_name,
                asset_id=asset_id,
                asset_mime_type=asset_mime_type,
                image_bytes=image_bytes,
                vision_bundle=vision_bundle,
                refinement_prompt=refinement_prompt,
                previous_spec=previous_spec,
            )
            provider_result = await provider.generate_design_spec(gen_ctx)
            _assert_spec_asset_refs_allowed(provider_result.spec, asset_id)

            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}
                job.stage = "rendering_react_template"
                job.progress = 75
                await session.commit()

            render_result = await asyncio.to_thread(renderer.render, provider_result.spec)
            rendered_prefix = f"generated/{project_id}/{generation_id}"

            for rel_path, content in render_result.files.items():
                object_key = validate_object_key(
                    f"{rendered_prefix}/{rel_path}",
                    expected_prefix="generated",
                )
                local_file = render_dir / rel_path
                await asyncio.to_thread(local_file.parent.mkdir, parents=True, exist_ok=True)
                await asyncio.to_thread(local_file.write_bytes, content)
                content_type = (
                    "application/json"
                    if rel_path.endswith(".json")
                    else "text/plain; charset=utf-8"
                )
                await storage.upload_from_file(object_key, local_file, content_type=content_type)

            duration_ms = max(1, int((time.perf_counter() - started_perf) * 1000))
        except Exception as exc:
            is_retryable = isinstance(exc, DesignSpecGenerationError) and exc.error_code in {
                "gemini_provider_error"
            }
            logger.warning(
                "Generation attempt %s failed for job %s: %s",
                job_try,
                job_id,
                type(exc).__name__,
            )
            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                generation = await session.get(Generation, generation_id)
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}

                if is_retryable and job_try <= max_retries:
                    job.retries = job_try
                    job.status = "retrying"
                    job.stage = "retry_scheduled"
                    job.error_code = exc.error_code
                    job.error_detail = f"Attempt {job_try} failed ({type(exc).__name__}); retrying."
                    await session.commit()
                    raise Retry(defer=job_try * 2) from exc

                err_code = (
                    exc.error_code
                    if isinstance(exc, DesignSpecGenerationError)
                    else (
                        "RENDER_SECURITY_VIOLATION"
                        if isinstance(exc, RenderSecurityError)
                        else "GENERATION_FAILED"
                    )
                )
                job.retries = min(job_try, max_retries)
                job.status = "failed"
                job.stage = "failed"
                job.error_code = err_code
                job.error_detail = f"Generation failed ({type(exc).__name__})."
                job.completed_at = utc_now()
                if generation is not None:
                    generation.status = "failed"
                    generation.error_code = err_code
                session.add(
                    AuditEvent(
                        actor_user_id=owner_id,
                        action="generation.failed",
                        resource_type="generation",
                        resource_id=generation_id,
                        metadata_json={"job_id": str(job_id), "error_code": err_code},
                    )
                )
                await session.commit()
                return {"status": "failed", "skipped": False}

        async with session_factory() as session:
            job = (
                await session.execute(select(Job).where(Job.id == job_id).with_for_update())
            ).scalar_one_or_none()
            generation = await session.get(Generation, generation_id)
            if job is None or generation is None or job.status in {"completed", "failed"}:
                return {"status": "skipped", "skipped": True}

            generation.spec_schema_version = provider_result.spec.schema_version
            generation.design_spec = provider_result.spec.model_dump(mode="json")
            generation.provider_name = provider_result.provider_name
            generation.model_version = provider_result.model_version
            generation.prompt_version = provider_result.prompt_version
            generation.repair_iterations = provider_result.repair_iterations
            generation.clarification_notes = provider_result.clarification_notes
            generation.token_usage_json = provider_result.token_usage
            generation.rendered_prefix = rendered_prefix
            generation.rendered_manifest_json = render_result.manifest
            generation.duration_ms = duration_ms
            generation.status = "completed"
            generation.error_code = None

            job.status = "completed"
            job.stage = "completed"
            job.progress = 100
            job.error_code = None
            job.error_detail = None
            job.completed_at = utc_now()
            job.result_json = {
                "generation_id": str(generation.id),
                "version": generation.version,
                "provider_name": generation.provider_name,
                "model_version": generation.model_version,
                "repair_iterations": generation.repair_iterations,
                "rendered_prefix": rendered_prefix,
                "duration_ms": duration_ms,
            }
            session.add(
                AuditEvent(
                    actor_user_id=owner_id,
                    action="generation.completed",
                    resource_type="generation",
                    resource_id=generation.id,
                    metadata_json={
                        "project_id": str(project_id) if project_id else None,
                        "job_id": str(job.id),
                        "version": generation.version,
                        "provider_name": generation.provider_name,
                        "model_version": generation.model_version,
                        "repair_iterations": generation.repair_iterations,
                        "duration_ms": duration_ms,
                    },
                )
            )
            await session.commit()

        return {"status": "completed", "skipped": False, "generation_id": str(generation_id)}
    finally:
        await asyncio.to_thread(shutil.rmtree, work_dir, True)


async def run_build_job(ctx: dict[str, Any], job_id_str: str) -> dict[str, Any]:
    """Execute an isolated build sandbox over approved rendered Generation files."""
    session_factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    settings = get_settings()
    storage: ObjectStoragePort = ctx.get("storage") or S3ObjectStorage(settings)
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

        build_id_raw = job.payload_json.get("build_id")
        generation_id_raw = job.payload_json.get("generation_id")
        if not build_id_raw or not generation_id_raw:
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "INVALID_BUILD_JOB_PAYLOAD"
            job.error_detail = "Missing build_id or generation_id in build payload."
            job.completed_at = utc_now()
            await session.commit()
            return {"status": "failed", "skipped": False}

        build_id = UUID(str(build_id_raw))
        generation_id = UUID(str(generation_id_raw))
        build = await session.get(Build, build_id)
        generation = await session.get(Generation, generation_id)
        if (
            build is None
            or generation is None
            or generation.status != "completed"
            or not generation.rendered_prefix
        ):
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "BUILD_INPUT_UNAVAILABLE"
            job.error_detail = "Completed generation output is unavailable for build."
            job.completed_at = utc_now()
            if build is not None:
                build.status = "failed"
                build.error_code = "BUILD_INPUT_UNAVAILABLE"
            await session.commit()
            return {"status": "failed", "skipped": False}

        if job.started_at is None:
            job.started_at = utc_now()
        job.status = "running"
        job.stage = "staging_validated_inputs"
        job.progress = max(job.progress, 20)
        job.error_code = None
        job.error_detail = None
        build.status = "running"
        rendered_prefix = generation.rendered_prefix.rstrip("/")
        owner_id = job.owner_id
        project_id = build.project_id
        max_retries = job.max_retries
        await session.commit()

    work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_build_work_"))
    try:
        try:
            runner: BuildSandboxPort = ctx.get("build_runner") or get_build_runner(settings)
            staged_inputs: dict[str, bytes] = {}
            for idx, rel_path in enumerate(sorted(ALLOWED_BUILD_INPUT_PATHS)):
                obj_key = validate_object_key(
                    f"{rendered_prefix}/{rel_path}",
                    expected_prefix="generated",
                )
                local_in = work_dir / f"in_{idx}"
                await storage.download_to_file_bounded(
                    obj_key,
                    local_in,
                    max_bytes=MAX_BUILD_INPUT_FILE_BYTES,
                )
                staged_inputs[rel_path] = await asyncio.to_thread(local_in.read_bytes)

            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}
                job.stage = "running_isolated_build"
                job.progress = 55
                await session.commit()

            outcome = await runner.execute(
                build_id=build_id,
                input_files=staged_inputs,
                workspace_root=work_dir,
            )

            artifact_prefix = f"artifacts/{project_id}/{generation_id}/{build_id}"
            dist_prefix = f"{artifact_prefix}/dist"
            manifest_files: dict[str, Any] = {}
            total_bytes = 0

            for idx, item in enumerate(outcome.artifacts):
                dist_key = validate_object_key(
                    f"{dist_prefix}/{item.rel_path}",
                    expected_prefix="artifacts",
                )
                out_file = work_dir / f"dist_{idx}"
                await asyncio.to_thread(out_file.write_bytes, item.content)
                content_type = (
                    "text/html; charset=utf-8"
                    if item.rel_path.endswith(".html")
                    else (
                        "application/javascript; charset=utf-8"
                        if item.rel_path.endswith(".js")
                        else (
                            "text/css; charset=utf-8"
                            if item.rel_path.endswith(".css")
                            else "application/octet-stream"
                        )
                    )
                )
                await storage.upload_from_file(dist_key, out_file, content_type=content_type)
                manifest_files[item.rel_path] = {
                    "sha256": item.sha256,
                    "size_bytes": item.size_bytes,
                }
                total_bytes += item.size_bytes

            log_key = validate_object_key(
                f"{artifact_prefix}/build.log",
                expected_prefix="artifacts",
            )
            log_file = work_dir / "build.log"
            await asyncio.to_thread(log_file.write_text, outcome.log_text, encoding="utf-8")
            await storage.upload_from_file(
                log_key, log_file, content_type="text/plain; charset=utf-8"
            )
            index_key = validate_object_key(
                f"{dist_prefix}/index.html", expected_prefix="artifacts"
            )
        except Exception as exc:
            logger.warning(
                "Build attempt %s failed for job %s: %s",
                job_try,
                job_id,
                type(exc).__name__,
            )
            is_retryable = (
                isinstance(exc, SandboxSecurityError)
                and not isinstance(exc, SandboxBlockedError)
                and exc.error_code == "BUILD_CONTAINER_FAILED"
            )
            async with session_factory() as session:
                job = (
                    await session.execute(select(Job).where(Job.id == job_id).with_for_update())
                ).scalar_one_or_none()
                build = await session.get(Build, build_id)
                if job is None or job.status in {"completed", "failed"}:
                    return {"status": "skipped", "skipped": True}

                err_code = (
                    exc.error_code
                    if isinstance(exc, SandboxSecurityError)
                    else "BUILD_EXECUTION_FAILED"
                )
                if is_retryable and job_try <= max_retries:
                    job.retries = job_try
                    job.status = "retrying"
                    job.stage = "retry_scheduled"
                    job.error_code = err_code
                    job.error_detail = f"Build attempt {job_try} failed; retrying."
                    await session.commit()
                    raise Retry(defer=job_try * 2) from exc

                job.retries = min(job_try, max_retries)
                job.status = "failed"
                job.stage = "failed"
                job.error_code = err_code
                job.error_detail = f"Build failed ({err_code})."
                job.completed_at = utc_now()
                if build is not None:
                    build.status = "failed"
                    build.error_code = err_code
                session.add(
                    AuditEvent(
                        actor_user_id=owner_id,
                        action="build.failed",
                        resource_type="build",
                        resource_id=build_id,
                        metadata_json={"job_id": str(job_id), "error_code": err_code},
                    )
                )
                await session.commit()
                return {"status": "failed", "skipped": False}

        async with session_factory() as session:
            job = (
                await session.execute(select(Job).where(Job.id == job_id).with_for_update())
            ).scalar_one_or_none()
            build = await session.get(Build, build_id)
            if job is None or build is None or job.status in {"completed", "failed"}:
                return {"status": "skipped", "skipped": True}

            build.build_image_version = outcome.build_image_version
            build.sandbox_mode = outcome.sandbox_mode
            build.isolation_verified = outcome.isolation_verified
            build.logs_object_key = log_key
            build.artifact_prefix = dist_prefix
            build.artifact_object_key = index_key
            build.artifact_manifest_json = {
                "file_count": len(manifest_files),
                "total_bytes": total_bytes,
                "files": manifest_files,
            }
            build.duration_ms = outcome.duration_ms
            build.status = "completed"
            build.error_code = None

            job.status = "completed"
            job.stage = "completed"
            job.progress = 100
            job.error_code = None
            job.error_detail = None
            job.completed_at = utc_now()
            job.result_json = {
                "build_id": str(build.id),
                "sandbox_mode": build.sandbox_mode,
                "isolation_verified": build.isolation_verified,
                "artifact_prefix": dist_prefix,
                "duration_ms": outcome.duration_ms,
            }
            session.add(
                AuditEvent(
                    actor_user_id=owner_id,
                    action="build.completed",
                    resource_type="build",
                    resource_id=build.id,
                    metadata_json={
                        "project_id": str(project_id),
                        "generation_id": str(generation_id),
                        "job_id": str(job.id),
                        "sandbox_mode": build.sandbox_mode,
                        "isolation_verified": build.isolation_verified,
                        "duration_ms": outcome.duration_ms,
                    },
                )
            )
            await session.commit()

        return {"status": "completed", "skipped": False, "build_id": str(build_id)}
    finally:
        await asyncio.to_thread(shutil.rmtree, work_dir, True)
