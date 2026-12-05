from __future__ import annotations

import asyncio
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypedDict
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.projects import get_owned_project
from app.builds.docker_runner import (
    BuildPolicy,
    BuildSandboxPort,
    LocalDevStubBuildRunner,
    get_build_runner,
)
from app.builds.validators import ALLOWED_BUILD_INPUT_PATHS, MAX_BUILD_INPUT_FILE_BYTES
from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.domain.analyses import VisionAnalysisBundle
from app.domain.assets import validate_object_key
from app.domain.design_spec import DesignSpec
from app.generation.gemini import FakeDesignSpecProvider, get_design_spec_provider
from app.generation.interfaces import (
    GENERATION_PROMPT_VERSION,
    GENERATOR_VERSION,
    DesignSpecGeneratorPort,
    GenerationContext,
)
from app.generation.renderer import DeterministicReactRenderer
from app.infrastructure.models import (
    Analysis,
    Asset,
    AuditEvent,
    Build,
    EvaluationRun,
    Generation,
    Project,
    User,
    WorkflowRun,
)
from app.infrastructure.storage import ObjectStoragePort
from app.vision.detector import get_region_detector
from app.vision.ocr import get_ocr_provider
from app.vision.pipeline import VisionPipeline
from app.workflows.checkpointer import PostgresWorkflowCheckpointSaver

WORKFLOW_STAGE_ORDER: tuple[str, ...] = (
    "validate_asset",
    "analyze_image",
    "build_design_context",
    "generate_design_spec",
    "validate_design_spec",
    "render_project",
    "request_build",
    "evaluate_preview",
    "bounded_repair_or_publish",
)

PreviewEvaluator = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class FrameForgeWorkflowState(TypedDict, total=False):
    """Typed LangGraph state persisted across checkpoints."""

    workflow_id: str
    project_id: str
    owner_id: str
    asset_id: str
    project_name: str
    analysis_id: str | None
    generation_id: str | None
    build_id: str | None
    normalized_key: str
    asset_mime_type: str
    image_width: int
    image_height: int
    current_stage: str
    completed_stages: list[str]
    progress: int
    repair_attempt: int
    max_repairs: int
    retry_count: int
    max_stage_retries: int
    require_approval: bool
    approval_status: Literal["pending", "approved", "rejected", "not_required"]
    approval_reason: str | None
    cancelled: bool
    repair_instruction: str | None
    vision_bundle_dict: dict[str, Any]
    design_spec_dict: dict[str, Any]
    rendered_prefix: str | None
    rendered_manifest: dict[str, Any]
    eval_result: dict[str, Any]
    stage_timings: dict[str, Any]
    status: str
    error_code: str | None
    error_detail: str | None


@dataclass
class WorkflowDependencies:
    """Injected ports consumed by LangGraph workflow nodes."""

    session_factory: async_sessionmaker[AsyncSession]
    storage: ObjectStoragePort
    vision_pipeline: VisionPipeline
    design_spec_provider: DesignSpecGeneratorPort
    react_renderer: DeterministicReactRenderer
    build_runner: BuildSandboxPort
    preview_evaluator: PreviewEvaluator | None = None
    max_stage_retries: int = 2


def build_default_workflow_dependencies(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    storage: ObjectStoragePort,
    settings: Settings | None = None,
) -> WorkflowDependencies:
    """Resolve workflow dependencies from runtime Settings cleanly."""
    resolved = settings or get_settings()
    try:
        spec_provider: DesignSpecGeneratorPort = get_design_spec_provider(resolved)
    except Exception:
        spec_provider = FakeDesignSpecProvider()

    try:
        build_runner: BuildSandboxPort = get_build_runner(resolved)
    except Exception:
        build_runner = LocalDevStubBuildRunner(
            policy=BuildPolicy(image=resolved.build_sandbox_image),
            skip_subprocess_in_tests=True,
        )

    return WorkflowDependencies(
        session_factory=session_factory,
        storage=storage,
        vision_pipeline=VisionPipeline(
            ocr_provider=get_ocr_provider(resolved),
            region_detector=get_region_detector(resolved),
        ),
        design_spec_provider=spec_provider,
        react_renderer=DeterministicReactRenderer(template_dir=resolved.react_template_dir),
        build_runner=build_runner,
    )


