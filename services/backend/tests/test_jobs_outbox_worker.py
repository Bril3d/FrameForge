import io
import uuid

import pytest
from arq import Retry
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.application.outbox import dispatch_pending_outbox_events
from app.infrastructure.db import create_session_factory
from app.infrastructure.models import Job, OutboxEvent
from app.worker.settings import WorkerSettings
from app.worker.tasks import dispatch_outbox_cron, run_demo_job
from tests.fakes import FakeArqRedis, InMemoryObjectStorage


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (15, 82, 186)).save(buf, format="PNG")
    return buf.getvalue()


async def _create_ready_asset(
    client: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    project_id: str,
) -> str:
    payload = _png_bytes()
    intent = await client.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "demo.png",
            "content_type": "image/png",
            "byte_size": len(payload),
        },
    )
    assert intent.status_code == 201
    asset_id = intent.json()["asset_id"]
    fake_storage.put_raw(intent.json()["object_key"], payload, content_type="image/png")
    done = await client.post(f"/api/v1/assets/{asset_id}/complete")
    assert done.status_code == 200
    return str(asset_id)


async def test_demo_job_creates_atomic_outbox_and_supports_idempotency(
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    fake_redis: FakeArqRedis,
    db_session: AsyncSession,
) -> None:
    proj = await auth_client_a.post("/api/v1/projects", json={"name": "Job Queue Project"})
    assert proj.status_code == 201
    project_id = proj.json()["id"]
    asset_id = await _create_ready_asset(auth_client_a, fake_storage, project_id)

    # Simulate Redis down during HTTP request: PostgreSQL Job + OutboxEvent MUST still commit!
    fake_redis.fail_enqueue = True
    headers = {"Idempotency-Key": "demo-req-1"}
    first = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/jobs/demo",
        json={"asset_id": asset_id, "step_delay_ms": 0},
        headers=headers,
    )
    assert first.status_code == 202
    job_data = first.json()
    job_id = uuid.UUID(job_data["id"])
    assert job_data["status"] == "queued"

    # Verify Job and pending OutboxEvent exist in PostgreSQL
    db_job = await db_session.get(Job, job_id)
    assert db_job is not None
    outbox_row = (
        await db_session.execute(select(OutboxEvent).where(OutboxEvent.aggregate_id == job_id))
    ).scalar_one()
    assert outbox_row.status == "pending"

    # Duplicate request with same Idempotency-Key returns same Job and creates no extra rows
    second = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/jobs/demo",
        json={"asset_id": asset_id, "step_delay_ms": 0},
        headers=headers,
    )
    assert second.status_code == 202
    assert second.json()["id"] == str(job_id)

    total_jobs = (
        await db_session.execute(
            select(func.count()).select_from(Job).where(Job.project_id == uuid.UUID(project_id))
        )
    ).scalar_one()
    assert total_jobs == 1

    # Cross-user job polling and submission are blocked with 404
    assert (await auth_client_b.get(f"/api/v1/jobs/{job_id}")).status_code == 404
    assert (await auth_client_b.get(f"/api/v1/projects/{project_id}/jobs")).status_code == 404
    assert (
        await auth_client_b.post(
            f"/api/v1/projects/{project_id}/jobs/demo",
            json={"asset_id": asset_id, "step_delay_ms": 0},
        )
    ).status_code == 404


