import io
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.builds.docker_runner import BuildPolicy, LocalDevStubBuildRunner
from app.domain.assets import validate_object_key
from app.generation.gemini import FakeDesignSpecProvider
from app.generation.renderer import DeterministicReactRenderer
from app.infrastructure.db import create_session_factory
from app.infrastructure.models import AuditEvent
from app.vision.detector import HeuristicGeometryDetector
from app.vision.interfaces import RawOCRObservation
from app.vision.pipeline import VisionPipeline
from app.worker.tasks import (
    run_build_job,
    run_generation_job,
    run_vision_analysis_job,
)
from tests.fakes import InMemoryObjectStorage


class _EmptyOCRProvider:
    provider_name = "stub"
    model_version = "stub-v1"

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]:
        return []


def _png_bytes() -> bytes:
    img = Image.new("RGB", (320, 180), color=(20, 30, 50))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _setup_completed_generation(
    auth_client: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> tuple[str, str]:
    project_id = (await auth_client.post("/api/v1/projects", json={"name": "Build App"})).json()[
        "id"
    ]
    raw_png = _png_bytes()
    intent = (
        await auth_client.post(
            "/api/v1/assets/upload-intents",
            json={
                "project_id": project_id,
                "filename": "app.png",
                "content_type": "image/png",
                "byte_size": len(raw_png),
            },
        )
    ).json()
    fake_storage.objects[intent["object_key"]] = raw_png
    fake_storage.content_types[intent["object_key"]] = "image/png"
    assert (
        await auth_client.post(f"/api/v1/assets/{intent['asset_id']}/complete")
    ).status_code == 200

    analysis_resp = (
        await auth_client.post(
            f"/api/v1/projects/{project_id}/analyses",
            json={"asset_id": intent["asset_id"]},
        )
    ).json()
    session_factory = create_session_factory(db_session.bind)
    await run_vision_analysis_job(
        {
            "session_factory": session_factory,
            "storage": fake_storage,
            "vision_pipeline": VisionPipeline(
                ocr_provider=_EmptyOCRProvider(),
                region_detector=HeuristicGeometryDetector(),
            ),
            "job_try": 1,
        },
        analysis_resp["job"]["id"],
    )

    gen_resp = (
        await auth_client.post(
            f"/api/v1/projects/{project_id}/generations",
            json={"analysis_id": analysis_resp["analysis"]["id"]},
        )
    ).json()
    await run_generation_job(
        {
            "session_factory": session_factory,
            "storage": fake_storage,
            "design_spec_provider": FakeDesignSpecProvider(),
            "react_renderer": DeterministicReactRenderer(),
            "job_try": 1,
        },
        gen_resp["job"]["id"],
    )
    return project_id, gen_resp["generation"]["id"]


@pytest.mark.asyncio
async def test_build_preview_session_logs_and_safe_zip_export_lifecycle(
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, generation_id = await _setup_completed_generation(
        auth_client_a, db_session, fake_storage
    )

    # Enqueue build with Idempotency-Key
    build_create = await auth_client_a.post(
        f"/api/v1/generations/{generation_id}/builds",
        headers={"Idempotency-Key": "build-v1-key"},
    )
    assert build_create.status_code == 202
    build_data = build_create.json()
    build_id = build_data["build"]["id"]
    job_id = build_data["job"]["id"]
    assert build_data["build"]["status"] == "pending"

    retry_create = await auth_client_a.post(
        f"/api/v1/generations/{generation_id}/builds",
        headers={"Idempotency-Key": "build-v1-key"},
    )
    assert retry_create.status_code == 202
    assert retry_create.json()["build"]["id"] == build_id

    # Cross-user access blocked before and after build completes
    assert (await auth_client_b.get(f"/api/v1/builds/{build_id}")).status_code == 404
    assert (
        await auth_client_b.post(f"/api/v1/generations/{generation_id}/builds")
    ).status_code == 404
    assert (
        await auth_client_b.post(f"/api/v1/generations/{generation_id}/exports")
    ).status_code == 404

    # Run build worker job with explicit local dev stub (unisolated dev mode clearly recorded)
    session_factory = create_session_factory(db_session.bind)
    worker_res = await run_build_job(
        {
            "session_factory": session_factory,
            "storage": fake_storage,
            "build_runner": LocalDevStubBuildRunner(
                policy=BuildPolicy(image="local-dev-stub", timeout_seconds=30),
                skip_subprocess_in_tests=True,
            ),
            "job_try": 1,
        },
        job_id,
    )
    assert worker_res["status"] == "completed"

    build_detail = (await auth_client_a.get(f"/api/v1/builds/{build_id}")).json()
    assert build_detail["status"] == "completed"
    assert build_detail["sandbox_mode"] == "local_dev_stub"
    assert build_detail["isolation_verified"] is False
    validate_object_key(build_detail["artifact_prefix"], expected_prefix="artifacts")
    assert "index.html" in build_detail["artifact_manifest"]["files"]

    # Request isolated preview session URL
    preview_resp = await auth_client_a.get(f"/api/v1/builds/{build_id}/preview-session")
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["preview_url"].startswith("http://127.0.0.1:4100/p/")
    assert "allow-scripts" in preview["sandbox_attributes"]
    assert "allow-same-origin" not in preview["sandbox_attributes"]
    assert (
        await auth_client_b.get(f"/api/v1/builds/{build_id}/preview-session")
    ).status_code == 404

    # Fetch logs cleanly
    logs_resp = await auth_client_a.get(f"/api/v1/builds/{build_id}/logs")
    assert logs_resp.status_code == 200
    assert "local_dev_stub" in logs_resp.json()["log_text"]

    # Create Safe ZIP Export
    export_resp = await auth_client_a.post(f"/api/v1/generations/{generation_id}/exports")
    assert export_resp.status_code == 201
    export_data = export_resp.json()
    export_key = validate_object_key(export_data["object_key"], expected_prefix="exports")
    assert export_data["download_url"].startswith("http://minio.test/")
    zip_bytes = fake_storage.objects[export_key]
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert "src/App.tsx" in names
        assert "package.json" in names
        assert not any(".env" in n or "build.log" in n or "node_modules" in n for n in names)

    # Audit events emitted
    audits = (
        (
            await db_session.execute(
                select(AuditEvent).where(
                    AuditEvent.action.in_(["build.completed", "generation.exported"])
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(audits) >= 2


@pytest.mark.asyncio
async def test_unauthenticated_and_malformed_build_export_requests(
    client: AsyncClient,
    auth_client_a: AsyncClient,
) -> None:
    assert (await client.get(f"/api/v1/builds/{uuid4()}")).status_code == 401
    assert (await client.post(f"/api/v1/generations/{uuid4()}/exports")).status_code == 401
    assert (await auth_client_a.get("/api/v1/builds/not-a-uuid")).status_code == 422