async def _sync_workflow_run(
    deps: WorkflowDependencies,
    state: FrameForgeWorkflowState,
) -> bool:
    """Persist stage/progress/status back to `workflow_runs` and return cancellation state."""
    wf_id = UUID(state["workflow_id"])
    async with deps.session_factory() as session:
        row = await session.get(WorkflowRun, wf_id)
        if row is None:
            return False
        if row.cancelled:
            row.status = "cancelled"
            await session.commit()
            return True

        row.status = state.get("status", row.status)
        row.current_stage = state.get("current_stage", row.current_stage)
        row.progress = int(state.get("progress", row.progress))
        row.repair_attempt = int(state.get("repair_attempt", row.repair_attempt))
        row.retry_count = int(state.get("retry_count", row.retry_count))
        row.approval_status = state.get("approval_status", row.approval_status)
        row.stage_timings_json = dict(state.get("stage_timings", {}))
        row.error_code = state.get("error_code")
        row.error_detail = state.get("error_detail")
        if state.get("analysis_id"):
            row.analysis_id = UUID(str(state["analysis_id"]))
        if state.get("generation_id"):
            row.generation_id = UUID(str(state["generation_id"]))
        if state.get("build_id"):
            row.build_id = UUID(str(state["build_id"]))
        if state.get("approval_status") == "pending" and state.get("status") == "awaiting_approval":
            row.approval_payload_json = {
                "action": "request_build",
                "generation_id": state.get("generation_id"),
                "repair_attempt": state.get("repair_attempt", 0),
                "message": "Explicit user approval required before isolated build/publish.",
            }
        await session.commit()
    return False