async def test_outbox_dispatcher_deduplicates_and_worker_is_idempotent(
    test_app,
    auth_client_a: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    fake_redis: FakeArqRedis,
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    proj = await auth_client_a.post("/api/v1/projects", json={"name": "Idempotent Worker"})
    assert proj.status_code == 201
    project_id = proj.json()["id"]
    asset_id = await _create_ready_asset(auth_client_a, fake_storage, project_id)

    # Keep Redis absent during POST so outbox stays pending for explicit dispatcher test
    test_app.state.redis_pool = None
    resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/jobs/demo",
        json={"asset_id": asset_id, "step_delay_ms": 0},
    )
    assert resp.status_code == 202
    job_id = resp.json()["id"]

    # Recover Redis and run outbox dispatcher twice
    test_app.state.redis_pool = fake_redis
    dispatched_1 = await dispatch_pending_outbox_events(db_session, fake_redis)
    dispatched_2 = await dispatch_pending_outbox_events(db_session, fake_redis)
    assert dispatched_1 == 1
    assert dispatched_2 == 0
    assert len(fake_redis.enqueued) == 1

    # Even if an outbox row were replayed manually, Redis `_job_id` blocks duplicate enqueue
    dup_enqueue = await fake_redis.enqueue_job(
        "run_demo_job",
        job_id,
        _job_id=f"job:{job_id}",
    )
    assert dup_enqueue is None

    # Execute worker task
    session_factory = create_session_factory(db_engine)
    ctx = {"session_factory": session_factory, "job_try": 1}
    first_run = await run_demo_job(ctx, job_id)
    assert first_run["status"] == "completed"

    poll_resp = await auth_client_a.get(f"/api/v1/jobs/{job_id}")
    assert poll_resp.status_code == 200
    completed_at = poll_resp.json()["completed_at"]
    assert poll_resp.json()["progress"] == 100

    # Duplicate worker delivery after completion must be a strict no-op
    second_run = await run_demo_job({"session_factory": session_factory, "job_try": 2}, job_id)
    assert second_run["skipped"] is True

    poll_again = await auth_client_a.get(f"/api/v1/jobs/{job_id}")
    assert poll_again.json()["completed_at"] == completed_at


async def test_worker_bounded_retries_and_permanent_failure(
    auth_client_a: AsyncClient,
    fake_redis: FakeArqRedis,
    db_engine: AsyncEngine,
) -> None:
    proj = await auth_client_a.post("/api/v1/projects", json={"name": "Retry Test"})
    assert proj.status_code == 201
    project_id = proj.json()["id"]

    # Case 1: Transient failure (simulate_failures=1) retries once and then completes
    transient_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/jobs/demo",
        json={"simulate_failures": 1, "step_delay_ms": 0},
    )
    assert transient_resp.status_code == 202
    transient_job_id = transient_resp.json()["id"]

    session_factory = create_session_factory(db_engine)
    with pytest.raises(Retry):
        await run_demo_job({"session_factory": session_factory, "job_try": 1}, transient_job_id)

    mid = await auth_client_a.get(f"/api/v1/jobs/{transient_job_id}")
    assert mid.json()["status"] == "retrying"
    assert mid.json()["retries"] == 1
    assert mid.json()["error_code"] == "DEMO_TRANSIENT_FAILURE"

    res = await run_demo_job({"session_factory": session_factory, "job_try": 2}, transient_job_id)
    assert res["status"] == "completed"

    done = await auth_client_a.get(f"/api/v1/jobs/{transient_job_id}")
    assert done.json()["status"] == "completed"
    assert done.json()["retries"] == 1
    assert done.json()["error_code"] is None

    # Case 2: Exhausting bounded retries (> max_retries=2) marks permanent failure
    perm_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/jobs/demo",
        json={"simulate_failures": 5, "step_delay_ms": 0},
    )
    assert perm_resp.status_code == 202
    perm_job_id = perm_resp.json()["id"]

    with pytest.raises(Retry):
        await run_demo_job({"session_factory": session_factory, "job_try": 1}, perm_job_id)
    with pytest.raises(Retry):
        await run_demo_job({"session_factory": session_factory, "job_try": 2}, perm_job_id)

    final_run = await run_demo_job({"session_factory": session_factory, "job_try": 3}, perm_job_id)
    assert final_run["status"] == "failed"

    failed_poll = await auth_client_a.get(f"/api/v1/jobs/{perm_job_id}")
    assert failed_poll.json()["status"] == "failed"
    assert failed_poll.json()["error_code"] == "DEMO_MAX_RETRIES_EXCEEDED"
    assert failed_poll.json()["completed_at"] is not None


def test_worker_settings_registers_phase4_tasks_and_outbox_cron() -> None:
    assert run_demo_job in WorkerSettings.functions
    cron_coroutines = [job.coroutine for job in WorkerSettings.cron_jobs]
    assert dispatch_outbox_cron in cron_coroutines
