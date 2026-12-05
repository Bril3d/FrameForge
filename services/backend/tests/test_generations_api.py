import io
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.assets import AssetResponse
from app.generation.gemini import FakeDesignSpecProvider
from app.generation.renderer import DeterministicReactRenderer
from app.infrastructure.db import create_session_factory
from app.infrastructure.models import AuditEvent
from app.vision.detector import HeuristicGeometryDetector
from app.vision.interfaces import RawOCRObservation
from app.vision.pipeline import VisionPipeline
from app.worker.tasks import run_generation_job, run_vision_analysis_job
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


def _png_bytes(width: int = 320, height: int = 180) -> bytes:
    img = Image.new("RGB", (width, height), color=(24, 34, 56))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _setup_analyzed_project(
    auth_client: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> tuple[str, str, str]:
    project_resp = await auth_client.post(
        "/api/v1/projects",
        json={"name": "Landing Rebuild"},
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["id"]

    raw_png = _png_bytes()
    intent_resp = await auth_client.post(
        "/api/v1/assets/upload-intents",
        json={
            "project_id": project_id,
            "filename": "landing.png",
            "content_type": "image/png",
            "byte_size": len(raw_png),
        },
    )
    assert intent_resp.status_code == 201
    asset_id = intent_resp.json()["asset_id"]
    raw_key = intent_resp.json()["object_key"]

    fake_storage.objects[raw_key] = raw_png
    fake_storage.content_types[raw_key] = "image/png"
    complete_resp = await auth_client.post(f"/api/v1/assets/{asset_id}/complete")
    assert complete_resp.status_code == 200
    AssetResponse.model_validate(complete_resp.json())

    analysis_resp = await auth_client.post(
        f"/api/v1/projects/{project_id}/analyses",
        json={"asset_id": asset_id},
    )
    assert analysis_resp.status_code == 202
    analysis_data = analysis_resp.json()
    analysis_id = analysis_data["analysis"]["id"]
    analysis_job_id = analysis_data["job"]["id"]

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
        analysis_job_id,
    )
    return project_id, asset_id, analysis_id


@pytest.mark.asyncio
async def test_generation_lifecycle_immutable_versions_and_refinement(
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, _asset_id, analysis_id = await _setup_analyzed_project(
        auth_client_a, db_session, fake_storage
    )

    # Create Generation v1
    create_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/generations",
        json={"analysis_id": analysis_id},
        headers={"Idempotency-Key": "gen-v1-key"},
    )
    assert create_resp.status_code == 202
    body_v1 = create_resp.json()
    gen_v1_id = body_v1["generation"]["id"]
    job_v1_id = body_v1["job"]["id"]
    assert body_v1["generation"]["version"] == 1
    assert body_v1["generation"]["status"] == "pending"

    # Idempotent retry returns same generation & job
    retry_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/generations",
        json={"analysis_id": analysis_id},
        headers={"Idempotency-Key": "gen-v1-key"},
    )
    assert retry_resp.status_code == 202
    assert retry_resp.json()["generation"]["id"] == gen_v1_id
    assert retry_resp.json()["job"]["id"] == job_v1_id

    # Cross-user access denied (404)
    cross_get = await auth_client_b.get(f"/api/v1/generations/{gen_v1_id}")
    assert cross_get.status_code == 404

    # Execute worker task for v1 using fake DesignSpec provider
    session_factory = create_session_factory(db_session.bind)
    worker_ctx = {
        "session_factory": session_factory,
        "storage": fake_storage,
        "design_spec_provider": FakeDesignSpecProvider(),
        "react_renderer": DeterministicReactRenderer(),
        "job_try": 1,
    }
    worker_res = await run_generation_job(worker_ctx, job_v1_id)
    assert worker_res["status"] == "completed"

    # Fetch completed Generation v1
    detail_v1 = await auth_client_a.get(f"/api/v1/generations/{gen_v1_id}")
    assert detail_v1.status_code == 200
    v1 = detail_v1.json()
    assert v1["status"] == "completed"
    assert v1["version"] == 1
    assert v1["provider_name"] == "fake"
    assert v1["spec_schema_version"] == "1.0"
    assert v1["design_spec"]["root"]["type"] == "Page"
    assert "src/App.tsx" in v1["rendered_manifest"]["files"]
    assert "generated/" in v1["rendered_prefix"]

    # Fetch rendered source files securely
    src_resp = await auth_client_a.get(f"/api/v1/generations/{gen_v1_id}/source")
    assert src_resp.status_code == 200
    assert "from './components/registry'" in src_resp.json()["app_tsx"]

    # Create immutable Refinement v2 referencing parent v1
    refine_resp = await auth_client_a.post(
        f"/api/v1/generations/{gen_v1_id}/refinements",
        json={"instruction": "Make the hero heading emphasize team security and dark tone."},
    )
    assert refine_resp.status_code == 202
    v2_create = refine_resp.json()
    gen_v2_id = v2_create["generation"]["id"]
    job_v2_id = v2_create["job"]["id"]
    assert gen_v2_id != gen_v1_id
    assert v2_create["generation"]["version"] == 2
    assert v2_create["generation"]["parent_generation_id"] == gen_v1_id

    await run_generation_job(worker_ctx, job_v2_id)

    # v1 remains completely unchanged; v2 is immutable version 2
    v1_after = (await auth_client_a.get(f"/api/v1/generations/{gen_v1_id}")).json()
    v2_after = (await auth_client_a.get(f"/api/v1/generations/{gen_v2_id}")).json()
    assert v1_after["design_spec"] == v1["design_spec"]
    assert v2_after["version"] == 2
    assert v2_after["parent_generation_id"] == gen_v1_id
    assert v2_after["design_spec"]["page"]["theme_mode"] == "dark"
    assert "team security" in str(v2_after["refinement_notes"]).lower()

    list_resp = await auth_client_a.get(f"/api/v1/projects/{project_id}/generations")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 2
    assert [item["version"] for item in list_resp.json()["items"]] == [2, 1]

    audits = (
        (await db_session.execute(select(AuditEvent).where(AuditEvent.action.like("generation.%"))))
        .scalars()
        .all()
    )
    assert len(audits) >= 2


