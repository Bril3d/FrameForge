import io
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.builds.docker_runner import BuildPolicy, LocalDevStubBuildRunner
from app.generation.gemini import FakeDesignSpecProvider
from app.generation.renderer import DeterministicReactRenderer
from app.infrastructure.db import create_session_factory
from app.infrastructure.models import EvaluationRun, WorkflowRun
from app.vision.detector import HeuristicGeometryDetector
from app.vision.interfaces import RawOCRObservation
from app.vision.pipeline import VisionPipeline
from app.workflows.checkpointer import PostgresWorkflowCheckpointSaver
from app.workflows.graph import (
    WORKFLOW_STAGE_ORDER,
    WorkflowDependencies,
    WorkflowService,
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
    img = Image.new("RGB", (320, 180), color=(25, 45, 70))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _create_ready_asset(
    auth_client: AsyncClient,
    fake_storage: InMemoryObjectStorage,
) -> tuple[str, str]:
    project_id = (await auth_client.post("/api/v1/projects", json={"name": "WF Project"})).json()[
        "id"
    ]
    raw = _png_bytes()
    intent = (
        await auth_client.post(
            "/api/v1/assets/upload-intents",
            json={
                "project_id": project_id,
                "filename": "wf.png",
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
    return project_id, intent["asset_id"]


def _make_deps(
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
    *,
    design_spec_provider: object | None = None,
    preview_evaluator: object | None = None,
) -> WorkflowDependencies:
    session_factory = create_session_factory(db_session.bind)
    return WorkflowDependencies(
        session_factory=session_factory,
        storage=fake_storage,
        vision_pipeline=VisionPipeline(
            ocr_provider=_EmptyOCRProvider(),
            region_detector=HeuristicGeometryDetector(),
        ),
        design_spec_provider=design_spec_provider or FakeDesignSpecProvider(),
        react_renderer=DeterministicReactRenderer(),
        build_runner=LocalDevStubBuildRunner(
            policy=BuildPolicy(image="local-dev-stub", timeout_seconds=30),
            skip_subprocess_in_tests=True,
        ),
        preview_evaluator=preview_evaluator,
    )


@pytest.mark.asyncio
async def test_workflow_explicit_stages_approval_interrupt_and_checkpoint_recovery(
    auth_client_a: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, asset_id = await _create_ready_asset(auth_client_a, fake_storage)
    deps = _make_deps(db_session, fake_storage)
    service = WorkflowService(deps=deps)

    # Start workflow: should run stages cleanly through render_project and pause at request_build
    started = await service.start_workflow(
        owner_external_subject="better-auth-user-a",
        project_id=project_id,
        asset_id=asset_id,
        require_approval=True,
    )
    assert started.status == "awaiting_approval"
    assert started.current_stage == "request_build"
    assert started.approval_status == "pending"
    assert started.analysis_id is not None
    assert started.generation_id is not None

    # Simulate process restart: construct a brand-new WorkflowService & Postgres checkpointer
    restarted_service = WorkflowService(
        deps=deps,
        checkpointer=PostgresWorkflowCheckpointSaver(deps.session_factory),
    )
    recovered_state = await restarted_service.get_graph_state(started.id)
    assert "request_build" in recovered_state["next"]
    assert recovered_state["interrupt_count"] == 1
    assert recovered_state["current_stage"] == "render_project"
    for stage_name in WORKFLOW_STAGE_ORDER[:6]:
        assert stage_name in recovered_state["completed_stages"]

    # Approve and resume from Postgres checkpoint
    resumed = await restarted_service.approve_workflow(
        owner_external_subject="better-auth-user-a",
        workflow_id=started.id,
        approved=True,
        reason="Approved for isolated build and preview verification.",
    )
    assert resumed.status == "completed"
    assert resumed.approval_status == "approved"
    assert resumed.current_stage == "bounded_repair_or_publish"
    assert resumed.progress == 100
    assert resumed.build_id is not None

    eval_rows = (
        (
            await db_session.execute(
                select(EvaluationRun).where(EvaluationRun.build_id == resumed.build_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(eval_rows) == 1
    assert eval_rows[0].metrics["passed"] is True


@pytest.mark.asyncio
async def test_workflow_bounded_repair_caps_at_two_attempts(
    auth_client_a: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, asset_id = await _create_ready_asset(auth_client_a, fake_storage)
    eval_calls = 0

    async def always_fail_eval(_context: dict[str, object]) -> dict[str, object]:
        nonlocal eval_calls
        eval_calls += 1
        return {
            "passed": False,
            "needs_repair": True,
            "reason": "Low contrast heading detected in simulated eval.",
            "score": 0.42,
        }

    deps = _make_deps(db_session, fake_storage, preview_evaluator=always_fail_eval)
    service = WorkflowService(deps=deps)

    run = await service.start_workflow(
        owner_external_subject="better-auth-user-a",
        project_id=project_id,
        asset_id=asset_id,
        require_approval=False,
        max_repairs=5,  # MVP cap enforces <= 2 even if caller passes higher
    )
    assert run.max_repairs == 2
    assert run.repair_attempt == 2
    assert eval_calls == 3  # 1 initial + max 2 repair attempts
    assert run.status == "completed"


@pytest.mark.asyncio
async def test_workflow_bounded_retries_recover_and_exhaust_cleanly(
    auth_client_a: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, asset_id = await _create_ready_asset(auth_client_a, fake_storage)
    delegate = FakeDesignSpecProvider()
    attempts = 0

    class _FlakyProvider:
        async def generate_design_spec(self, ctx: object) -> object:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("transient_upstream_timeout")
            return await delegate.generate_design_spec(ctx)  # type: ignore[arg-type]

    deps = _make_deps(db_session, fake_storage, design_spec_provider=_FlakyProvider())
    service = WorkflowService(deps=deps)
    recovered = await service.start_workflow(
        owner_external_subject="better-auth-user-a",
        project_id=project_id,
        asset_id=asset_id,
        require_approval=False,
    )
    assert recovered.status == "completed"
    assert recovered.retry_count >= 1
    assert attempts == 2

    class _AlwaysBrokenProvider:
        async def generate_design_spec(self, _ctx: object) -> object:
            raise RuntimeError("persistent_upstream_failure")

    deps_broken = _make_deps(db_session, fake_storage, design_spec_provider=_AlwaysBrokenProvider())
    failed = await WorkflowService(deps=deps_broken).start_workflow(
        owner_external_subject="better-auth-user-a",
        project_id=project_id,
        asset_id=asset_id,
        require_approval=False,
    )
    assert failed.status == "failed"
    assert failed.error_code == "WORKFLOW_STAGE_RETRIES_EXHAUSTED"


@pytest.mark.asyncio
async def test_workflow_rejection_and_cancellation(
    auth_client_a: AsyncClient,
    db_session: AsyncSession,
    fake_storage: InMemoryObjectStorage,
) -> None:
    project_id, asset_id = await _create_ready_asset(auth_client_a, fake_storage)
    service = WorkflowService(deps=_make_deps(db_session, fake_storage))

    # Reject at approval gate
    paused = await service.start_workflow(
        owner_external_subject="better-auth-user-a",
        project_id=project_id,
        asset_id=asset_id,
        require_approval=True,
    )
    rejected = await service.approve_workflow(
        owner_external_subject="better-auth-user-a",
        workflow_id=paused.id,
        approved=False,
        reason="User declined consequential build.",
    )
    assert rejected.status == "cancelled"
    assert rejected.approval_status == "rejected"
    assert rejected.build_id is None

    # Explicit cancellation before resume
    paused2 = await service.start_workflow(
        owner_external_subject="better-auth-user-a",
        project_id=project_id,
        asset_id=asset_id,
        require_approval=True,
    )
    cancelled = await service.cancel_workflow(
        owner_external_subject="better-auth-user-a",
        workflow_id=paused2.id,
    )
    assert cancelled.status == "cancelled"
    assert cancelled.cancelled is True

    db_row = await db_session.get(WorkflowRun, uuid4() if not cancelled.id else cancelled.id)
    assert db_row is not None and db_row.cancelled is True
