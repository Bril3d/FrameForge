import io
import uuid

from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.domain.analyses import VisionAnalysisBundle
from app.infrastructure.db import create_session_factory
from app.infrastructure.models import Analysis, AuditEvent, OutboxEvent
from app.vision.detector import HeuristicGeometryDetector
from app.vision.interfaces import RawOCRObservation
from app.vision.pipeline import VisionPipeline
from app.worker.settings import WorkerSettings
from app.worker.tasks import run_vision_analysis_job
from tests.fakes import FakeArqRedis, InMemoryObjectStorage


def _make_screenshot_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (640, 400), (247, 247, 245)).save(buf, format="PNG")
    return buf.getvalue()


class _FixedOCR:
    provider_name = "fake_ocr"
    model_version = "fake-1.0"

    def extract_text(self, image_path, *, width: int, height: int) -> list[RawOCRObservation]:
        _ = (image_path, width, height)
        return [
            RawOCRObservation(
                text="Dashboard",
                confidence=0.97,
                bbox=(0.05, 0.04, 0.15, 0.05),
                polygon_normalized=[[0.05, 0.04], [0.20, 0.04], [0.20, 0.09], [0.05, 0.09]],
                provenance={"source": "fake_ocr", "model_version": "fake-1.0"},
            )
        ]


async def _setup_project_and_ready_asset(
    client: AsyncClient,
    fake_storage: InMemoryObjectStorage,
) -> tuple[str, str]:
    proj = await client.post("/api/v1/projects", json={"name": "Vision Phase 5"})
    assert proj.status_code == 201
    project_id = str(proj.json()["id"])

    png_bytes = _make_screenshot_png()
    intent = await client.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "screen.png",
            "content_type": "image/png",
            "byte_size": len(png_bytes),
        },
    )
    assert intent.status_code == 201
    asset_id = str(intent.json()["asset_id"])
    fake_storage.put_raw(intent.json()["object_key"], png_bytes, content_type="image/png")

    complete = await client.post(f"/api/v1/assets/{asset_id}/complete")
    assert complete.status_code == 200
    return project_id, asset_id


async def test_analysis_enqueue_creates_atomic_analysis_job_outbox_and_enforces_ownership(
    client: AsyncClient,
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    db_session: AsyncSession,
) -> None:
    project_id, asset_id = await _setup_project_and_ready_asset(auth_client_a, fake_storage)

    # Unauthenticated request rejected
    unauth = await client.post(
        f"/api/v1/projects/{project_id}/analyses",
        json={"asset_id": asset_id},
    )
    assert unauth.status_code == 401

    # Enqueue analysis with Idempotency-Key
    headers = {"Idempotency-Key": "analyze-1"}
    resp_1 = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/analyses",
        json={"asset_id": asset_id},
        headers=headers,
    )
    assert resp_1.status_code == 202
    payload = resp_1.json()
    analysis_id = payload["analysis"]["id"]
    job_id = payload["job"]["id"]
    assert payload["analysis"]["status"] == "pending"
    assert payload["job"]["job_type"] == "vision_analysis"

    # Duplicate enqueue with same Idempotency-Key returns same records
    resp_2 = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/analyses",
        json={"asset_id": asset_id},
        headers=headers,
    )
    assert resp_2.status_code == 202
    assert resp_2.json()["analysis"]["id"] == analysis_id
    assert resp_2.json()["job"]["id"] == job_id

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Analysis)
            .where(Analysis.project_id == uuid.UUID(project_id))
        )
    ).scalar_one()
    assert count == 1

    outbox = (
        await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == uuid.UUID(job_id))
        )
    ).scalar_one()
    assert outbox.payload_json["task_name"] == "run_vision_analysis_job"

    # Cross-user access blocked with 404
    assert (
        await auth_client_b.post(
            f"/api/v1/projects/{project_id}/analyses",
            json={"asset_id": asset_id},
        )
    ).status_code == 404
    assert (await auth_client_b.get(f"/api/v1/analyses/{analysis_id}")).status_code == 404
    assert (await auth_client_b.get(f"/api/v1/projects/{project_id}/analyses")).status_code == 404


async def test_vision_worker_executes_pipeline_records_versions_and_is_idempotent(
    auth_client_a: AsyncClient,
    fake_storage: InMemoryObjectStorage,
    fake_redis: FakeArqRedis,
    db_engine: AsyncEngine,
    db_session: AsyncSession,
) -> None:
    _ = fake_redis
    project_id, asset_id = await _setup_project_and_ready_asset(auth_client_a, fake_storage)

    enqueue = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/analyses",
        json={"asset_id": asset_id},
    )
    assert enqueue.status_code == 202
    analysis_id = enqueue.json()["analysis"]["id"]
    job_id = enqueue.json()["job"]["id"]

    pipeline = VisionPipeline(
        ocr_provider=_FixedOCR(),
        region_detector=HeuristicGeometryDetector(),
    )
    session_factory = create_session_factory(db_engine)
    ctx = {
        "session_factory": session_factory,
        "storage": fake_storage,
        "vision_pipeline": pipeline,
        "job_try": 1,
    }

    res_1 = await run_vision_analysis_job(ctx, job_id)
    assert res_1["status"] == "completed"

    # Second delivery of the same job_id is an idempotent no-op
    res_2 = await run_vision_analysis_job(ctx, job_id)
    assert res_2["skipped"] is True

    # Poll job & fetch persisted analysis
    job_resp = await auth_client_a.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200
    assert job_resp.json()["status"] == "completed"
    assert job_resp.json()["progress"] == 100
    assert job_resp.json()["result_json"]["analysis_id"] == analysis_id

    analysis_resp = await auth_client_a.get(f"/api/v1/analyses/{analysis_id}")
    assert analysis_resp.status_code == 200
    analysis_data = analysis_resp.json()
    assert analysis_data["status"] == "completed"
    assert isinstance(analysis_data["duration_ms"], int)
    assert analysis_data["duration_ms"] >= 0
    assert analysis_data["runtime_versions"]["ocr_provider"] == "fake_ocr"

    # Output conforms strictly to Pydantic bundle contract
    VisionAnalysisBundle.model_validate(
        {
            "vision_model_version": analysis_data["vision_model_version"],
            "ocr_output": analysis_data["ocr_output"],
            "detected_regions": analysis_data["detected_regions"],
            "layout_observations": analysis_data["layout_observations"],
            "runtime_versions": analysis_data["runtime_versions"],
        }
    )

    events = (
        (
            await db_session.execute(
                select(AuditEvent).where(AuditEvent.resource_id == uuid.UUID(analysis_id))
            )
        )
        .scalars()
        .all()
    )
    assert {ev.action for ev in events} >= {"analysis.requested", "analysis.completed"}

    # Pending asset cannot start analysis
    pending_intent = await auth_client_a.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "not-completed.png",
            "content_type": "image/png",
            "byte_size": 512,
        },
    )
    assert pending_intent.status_code == 201
    pending_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/analyses",
        json={"asset_id": pending_intent.json()["asset_id"]},
    )
    assert pending_resp.status_code == 422
    assert pending_resp.json()["error"] == "asset_not_ready"


def test_worker_registers_vision_analysis_task() -> None:
    assert run_vision_analysis_job in WorkerSettings.functions