@pytest.mark.asyncio
async def test_generation_rejects_unauthorized_asset_ref_in_spec(
    auth_client_a: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    from app.domain.design_spec import DesignSpec
    from app.generation.interfaces import GenerationContext, GenerationProviderResult
    from tests.test_design_spec import make_valid_spec_dict

    project_id, _asset_id, analysis_id = await _setup_analyzed_project(
        auth_client_a, db_session, fake_storage
    )

    class _CrossAssetProvider:
        async def generate_design_spec(
            self, _context: GenerationContext
        ) -> GenerationProviderResult:
            bad = make_valid_spec_dict()
            bad["root"]["children"][1]["children"][0]["children"][0]["image_asset_ref"] = (
                f"asset:{uuid4()}"
            )
            return GenerationProviderResult(
                spec=DesignSpec.model_validate(bad),
                provider_name="fake",
                model_version="fake-designspec-v1",
                prompt_version="phase6-v1",
                repair_iterations=0,
            )

    create_resp = await auth_client_a.post(
        f"/api/v1/projects/{project_id}/generations",
        json={"analysis_id": analysis_id},
    )
    assert create_resp.status_code == 202
    gen_id = create_resp.json()["generation"]["id"]
    job_id = create_resp.json()["job"]["id"]

    session_factory = create_session_factory(db_session.bind)
    res = await run_generation_job(
        {
            "session_factory": session_factory,
            "storage": fake_storage,
            "design_spec_provider": _CrossAssetProvider(),
            "react_renderer": DeterministicReactRenderer(),
            "job_try": 1,
        },
        job_id,
    )
    assert res["status"] == "failed"

    detail = (await auth_client_a.get(f"/api/v1/generations/{gen_id}")).json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "RENDER_SECURITY_VIOLATION"


@pytest.mark.asyncio
async def test_generation_rejects_unowned_analysis_or_malformed_id(
    client: AsyncClient,
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, _asset_id, analysis_id = await _setup_analyzed_project(
        auth_client_a, db_session, fake_storage
    )
    project_b_id = (await auth_client_b.post("/api/v1/projects", json={"name": "Other"})).json()[
        "id"
    ]
    cross_analysis_resp = await auth_client_b.post(
        f"/api/v1/projects/{project_b_id}/generations",
        json={"analysis_id": analysis_id},
    )
    assert cross_analysis_resp.status_code == 404

    cross_proj_resp = await auth_client_b.post(
        f"/api/v1/projects/{project_id}/generations",
        json={"analysis_id": analysis_id},
    )
    assert cross_proj_resp.status_code == 404

    bad_uuid_resp = await auth_client_a.get("/api/v1/generations/not-a-uuid")
    assert bad_uuid_resp.status_code == 422

    unauth_resp = await client.get(f"/api/v1/generations/{uuid4()}")
    assert unauth_resp.status_code == 401
