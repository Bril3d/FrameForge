import logging
from typing import Any

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.worker.tasks import ping

logger = logging.getLogger(__name__)


async def startup(_ctx: dict[str, Any]) -> None:
    """Configure worker logging on startup."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("ARQ worker started in %s environment", settings.environment)


async def shutdown(_ctx: dict[str, Any]) -> None:
    """Log worker shutdown."""
    logger.info("ARQ worker shutting down")


class WorkerSettings:
    """ARQ worker configuration."""

    functions = [ping]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