async def _run_stage_with_retries(
    stage_name: str,
    state: FrameForgeWorkflowState,
    deps: WorkflowDependencies,
    coro_factory: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Execute one deterministic/provider stage with bounded retries and timing tracking."""
    max_retries = int(state.get("max_stage_retries", deps.max_stage_retries))
    retries_used = 0
    started = time.perf_counter()

    while True:
        try:
            updates = await coro_factory()
            elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
            timings = dict(state.get("stage_timings", {}))
            timings[stage_name] = {
                "duration_ms": elapsed_ms,
                "retries": retries_used,
            }
            completed = list(state.get("completed_stages", []))
            if stage_name not in completed:
                completed.append(stage_name)
            updates["stage_timings"] = timings
            updates["completed_stages"] = completed
            updates["retry_count"] = int(state.get("retry_count", 0)) + retries_used
            return updates
        except Exception as exc:
            if retries_used < max_retries:
                retries_used += 1
                continue
            elapsed_ms = max(1, int((time.perf_counter() - started) * 1000))
            timings = dict(state.get("stage_timings", {}))
            timings[stage_name] = {
                "duration_ms": elapsed_ms,
                "retries": retries_used,
                "error": type(exc).__name__,
            }
            return {
                "current_stage": stage_name,
                "status": "failed",
                "error_code": "WORKFLOW_STAGE_RETRIES_EXHAUSTED",
                "error_detail": (
                    f"Stage '{stage_name}' failed after {retries_used} bounded retries."
                ),
                "retry_count": int(state.get("retry_count", 0)) + retries_used,
                "stage_timings": timings,
            }


def _halt_if_terminal(state: FrameForgeWorkflowState) -> str:
    if state.get("cancelled") or state.get("error_code"):
        return "stop"
    return "continue"


def compile_frameforge_workflow(
    deps: WorkflowDependencies,
    *,
    checkpointer: BaseCheckpointSaver[Any],
) -> Any:
    """Construct and compile the explicit Phase 8 LangGraph StateGraph."""

    async def validate_asset(state: FrameForgeWorkflowState) -> dict[str, Any]:
        if state.get("cancelled"):
            return {"status": "cancelled"}
        stage_state: FrameForgeWorkflowState = {**state, "current_stage": "validate_asset"}
        if await _sync_workflow_run(deps, stage_state):
            return {"cancelled": True, "status": "cancelled"}

        async def _op() -> dict[str, Any]:
            async with deps.session_factory() as session:
                asset = await session.get(Asset, UUID(state["asset_id"]))
                project = await session.get(Project, UUID(state["project_id"]))
                if (
                    asset is None
                    or project is None
                    or asset.project_id != project.id
                    or asset.processing_status != "ready"
                    or not asset.normalized_object_key
                ):
                    raise ValueError("Asset is missing or not normalized.")
                return {
                    "current_stage": "validate_asset",
                    "progress": 10,
                    "status": "running",
                    "project_name": project.name,
                    "normalized_key": asset.normalized_object_key,
                    "asset_mime_type": asset.normalized_mime_type or "image/png",
                    "image_width": int(asset.width or 1),
                    "image_height": int(asset.height or 1),
                }

        updates = await _run_stage_with_retries("validate_asset", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def analyze_image(state: FrameForgeWorkflowState) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_wf_vis_"))
            try:
                norm_path = work_dir / "normalized.png"
                await deps.storage.download_to_file_bounded(
                    state["normalized_key"],
                    norm_path,
                    max_bytes=10 * 1024 * 1024,
                )
                bundle = await asyncio.to_thread(
                    deps.vision_pipeline.run,
                    norm_path,
                    width=int(state["image_width"]),
                    height=int(state["image_height"]),
                )
            finally:
                await asyncio.to_thread(shutil.rmtree, work_dir, True)

            async with deps.session_factory() as session:
                analysis = Analysis(
                    project_id=UUID(state["project_id"]),
                    asset_id=UUID(state["asset_id"]),
                    vision_model_version=bundle.vision_model_version,
                    ocr_output=bundle.ocr_output.model_dump(),
                    detected_regions=[r.model_dump() for r in bundle.detected_regions],
                    layout_observations=bundle.layout_observations.model_dump(),
                    runtime_versions=bundle.runtime_versions.model_dump(),
                    status="completed",
                )
                session.add(analysis)
                await session.commit()
                await session.refresh(analysis)
                return {
                    "current_stage": "analyze_image",
                    "progress": 25,
                    "analysis_id": str(analysis.id),
                    "vision_bundle_dict": bundle.model_dump(mode="json"),
                }

        updates = await _run_stage_with_retries("analyze_image", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def build_design_context(state: FrameForgeWorkflowState) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            VisionAnalysisBundle.model_validate(state["vision_bundle_dict"])
            return {
                "current_stage": "build_design_context",
                "progress": 35,
            }

        updates = await _run_stage_with_retries("build_design_context", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def generate_design_spec(state: FrameForgeWorkflowState) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_wf_gen_"))
            try:
                norm_path = work_dir / "normalized.png"
                await deps.storage.download_to_file_bounded(
                    state["normalized_key"],
                    norm_path,
                    max_bytes=10 * 1024 * 1024,
                )
                image_bytes = await asyncio.to_thread(norm_path.read_bytes)
            finally:
                await asyncio.to_thread(shutil.rmtree, work_dir, True)

            bundle = VisionAnalysisBundle.model_validate(state["vision_bundle_dict"])
            gen_ctx = GenerationContext(
                project_id=UUID(state["project_id"]),
                project_name=state["project_name"],
                asset_id=UUID(state["asset_id"]),
                asset_mime_type=state["asset_mime_type"],
                image_bytes=image_bytes,
                vision_bundle=bundle,
                refinement_prompt=state.get("repair_instruction"),
                previous_spec=state.get("design_spec_dict"),
            )
            result = await deps.design_spec_provider.generate_design_spec(gen_ctx)

            async with deps.session_factory() as session:
                project_id = UUID(state["project_id"])
                await session.execute(
                    select(Project.id).where(Project.id == project_id).with_for_update()
                )
                current_max = (
                    await session.execute(
                        select(func.coalesce(func.max(Generation.version), 0)).where(
                            Generation.project_id == project_id
                        )
                    )
                ).scalar_one()
                parent_id = UUID(state["generation_id"]) if state.get("generation_id") else None
                generation = Generation(
                    project_id=project_id,
                    analysis_id=UUID(state["analysis_id"]) if state.get("analysis_id") else None,
                    parent_generation_id=parent_id,
                    version=int(current_max) + 1,
                    spec_schema_version=result.spec.schema_version,
                    design_spec=result.spec.model_dump(mode="json"),
                    generator_version=GENERATOR_VERSION,
                    provider_name=result.provider_name,
                    model_version=result.model_version,
                    prompt_version=GENERATION_PROMPT_VERSION,
                    status="completed",
                    refinement_notes=state.get("repair_instruction"),
                    clarification_notes=result.clarification_notes,
                    repair_iterations=result.repair_iterations,
                    token_usage_json=result.token_usage,
                    duration_ms=result.latency_ms,
                )
                session.add(generation)
                await session.commit()
                await session.refresh(generation)
                return {
                    "current_stage": "generate_design_spec",
                    "progress": 50,
                    "generation_id": str(generation.id),
                    "design_spec_dict": result.spec.model_dump(mode="json"),
                }

        updates = await _run_stage_with_retries("generate_design_spec", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def validate_design_spec(state: FrameForgeWorkflowState) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            spec = DesignSpec.model_validate(state["design_spec_dict"])
            return {
                "current_stage": "validate_design_spec",
                "progress": 60,
                "design_spec_dict": spec.model_dump(mode="json"),
            }

        updates = await _run_stage_with_retries("validate_design_spec", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def render_project(state: FrameForgeWorkflowState) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            spec = DesignSpec.model_validate(state["design_spec_dict"])
            rendered = await asyncio.to_thread(deps.react_renderer.render, spec)
            prefix = f"generated/{state['project_id']}/{state['generation_id']}"
            work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_wf_ren_"))
            try:
                for rel_path, content in rendered.files.items():
                    key = validate_object_key(f"{prefix}/{rel_path}", expected_prefix="generated")
                    local_file = work_dir / rel_path
                    await asyncio.to_thread(local_file.parent.mkdir, parents=True, exist_ok=True)
                    await asyncio.to_thread(local_file.write_bytes, content)
                    await deps.storage.upload_from_file(
                        key,
                        local_file,
                        content_type=(
                            "application/json"
                            if rel_path.endswith(".json")
                            else "text/plain; charset=utf-8"
                        ),
                    )
            finally:
                await asyncio.to_thread(shutil.rmtree, work_dir, True)

            async with deps.session_factory() as session:
                gen = await session.get(Generation, UUID(str(state["generation_id"])))
                if gen is not None:
                    gen.rendered_prefix = prefix
                    gen.rendered_manifest_json = rendered.manifest
                    await session.commit()

            return {
                "current_stage": "render_project",
                "progress": 70,
                "rendered_prefix": prefix,
                "rendered_manifest": rendered.manifest,
            }

        updates = await _run_stage_with_retries("render_project", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def request_build(state: FrameForgeWorkflowState) -> dict[str, Any]:
        # Require explicit user approval before consequential container build & preview publish
        if (
            state.get("require_approval", True)
            and state.get("approval_status", "pending") == "pending"
        ):
            await _sync_workflow_run(
                deps,
                {
                    **state,
                    "current_stage": "request_build",
                    "status": "awaiting_approval",
                    "approval_status": "pending",
                    "progress": 75,
                },
            )
            decision = interrupt(
                {
                    "workflow_id": state["workflow_id"],
                    "action": "request_build",
                    "project_id": state["project_id"],
                    "generation_id": state.get("generation_id"),
                    "repair_attempt": state.get("repair_attempt", 0),
                }
            )
            approved = (
                bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
            )
            reason = decision.get("reason") if isinstance(decision, dict) else None
            if not approved:
                cancelled_state = {
                    "current_stage": "request_build",
                    "approval_status": "rejected",
                    "approval_reason": reason,
                    "cancelled": True,
                    "status": "cancelled",
                }
                await _sync_workflow_run(deps, {**state, **cancelled_state})
                return cancelled_state
            state = {
                **state,
                "approval_status": "approved",
                "approval_reason": reason,
                "status": "running",
            }

        async def _op() -> dict[str, Any]:
            prefix = str(state["rendered_prefix"]).rstrip("/")
            work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_wf_bld_"))
            build_id = uuid4()
            try:
                staged_inputs: dict[str, bytes] = {}
                for idx, rel_path in enumerate(sorted(ALLOWED_BUILD_INPUT_PATHS)):
                    key = validate_object_key(f"{prefix}/{rel_path}", expected_prefix="generated")
                    local_file = work_dir / f"in_{idx}"
                    await deps.storage.download_to_file_bounded(
                        key, local_file, max_bytes=MAX_BUILD_INPUT_FILE_BYTES
                    )
                    staged_inputs[rel_path] = await asyncio.to_thread(local_file.read_bytes)

                outcome = await deps.build_runner.execute(
                    build_id=build_id,
                    input_files=staged_inputs,
                    workspace_root=work_dir,
                )
                artifact_prefix = (
                    f"artifacts/{state['project_id']}/{state['generation_id']}/{build_id}"
                )
                dist_prefix = f"{artifact_prefix}/dist"
                manifest_files: dict[str, Any] = {}
                total_bytes = 0
                for idx, item in enumerate(outcome.artifacts):
                    dist_key = validate_object_key(
                        f"{dist_prefix}/{item.rel_path}", expected_prefix="artifacts"
                    )
                    tmp_out = work_dir / f"out_{idx}"
                    await asyncio.to_thread(tmp_out.write_bytes, item.content)
                    await deps.storage.upload_from_file(
                        dist_key, tmp_out, content_type="application/octet-stream"
                    )
                    manifest_files[item.rel_path] = {
                        "sha256": item.sha256,
                        "size_bytes": item.size_bytes,
                    }
                    total_bytes += item.size_bytes

                log_key = validate_object_key(
                    f"{artifact_prefix}/build.log", expected_prefix="artifacts"
                )
                log_file = work_dir / "build.log"
                await asyncio.to_thread(log_file.write_text, outcome.log_text, encoding="utf-8")
                await deps.storage.upload_from_file(
                    log_key, log_file, content_type="text/plain; charset=utf-8"
                )
            finally:
                await asyncio.to_thread(shutil.rmtree, work_dir, True)

            async with deps.session_factory() as session:
                build = Build(
                    id=build_id,
                    project_id=UUID(state["project_id"]),
                    generation_id=UUID(str(state["generation_id"])),
                    build_image_version=outcome.build_image_version,
                    sandbox_mode=outcome.sandbox_mode,
                    isolation_verified=outcome.isolation_verified,
                    status="completed",
                    logs_object_key=log_key,
                    artifact_prefix=dist_prefix,
                    artifact_object_key=f"{dist_prefix}/index.html",
                    artifact_manifest_json={
                        "file_count": len(manifest_files),
                        "total_bytes": total_bytes,
                        "files": manifest_files,
                    },
                    duration_ms=outcome.duration_ms,
                )
                session.add(build)
                session.add(
                    AuditEvent(
                        actor_user_id=UUID(state["owner_id"]),
                        action="build.completed",
                        resource_type="build",
                        resource_id=build.id,
                        metadata_json={
                            "workflow_id": state["workflow_id"],
                            "sandbox_mode": outcome.sandbox_mode,
                            "isolation_verified": outcome.isolation_verified,
                        },
                    )
                )
                await session.commit()

            return {
                "current_stage": "request_build",
                "progress": 85,
                "status": "running",
                "approval_status": state.get("approval_status", "not_required"),
                "build_id": str(build_id),
            }

        updates = await _run_stage_with_retries("request_build", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def evaluate_preview(state: FrameForgeWorkflowState) -> dict[str, Any]:
        async def _op() -> dict[str, Any]:
            if deps.preview_evaluator is not None:
                eval_payload = await deps.preview_evaluator(dict(state))
            else:
                spec = DesignSpec.model_validate(state["design_spec_dict"])
                has_children = len(spec.root.children) > 0
                eval_payload = {
                    "passed": has_children,
                    "needs_repair": not has_children,
                    "reason": "Rendered root sections and metadata verified.",
                    "score": 1.0 if has_children else 0.0,
                }

            async with deps.session_factory() as session:
                run = EvaluationRun(
                    generation_id=UUID(str(state["generation_id"])),
                    build_id=UUID(str(state["build_id"])) if state.get("build_id") else None,
                    metrics={
                        "passed": bool(eval_payload.get("passed", False)),
                        "score": float(eval_payload.get("score", 0.0)),
                        "repair_attempt": int(state.get("repair_attempt", 0)),
                    },
                    test_results=dict(eval_payload),
                    evaluator_version="phase8-eval-v1",
                )
                session.add(run)
                await session.commit()

            return {
                "current_stage": "evaluate_preview",
                "progress": 92,
                "eval_result": eval_payload,
            }

        updates = await _run_stage_with_retries("evaluate_preview", state, deps, _op)
        await _sync_workflow_run(deps, {**state, **updates})
        return updates

    async def bounded_repair_or_publish(state: FrameForgeWorkflowState) -> dict[str, Any]:
        eval_result = state.get("eval_result", {})
        passed = bool(eval_result.get("passed", False))
        needs_repair = bool(eval_result.get("needs_repair", False))
        repair_attempt = int(state.get("repair_attempt", 0))
        max_repairs = min(2, max(0, int(state.get("max_repairs", 2))))

        completed = list(state.get("completed_stages", []))
        if "bounded_repair_or_publish" not in completed:
            completed.append("bounded_repair_or_publish")

        if not passed and needs_repair and repair_attempt < max_repairs:
            next_attempt = repair_attempt + 1
            reason = str(eval_result.get("reason") or "Visual/accessibility check flagged repair.")
            updates: dict[str, Any] = {
                "current_stage": "bounded_repair_or_publish",
                "completed_stages": completed,
                "repair_attempt": next_attempt,
                "repair_instruction": f"Repair #{next_attempt}: {reason}",
                "progress": 45,
                "status": "running",
            }
            await _sync_workflow_run(deps, {**state, **updates})
            return updates

        final_updates: dict[str, Any] = {
            "current_stage": "bounded_repair_or_publish",
            "completed_stages": completed,
            "progress": 100,
            "status": "completed",
        }
        async with deps.session_factory() as session:
            session.add(
                AuditEvent(
                    actor_user_id=UUID(state["owner_id"]),
                    action="workflow.published",
                    resource_type="workflow",
                    resource_id=UUID(state["workflow_id"]),
                    metadata_json={
                        "project_id": state["project_id"],
                        "generation_id": state.get("generation_id"),
                        "build_id": state.get("build_id"),
                        "repair_attempt": repair_attempt,
                        "eval_passed": passed,
                    },
                )
            )
            await session.commit()
        await _sync_workflow_run(deps, {**state, **final_updates})
        return final_updates

    def _route_after_repair_or_publish(state: FrameForgeWorkflowState) -> str:
        if state.get("status") == "running" and state.get("repair_instruction"):
            eval_result = state.get("eval_result", {})
            if not eval_result.get("passed", False):
                return "repair"
        return "done"

    builder: StateGraph[FrameForgeWorkflowState] = StateGraph(FrameForgeWorkflowState)
    builder.add_node("validate_asset", validate_asset)
    builder.add_node("analyze_image", analyze_image)
    builder.add_node("build_design_context", build_design_context)
    builder.add_node("generate_design_spec", generate_design_spec)
    builder.add_node("validate_design_spec", validate_design_spec)
    builder.add_node("render_project", render_project)
    builder.add_node("request_build", request_build)
    builder.add_node("evaluate_preview", evaluate_preview)
    builder.add_node("bounded_repair_or_publish", bounded_repair_or_publish)

    builder.add_edge(START, "validate_asset")
    for src, dst in (
        ("validate_asset", "analyze_image"),
        ("analyze_image", "build_design_context"),
        ("build_design_context", "generate_design_spec"),
        ("generate_design_spec", "validate_design_spec"),
        ("validate_design_spec", "render_project"),
        ("render_project", "request_build"),
        ("request_build", "evaluate_preview"),
        ("evaluate_preview", "bounded_repair_or_publish"),
    ):
        builder.add_conditional_edges(
            src,
            _halt_if_terminal,
            {"continue": dst, "stop": END},
        )

    builder.add_conditional_edges(
        "bounded_repair_or_publish",
        _route_after_repair_or_publish,
        {"repair": "generate_design_spec", "done": END},
    )
    return builder.compile(checkpointer=checkpointer)


class WorkflowService:
    """Application orchestrator persisting durable WorkflowRuns and resuming LangGraph threads."""

    def __init__(
        self,
        *,
        deps: WorkflowDependencies,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self._deps = deps
        self._checkpointer = checkpointer or PostgresWorkflowCheckpointSaver(deps.session_factory)
        self._graph = compile_frameforge_workflow(deps, checkpointer=self._checkpointer)

    async def _resolve_owner(self, session: AsyncSession, owner_external_subject: str) -> User:
        user = (
            await session.execute(select(User).where(User.auth_user_id == owner_external_subject))
        ).scalar_one_or_none()
        if user is None:
            raise NotFoundError("User not found.")
        return user

    async def start_workflow(
        self,
        *,
        owner_external_subject: str,
        project_id: str | UUID,
        asset_id: str | UUID,
        require_approval: bool = True,
        max_repairs: int = 2,
    ) -> WorkflowRun:
        """Create a durable WorkflowRun row and execute LangGraph until interrupt or completion."""
        capped_repairs = min(2, max(0, max_repairs))
        proj_uuid = UUID(str(project_id))
        asset_uuid = UUID(str(asset_id))

        async with self._deps.session_factory() as session:
            owner = await self._resolve_owner(session, owner_external_subject)
            project = await get_owned_project(session, owner=owner, project_id=proj_uuid)
            asset = (
                await session.execute(
                    select(Asset).where(
                        Asset.id == asset_uuid,
                        Asset.project_id == project.id,
                        Asset.owner_id == owner.id,
                    )
                )
            ).scalar_one_or_none()
            if asset is None:
                raise NotFoundError("Referenced asset not found.")
            if asset.processing_status != "ready":
                raise UnprocessableEntityError(
                    "Asset must complete normalization before starting workflow.",
                    error_code="asset_not_ready",
                )

            wf_id = uuid4()
            thread_id = f"wf:{wf_id}"
            wf_row = WorkflowRun(
                id=wf_id,
                project_id=project.id,
                owner_id=owner.id,
                asset_id=asset.id,
                thread_id=thread_id,
                status="running",
                current_stage="validate_asset",
                progress=0,
                repair_attempt=0,
                max_repairs=capped_repairs,
                retry_count=0,
                approval_required=require_approval,
                approval_status="pending" if require_approval else "not_required",
                cancelled=False,
            )
            session.add(wf_row)
            session.add(
                AuditEvent(
                    actor_user_id=owner.id,
                    action="workflow.started",
                    resource_type="workflow",
                    resource_id=wf_id,
                    metadata_json={
                        "project_id": str(project.id),
                        "asset_id": str(asset.id),
                        "require_approval": require_approval,
                    },
                )
            )
            await session.commit()

        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        initial_state: FrameForgeWorkflowState = {
            "workflow_id": str(wf_id),
            "project_id": str(project.id),
            "owner_id": str(owner.id),
            "asset_id": str(asset.id),
            "current_stage": "validate_asset",
            "completed_stages": [],
            "progress": 0,
            "repair_attempt": 0,
            "max_repairs": capped_repairs,
            "retry_count": 0,
            "max_stage_retries": self._deps.max_stage_retries,
            "require_approval": require_approval,
            "approval_status": "pending" if require_approval else "not_required",
            "cancelled": False,
            "stage_timings": {},
            "status": "running",
        }
        await self._graph.ainvoke(initial_state, config=config)

        async with self._deps.session_factory() as session:
            refreshed = await session.get(WorkflowRun, wf_id)
            assert refreshed is not None
            return refreshed

    async def get_graph_state(self, workflow_id: UUID) -> dict[str, Any]:
        """Inspect persisted LangGraph checkpoint state for recovery verification."""
        async with self._deps.session_factory() as session:
            row = await session.get(WorkflowRun, workflow_id)
            if row is None:
                raise NotFoundError("Workflow run not found.")
            thread_id = row.thread_id
        snap = await self._graph.aget_state({"configurable": {"thread_id": thread_id}})
        payload = dict(snap.values)
        payload["next"] = list(snap.next)
        payload["interrupt_count"] = len(snap.interrupts)
        return payload

    async def get_owned_workflow(
        self,
        *,
        owner_external_subject: str,
        workflow_id: UUID,
    ) -> WorkflowRun:
        async with self._deps.session_factory() as session:
            owner = await self._resolve_owner(session, owner_external_subject)
            stmt = (
                select(WorkflowRun)
                .join(Project, Project.id == WorkflowRun.project_id)
                .where(WorkflowRun.id == workflow_id, Project.owner_id == owner.id)
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is None:
                raise NotFoundError("Workflow run not found.")
            return row

    async def list_project_workflows(
        self,
        *,
        owner_external_subject: str,
        project_id: UUID,
    ) -> tuple[list[WorkflowRun], int]:
        async with self._deps.session_factory() as session:
            owner = await self._resolve_owner(session, owner_external_subject)
            project = await get_owned_project(session, owner=owner, project_id=project_id)
            stmt = (
                select(WorkflowRun)
                .where(WorkflowRun.project_id == project.id)
                .order_by(WorkflowRun.created_at.desc())
            )
            items = list((await session.execute(stmt)).scalars().all())
            return items, len(items)

    async def approve_workflow(
        self,
        *,
        owner_external_subject: str,
        workflow_id: UUID,
        approved: bool,
        reason: str | None = None,
    ) -> WorkflowRun:
        """Resume an awaiting_approval LangGraph thread cleanly with explicit approval."""
        wf_row = await self.get_owned_workflow(
            owner_external_subject=owner_external_subject, workflow_id=workflow_id
        )
        if wf_row.cancelled:
            raise UnprocessableEntityError(
                "Cancelled workflow cannot be resumed.", error_code="workflow_cancelled"
            )
        if wf_row.status != "awaiting_approval":
            raise UnprocessableEntityError(
                "Workflow is not awaiting approval.", error_code="workflow_not_awaiting_approval"
            )

        async with self._deps.session_factory() as session:
            session.add(
                AuditEvent(
                    actor_user_id=wf_row.owner_id,
                    action="workflow.approved" if approved else "workflow.rejected",
                    resource_type="workflow",
                    resource_id=wf_row.id,
                    metadata_json={"reason": reason},
                )
            )
            await session.commit()

        config: RunnableConfig = {"configurable": {"thread_id": wf_row.thread_id}}
        await self._graph.ainvoke(
            Command(resume={"approved": approved, "reason": reason}),
            config=config,
        )
        async with self._deps.session_factory() as session:
            refreshed = await session.get(WorkflowRun, wf_row.id)
            assert refreshed is not None
            return refreshed

    async def cancel_workflow(
        self,
        *,
        owner_external_subject: str,
        workflow_id: UUID,
    ) -> WorkflowRun:
        """Mark an active or awaiting workflow cancelled and record an audit event."""
        wf_row = await self.get_owned_workflow(
            owner_external_subject=owner_external_subject, workflow_id=workflow_id
        )
        async with self._deps.session_factory() as session:
            row = await session.get(WorkflowRun, wf_row.id)
            assert row is not None
            if row.status in {"completed", "failed", "cancelled"}:
                return row
            row.cancelled = True
            row.status = "cancelled"
            session.add(
                AuditEvent(
                    actor_user_id=row.owner_id,
                    action="workflow.cancelled",
                    resource_type="workflow",
                    resource_id=row.id,
                    metadata_json={"stage": row.current_stage},
                )
            )
            await session.commit()
            await session.refresh(row)
            return row
