import logging
from datetime import timedelta
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models import OutboxEvent, utc_now

logger = logging.getLogger(__name__)

_MAX_OUTBOX_ATTEMPTS = 10


class EnqueuePoolPort(Protocol):
    """Minimal ARQ Redis enqueue interface for outbox dispatch."""

    async def enqueue_job(
        self,
        function: str,
        *args: Any,
        _job_id: str | None = None,
        **kwargs: Any,
    ) -> Any: ...


async def dispatch_pending_outbox_events(
    session: AsyncSession,
    redis_pool: EnqueuePoolPort | None,
    *,
    limit: int = 50,
) -> int:
    """Claim pending outbox events via SKIP LOCKED and enqueue unique ARQ jobs."""
    if redis_pool is None:
        return 0

    now = utc_now()
    stmt = (
        select(OutboxEvent)
        .where(OutboxEvent.status == "pending", OutboxEvent.available_at <= now)
        .order_by(OutboxEvent.created_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    events = list((await session.execute(stmt)).scalars().all())
    if not events:
        return 0

    dispatched_count = 0
    for event in events:
        event.attempts += 1
        task_name = str(event.payload_json.get("task_name", ""))
        job_id = str(event.payload_json.get("job_id", event.aggregate_id))
        if not task_name:
            event.status = "failed"
            event.last_error = "missing_task_name"
            continue

        try:
            await redis_pool.enqueue_job(
                task_name,
                job_id,
                _job_id=f"job:{job_id}",
            )
        except Exception as exc:
            event.last_error = type(exc).__name__
            if event.attempts >= _MAX_OUTBOX_ATTEMPTS:
                event.status = "failed"
            else:
                backoff_seconds = min(60, 2 ** min(event.attempts, 5))
                event.available_at = now + timedelta(seconds=backoff_seconds)
            logger.warning(
                "Outbox dispatch attempt %s failed for aggregate %s: %s",
                event.attempts,
                job_id,
                type(exc).__name__,
            )
            continue

        event.status = "dispatched"
        event.dispatched_at = utc_now()
        event.last_error = None
        dispatched_count += 1

    await session.commit()
    return dispatched_count
