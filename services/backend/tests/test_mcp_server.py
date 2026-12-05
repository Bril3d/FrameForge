import io
import json
from typing import Any

import pytest
from httpx import AsyncClient
from mcp import Client
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import JWKSVerifier
from app.generation.gemini import FakeDesignSpecProvider
from app.generation.renderer import DeterministicReactRenderer
from app.infrastructure.db import create_session_factory
from app.infrastructure.models import AuditEvent
from app.mcp.server import EXPECTED_TOOL_NAMES, create_frameforge_mcp_server
from app.vision.detector import HeuristicGeometryDetector
from app.vision.interfaces import RawOCRObservation
from app.vision.pipeline import VisionPipeline
from app.worker.tasks import run_generation_job, run_vision_analysis_job
from tests.conftest import _sign_token
from tests.fakes import FakeArqRedis, InMemoryObjectStorage


class _EmptyOCR:
    provider_name = "stub"
    model_version = "stub-v1"

    def extract_text(self, image_path: Any, *, width: int, height: int) -> list[RawOCRObservation]:
        return []


def _png_bytes() -> bytes:
    img = Image.new("RGB", (320, 180), color=(30, 50, 80))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _seed_user_project_with_generation(
    auth_client: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> tuple[str, str, str, str]:
    project_id = (await auth_client.post("/api/v1/projects", json={"name": "MCP Project"})).json()[
        "id"
    ]
    raw = _png_bytes()
    intent = (
        await auth_client.post(
            "/api/v1/assets/upload-intents",
            json={
                "project_id": project_id,
                "filename": "mcp.png",
                "content_type": "image/png",
                "byte_size": len(raw),
            },
        )
    ).json()
    fake_storage.objects[intent["object_key"]] = raw
    fake_storage.content_types[intent["object_key"]] = "image/png"
    assert (
        await auth_client.post(f"/api/v1/assets/{intent['asset_id']}/complete")
    ).status_code == 200

    session_factory = create_session_factory(db_session.bind)
    analysis_resp = (
        await auth_client.post(
            f"/api/v1/projects/{project_id}/analyses",
            json={"asset_id": intent["asset_id"]},
        )
    ).json()
    await run_vision_analysis_job(
        {
            "session_factory": session_factory,
            "storage": fake_storage,
            "vision_pipeline": VisionPipeline(
                ocr_provider=_EmptyOCR(),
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
    return (
        project_id,
        intent["asset_id"],
        analysis_resp["analysis"]["id"],
        gen_resp["generation"]["id"],
    )


@pytest.mark.asyncio
async def test_mcp_exposes_only_allowlisted_tools_with_annotations(
    test_settings: Settings,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
    fake_redis: FakeArqRedis,
    jwks_keypair: tuple[Any, dict[str, Any]],
) -> None:
    _, jwk = jwks_keypair
    verifier = JWKSVerifier(test_settings, jwks_fetcher=lambda: _async_jwks(jwk))
    server = create_frameforge_mcp_server(
        settings=test_settings,
        session_factory=create_session_factory(db_session.bind),
        storage=fake_storage,
        redis_pool=fake_redis,
        jwks_verifier=verifier,
    )

    async with Client(server) as client:
        listed = await client.list_tools()
        names = {t.name for t in listed.tools}
        assert names == set(EXPECTED_TOOL_NAMES)

        # Ensure dangerous generic tools are never registered
        for forbidden in ("run_shell", "exec", "read_file", "sql_query", "fetch_url", "docker_run"):
            assert forbidden not in names

        by_name = {t.name: t for t in listed.tools}
        for ro_tool in (
            "frameforge.get_project_context",
            "frameforge.get_analysis",
            "frameforge.validate_design_spec",
            "frameforge.get_job_status",
            "frameforge.get_evaluation",
        ):
            assert by_name[ro_tool].annotations is not None
            assert by_name[ro_tool].annotations.read_only_hint is True
            assert by_name[ro_tool].annotations.open_world_hint is False

        for consequential_tool in ("frameforge.request_build", "frameforge.export_project"):
            assert by_name[consequential_tool].annotations is not None
            assert by_name[consequential_tool].annotations.read_only_hint is False
            assert by_name[consequential_tool].annotations.destructive_hint is True


async def _async_jwks(jwk: dict[str, Any]) -> dict[str, Any]:
    return {"keys": [jwk]}


@pytest.mark.asyncio
async def test_mcp_auth_cross_tenant_permissions_approval_and_audit(
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    test_settings: Settings,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
    fake_redis: FakeArqRedis,
    jwks_keypair: tuple[Any, dict[str, Any]],
) -> None:
    private_key, jwk = jwks_keypair
    project_id, asset_id, analysis_id, generation_id = await _seed_user_project_with_generation(
        auth_client_a, db_session, fake_storage
    )
    # Trigger user B provisioning too
    await auth_client_b.get("/api/v1/projects")

    token_a_write = _sign_token(
        private_key,
        kid="test-key-1",
        sub="better-auth-user-a",
        extra_claims={"email": "usera@example.com", "scope": "projects:read projects:write"},
    )
    token_a_readonly = _sign_token(
        private_key,
        kid="test-key-1",
        sub="better-auth-user-a",
        extra_claims={"email": "usera@example.com", "scope": "projects:read"},
    )
    token_b_write = _sign_token(
        private_key,
        kid="test-key-1",
        sub="better-auth-user-b",
        extra_claims={"email": "userb@example.com", "scope": "projects:read projects:write"},
    )

    verifier = JWKSVerifier(test_settings, jwks_fetcher=lambda: _async_jwks(jwk))
    server = create_frameforge_mcp_server(
        settings=test_settings,
        session_factory=create_session_factory(db_session.bind),
        storage=fake_storage,
        redis_pool=fake_redis,
        jwks_verifier=verifier,
    )

    async with Client(server) as client:
        # 1. Invalid token denied
        bad_auth = await client.call_tool(
            "frameforge.get_project_context",
            {"params": {"auth_token": "not-a-valid-jwt", "project_id": project_id}},
        )
        assert bad_auth.is_error is True

        # 2. Cross-tenant access denied (User B reading User A project)
        cross_read = await client.call_tool(
            "frameforge.get_project_context",
            {"params": {"auth_token": token_b_write, "project_id": project_id}},
        )
        assert cross_read.is_error is True

        # 3. Permission denied when read-only token invokes write/mutating tool
        perm_denied = await client.call_tool(
            "frameforge.analyze_asset",
            {
                "params": {
                    "auth_token": token_a_readonly,
                    "project_id": project_id,
                    "asset_id": asset_id,
                }
            },
        )
        assert perm_denied.is_error is True

        # 4. Schema validation blocks malformed UUID / unknown field
        bad_schema = await client.call_tool(
            "frameforge.get_analysis",
            {
                "params": {
                    "auth_token": token_a_write,
                    "analysis_id": "not-a-uuid",
                    "extra_field": "nope",
                }
            },
        )
        assert bad_schema.is_error is True

        # 5. Valid owner retrieval works cleanly
        ctx_ok = await client.call_tool(
            "frameforge.get_project_context",
            {"params": {"auth_token": token_a_write, "project_id": project_id}},
        )
        assert ctx_ok.is_error is False
        ctx_payload = json.loads(ctx_ok.content[0].text)
        assert ctx_payload["project"]["id"] == project_id

        # 6. Consequential build/export MUST reject approved=False
        unapproved_build = await client.call_tool(
            "frameforge.request_build",
            {
                "params": {
                    "auth_token": token_a_write,
                    "generation_id": generation_id,
                    "approved": False,
                }
            },
        )
        assert unapproved_build.is_error is True

        unapproved_export = await client.call_tool(
            "frameforge.export_project",
            {
                "params": {
                    "auth_token": token_a_write,
                    "generation_id": generation_id,
                    "approved": False,
                }
            },
        )
        assert unapproved_export.is_error is True

        # 7. Approved consequential build + export succeed cleanly and audit actions
        approved_build = await client.call_tool(
            "frameforge.request_build",
            {
                "params": {
                    "auth_token": token_a_write,
                    "generation_id": generation_id,
                    "approved": True,
                }
            },
        )
        assert approved_build.is_error is False
        build_payload = json.loads(approved_build.content[0].text)
        assert build_payload["build"]["generation_id"] == generation_id

        approved_export = await client.call_tool(
            "frameforge.export_project",
            {
                "params": {
                    "auth_token": token_a_write,
                    "generation_id": generation_id,
                    "approved": True,
                }
            },
        )
        assert approved_export.is_error is False
        exp_payload = json.loads(approved_export.content[0].text)
        assert exp_payload["object_key"].startswith("exports/")

        # 8. validate_design_spec checks strict schema & safe links
        valid_spec = await client.call_tool(
            "frameforge.validate_design_spec",
            {
                "params": {
                    "auth_token": token_a_write,
                    "project_id": project_id,
                    "design_spec": {
                        "schema_version": "1.0",
                        "page": {"title": "Valid MCP Spec"},
                        "root": {
                            "type": "Page",
                            "children": [
                                {"type": "Text", "content": "Hello"},
                            ],
                        },
                    },
                }
            },
        )
        assert valid_spec.is_error is False
        assert json.loads(valid_spec.content[0].text)["valid"] is True

        # Audit trail includes both denied and executed MCP actions
        audits = (
            (await db_session.execute(select(AuditEvent).where(AuditEvent.action.like("mcp.%"))))
            .scalars()
            .all()
        )
        actions = {a.action for a in audits}
        assert "mcp.tool_denied" in actions
        assert "mcp.tool_executed" in actions
        assert "mcp.approval_required" in actions
