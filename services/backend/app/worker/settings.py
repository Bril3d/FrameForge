import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.application.outbox import dispatch_pending_outbox_events
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.generation.gemini import get_design_spec_provider
from app.generation.renderer import DeterministicReactRenderer
from app.infrastructure.db import create_engine, create_session_factory
from app.infrastructure.storage import S3ObjectStorage
from app.vision.detector import get_region_detector
from app.vision.ocr import get_ocr_provider
from app.vision.pipeline import VisionPipeline
from app.worker.tasks import (
    dispatch_outbox_cron,
    ping,
    run_build_job,
    run_demo_job,
    run_generation_job,
    run_vision_analysis_job,
)

logger = logging.getLogger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    """Initialize worker logging, database session factory, and drain initial outbox."""
    settings = get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    ctx["db_engine"] = engine
    ctx["session_factory"] = session_factory
    ctx["storage"] = S3ObjectStorage(settings)
    ctx["vision_pipeline"] = VisionPipeline(
        ocr_provider=get_ocr_provider(settings),
        region_detector=get_region_detector(settings),
    )
    if settings.gemini_provider == "fake" or settings.gemini_api_key:
        ctx["design_spec_provider"] = get_design_spec_provider(settings)
    ctx["react_renderer"] = DeterministicReactRenderer(template_dir=settings.react_template_dir)

    redis_pool = ctx.get("redis")
    if redis_pool is not None:
        try:
            async with session_factory() as session:
                dispatched = await dispatch_pending_outbox_events(session, redis_pool)
                if dispatched:
                    logger.info("Dispatched %s pending outbox job(s) on startup", dispatched)
        except Exception as exc:
            logger.warning("Startup outbox sweep failed: %s", type(exc).__name__)

    logger.info("ARQ worker started in %s environment", settings.environment)


async def shutdown(ctx: dict[str, Any]) -> None:
    """Dispose database engine and log worker shutdown."""
    engine = ctx.get("db_engine")
    if engine is not None:
        await engine.dispose()
    logger.info("ARQ worker shutting down")


class WorkerSettings:
    """ARQ worker configuration."""

    functions = [ping, run_demo_job, run_vision_analysis_job, run_generation_job, run_build_job]
    cron_jobs = [
        cron(
            dispatch_outbox_cron,
            second=set(range(0, 60, max(1, get_settings().outbox_poll_interval_seconds))),
            run_at_startup=True,
            unique=True,
        )
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_tries = get_settings().job_max_retries + 1
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
