from __future__ import annotations

import json
import os
import sys
from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application import analyses as analysis_service
from app.application import builds as build_service
from app.application import generations as generation_service
from app.application import jobs as job_service
from app.application import projects as project_service
from app.application.outbox import dispatch_pending_outbox_events
from app.application.users import ensure_user_for_principal
from app.builds.docker_runner import SandboxBlockedError
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import JWKSVerifier
from app.domain.analyses import AnalysisCreateRequest
from app.domain.design_spec import DesignSpec
from app.domain.generations import GenerationCreateRequest
from app.infrastructure.db import create_engine, create_session_factory
from app.infrastructure.models import AuditEvent, EvaluationRun, Project, User
from app.infrastructure.storage import ObjectStoragePort, S3ObjectStorage

EXPECTED_TOOL_NAMES: tuple[str, ...] = (
    "frameforge.get_project_context",
    "frameforge.analyze_asset",
    "frameforge.get_analysis",
    "frameforge.generate_design_spec",
    "frameforge.validate_design_spec",
    "frameforge.request_build",
    "frameforge.get_job_status",
    "frameforge.get_evaluation",
    "frameforge.export_project",
)


class _StrictMCPInput(BaseModel):
    """Base strict input schema rejecting unknown parameters."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    auth_token: str | None = Field(
        default=None,
        min_length=16,
        max_length=4096,
        description="Short-lived Bearer JWT verified against FrameForge JWKS.",
    )


class GetProjectContextInput(_StrictMCPInput):
    project_id: UUID = Field(description="Owned FrameForge project UUID.")


class AnalyzeAssetInput(_StrictMCPInput):
    project_id: UUID = Field(description="Owned FrameForge project UUID.")
    asset_id: UUID = Field(description="Ready normalized Asset UUID belonging to project_id.")
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class GetAnalysisInput(_StrictMCPInput):
    analysis_id: UUID = Field(description="Owned Analysis UUID.")


class GenerateDesignSpecInput(_StrictMCPInput):
    project_id: UUID = Field(description="Owned FrameForge project UUID.")
    analysis_id: UUID = Field(description="Completed Analysis UUID belonging to project_id.")
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ValidateDesignSpecInput(_StrictMCPInput):
    project_id: UUID = Field(description="Owned FrameForge project UUID.")
    design_spec: dict[str, Any] = Field(description="Candidate DesignSpec JSON object.")


class RequestBuildInput(_StrictMCPInput):
    generation_id: UUID = Field(description="Completed immutable Generation UUID.")
    approved: bool = Field(
        default=False,
        description="Explicit user approval required before consequential build execution.",
    )
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class GetJobStatusInput(_StrictMCPInput):
    job_id: UUID = Field(description="Owned Job UUID.")


class GetEvaluationInput(_StrictMCPInput):
    project_id: UUID = Field(description="Owned FrameForge project UUID.")
    generation_id: UUID | None = Field(default=None, description="Optional Generation UUID filter.")
    limit: int = Field(default=10, ge=1, le=50)


class ExportProjectInput(_StrictMCPInput):
    generation_id: UUID = Field(description="Completed Generation UUID to export.")
    approved: bool = Field(
        default=False,
        description="Explicit user approval required before consequential ZIP export.",
    )


def _json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=str)


def create_frameforge_mcp_server(
    *,
    settings: Settings | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    storage: ObjectStoragePort | None = None,
    redis_pool: Any | None = None,
    jwks_verifier: JWKSVerifier | None = None,
) -> MCPServer:
    """Create the internal FrameForge MCP server exposing only narrow project-scoped tools."""
    resolved_settings = settings or get_settings()
    if session_factory is None:
        engine = create_engine(resolved_settings.database_url)
        resolved_session_factory = create_session_factory(engine)
    else:
        resolved_session_factory = session_factory

    resolved_storage = storage or S3ObjectStorage(resolved_settings)
    resolved_verifier = jwks_verifier or JWKSVerifier(resolved_settings)

    mcp = MCPServer(
        "frameforge_mcp",
        instructions=(
            "Internal project-scoped FrameForge tools. Every tool enforces JWT authentication, "
            "project ownership, schema bounds, and explicit approval for build/export actions."
        ),
    )

    async def _record_mcp_audit(
        session: AsyncSession,
        *,
        user_id: UUID | None,
        action: str,
        tool_name: str,
        resource_type: str = "mcp_tool",
        resource_id: UUID | None = None,
        detail: str | None = None,
    ) -> None:
        session.add(
            AuditEvent(
                actor_user_id=user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                metadata_json={"tool": tool_name, "detail": detail},
            )
        )
        await session.commit()

    async def _authenticate_caller(
        session: AsyncSession,
        *,
        auth_token: str | None,
        required_scope: str,
        tool_name: str,
    ) -> User:
        raw_token = auth_token or os.getenv("FRAMEFORGE_MCP_TOKEN")
        if not raw_token:
            await _record_mcp_audit(
                session,
                user_id=None,
                action="mcp.tool_denied",
                tool_name=tool_name,
                detail="missing_token",
            )
            raise ToolError("authentication_required: Missing bearer JWT.")

        try:
            principal = await resolved_verifier.verify_token(raw_token)
        except AppError as exc:
            await _record_mcp_audit(
                session,
                user_id=None,
                action="mcp.tool_denied",
                tool_name=tool_name,
                detail=exc.error_code,
            )
            raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

        user = await ensure_user_for_principal(session, principal)
        if required_scope and required_scope not in principal.scopes:
            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_denied",
                tool_name=tool_name,
                detail=f"missing_scope:{required_scope}",
            )
            raise ToolError(f"permission_denied: Required scope '{required_scope}' is missing.")
        return user

    @mcp.tool(
        name="frameforge.get_project_context",
        title="Get Project Context",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_project_context(params: GetProjectContextInput) -> str:
        """Retrieve owned project summary, latest analyses, generations, and builds."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:read",
                tool_name="frameforge.get_project_context",
            )
            try:
                project = await project_service.get_owned_project(
                    session, owner=user, project_id=params.project_id
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.get_project_context",
                    resource_type="project",
                    resource_id=params.project_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            analyses, _ = await analysis_service.list_project_analyses(
                session, owner=user, project_id=project.id
            )
            generations, _ = await generation_service.list_project_generations(
                session, owner=user, project_id=project.id
            )
            builds, _ = await build_service.list_project_builds(
                session, owner=user, project_id=project.id
            )
            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.get_project_context",
                resource_type="project",
                resource_id=project.id,
            )
            return _json_text(
                {
                    "project": {
                        "id": str(project.id),
                        "name": project.name,
                        "status": project.status,
                        "target_framework": project.target_framework,
                    },
                    "analysis_ids": [str(a.id) for a in analyses[:10]],
                    "generation_versions": [
                        {"id": str(g.id), "version": g.version, "status": g.status}
                        for g in generations[:10]
                    ],
                    "build_ids": [str(b.id) for b in builds[:10]],
                }
            )

    @mcp.tool(
        name="frameforge.analyze_asset",
        title="Analyze Asset",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def analyze_asset(params: AnalyzeAssetInput) -> str:
        """Enqueue Vision Engine OCR and layout analysis on an owned normalized asset."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:write",
                tool_name="frameforge.analyze_asset",
            )
            try:
                analysis, job, created = await analysis_service.enqueue_analysis(
                    session,
                    owner=user,
                    project_id=params.project_id,
                    payload=AnalysisCreateRequest(asset_id=params.asset_id),
                    settings=resolved_settings,
                    idempotency_key=params.idempotency_key,
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.analyze_asset",
                    resource_type="project",
                    resource_id=params.project_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            if created and redis_pool is not None:
                await dispatch_pending_outbox_events(session, redis_pool, limit=10)

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.analyze_asset",
                resource_type="analysis",
                resource_id=analysis.id,
            )
            return _json_text(
                {
                    "analysis_id": str(analysis.id),
                    "job_id": str(job.id),
                    "status": analysis.status,
                }
            )

    @mcp.tool(
        name="frameforge.get_analysis",
        title="Get Vision Analysis",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_analysis(params: GetAnalysisInput) -> str:
        """Fetch an owned Vision Engine analysis result."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:read",
                tool_name="frameforge.get_analysis",
            )
            try:
                analysis = await analysis_service.get_owned_analysis(
                    session, owner=user, analysis_id=params.analysis_id
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.get_analysis",
                    resource_type="analysis",
                    resource_id=params.analysis_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.get_analysis",
                resource_type="analysis",
                resource_id=analysis.id,
            )
            return _json_text(
                {
                    "id": str(analysis.id),
                    "project_id": str(analysis.project_id),
                    "status": analysis.status,
                    "vision_model_version": analysis.vision_model_version,
                    "ocr_output": analysis.ocr_output,
                    "detected_regions": analysis.detected_regions,
                    "layout_observations": analysis.layout_observations,
                }
            )

    @mcp.tool(
        name="frameforge.generate_design_spec",
        title="Generate DesignSpec",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def generate_design_spec(params: GenerateDesignSpecInput) -> str:
        """Enqueue DesignSpec generation and deterministic rendering from a completed analysis."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:write",
                tool_name="frameforge.generate_design_spec",
            )
            try:
                gen, job, created = await generation_service.enqueue_generation(
                    session,
                    owner=user,
                    project_id=params.project_id,
                    payload=GenerationCreateRequest(analysis_id=params.analysis_id),
                    settings=resolved_settings,
                    idempotency_key=params.idempotency_key,
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.generate_design_spec",
                    resource_type="project",
                    resource_id=params.project_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            if created and redis_pool is not None:
                await dispatch_pending_outbox_events(session, redis_pool, limit=10)

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.generate_design_spec",
                resource_type="generation",
                resource_id=gen.id,
            )
            return _json_text(
                {
                    "generation_id": str(gen.id),
                    "version": gen.version,
                    "job_id": str(job.id),
                    "status": gen.status,
                }
            )

    @mcp.tool(
        name="frameforge.validate_design_spec",
        title="Validate DesignSpec",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def validate_design_spec(params: ValidateDesignSpecInput) -> str:
        """Validate a candidate DesignSpec against FrameForge strict allowlist rules."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:read",
                tool_name="frameforge.validate_design_spec",
            )
            try:
                await project_service.get_owned_project(
                    session, owner=user, project_id=params.project_id
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.validate_design_spec",
                    resource_type="project",
                    resource_id=params.project_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            try:
                validated = DesignSpec.model_validate(params.design_spec)
            except ValidationError as exc:
                errors = [err.get("msg", "validation error") for err in exc.errors()[:8]]
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_executed",
                    tool_name="frameforge.validate_design_spec",
                    resource_type="project",
                    resource_id=params.project_id,
                    detail="invalid_design_spec",
                )
                return _json_text({"valid": False, "errors": errors})

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.validate_design_spec",
                resource_type="project",
                resource_id=params.project_id,
                detail="valid",
            )
            return _json_text(
                {
                    "valid": True,
                    "schema_version": validated.schema_version,
                    "page_title": validated.page.title,
                }
            )

    @mcp.tool(
        name="frameforge.request_build",
        title="Request Isolated Build (Consequential)",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def request_build(params: RequestBuildInput) -> str:
        """Enqueue an isolated build job; requires explicit approved=true user confirmation."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:write",
                tool_name="frameforge.request_build",
            )
            if not params.approved:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.approval_required",
                    tool_name="frameforge.request_build",
                    resource_type="generation",
                    resource_id=params.generation_id,
                    detail="approved=false",
                )
                raise ToolError(
                    "approval_required: Consequential build execution requires approved=true."
                )

            try:
                build, job, created = await build_service.enqueue_build(
                    session,
                    owner=user,
                    generation_id=params.generation_id,
                    settings=resolved_settings,
                    idempotency_key=params.idempotency_key,
                )
            except (AppError, SandboxBlockedError) as exc:
                detail = getattr(exc, "detail", str(exc))
                err_code = getattr(exc, "error_code", "build_denied")
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.request_build",
                    resource_type="generation",
                    resource_id=params.generation_id,
                    detail=err_code,
                )
                raise ToolError(f"{err_code}: {detail}") from exc

            if created and redis_pool is not None:
                await dispatch_pending_outbox_events(session, redis_pool, limit=10)

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.request_build",
                resource_type="build",
                resource_id=build.id,
            )
            return _json_text(
                {
                    "build": {
                        "id": str(build.id),
                        "generation_id": str(build.generation_id),
                        "status": build.status,
                        "sandbox_mode": build.sandbox_mode,
                    },
                    "job_id": str(job.id),
                }
            )

    @mcp.tool(
        name="frameforge.get_job_status",
        title="Get Job Status",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_job_status(params: GetJobStatusInput) -> str:
        """Inspect status, stage, progress, and retries of an owned background job."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:read",
                tool_name="frameforge.get_job_status",
            )
            try:
                job = await job_service.get_owned_job(session, owner=user, job_id=params.job_id)
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.get_job_status",
                    resource_type="job",
                    resource_id=params.job_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.get_job_status",
                resource_type="job",
                resource_id=job.id,
            )
            return _json_text(
                {
                    "id": str(job.id),
                    "job_type": job.job_type,
                    "status": job.status,
                    "stage": job.stage,
                    "progress": job.progress,
                    "retries": job.retries,
                    "error_code": job.error_code,
                }
            )

    @mcp.tool(
        name="frameforge.get_evaluation",
        title="Get Evaluation Results",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_evaluation(params: GetEvaluationInput) -> str:
        """Retrieve evaluation runs scoped to an owned project."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:read",
                tool_name="frameforge.get_evaluation",
            )
            try:
                project = await project_service.get_owned_project(
                    session, owner=user, project_id=params.project_id
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.get_evaluation",
                    resource_type="project",
                    resource_id=params.project_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            stmt = (
                select(EvaluationRun)
                .join(
                    # Only join generations belonging to the owned project
                    Project,
                    Project.id == project.id,
                )
                .order_by(EvaluationRun.created_at.desc())
                .limit(params.limit)
            )
            # Filter via generations belonging to owned project directly
            from app.infrastructure.models import Generation

            stmt = (
                select(EvaluationRun)
                .join(Generation, Generation.id == EvaluationRun.generation_id)
                .where(Generation.project_id == project.id)
                .order_by(EvaluationRun.created_at.desc())
                .limit(params.limit)
            )
            if params.generation_id is not None:
                stmt = stmt.where(EvaluationRun.generation_id == params.generation_id)
            rows = (await session.execute(stmt)).scalars().all()

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.get_evaluation",
                resource_type="project",
                resource_id=project.id,
            )
            return _json_text(
                {
                    "project_id": str(project.id),
                    "items": [
                        {
                            "id": str(item.id),
                            "generation_id": str(item.generation_id),
                            "build_id": str(item.build_id) if item.build_id else None,
                            "metrics": item.metrics,
                            "test_results": item.test_results,
                            "evaluator_version": item.evaluator_version,
                        }
                        for item in rows
                    ],
                }
            )

    @mcp.tool(
        name="frameforge.export_project",
        title="Export Safe ZIP Archive (Consequential)",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def export_project(params: ExportProjectInput) -> str:
        """Create a safe ZIP archive for an owned generation; requires approved=true."""
        async with resolved_session_factory() as session:
            user = await _authenticate_caller(
                session,
                auth_token=params.auth_token,
                required_scope="projects:write",
                tool_name="frameforge.export_project",
            )
            if not params.approved:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.approval_required",
                    tool_name="frameforge.export_project",
                    resource_type="generation",
                    resource_id=params.generation_id,
                    detail="approved=false",
                )
                raise ToolError(
                    "approval_required: Consequential project export requires approved=true."
                )

            try:
                export_res = await build_service.create_generation_export(
                    session,
                    storage=resolved_storage,
                    owner=user,
                    generation_id=params.generation_id,
                    settings=resolved_settings,
                )
            except AppError as exc:
                await _record_mcp_audit(
                    session,
                    user_id=user.id,
                    action="mcp.tool_denied",
                    tool_name="frameforge.export_project",
                    resource_type="generation",
                    resource_id=params.generation_id,
                    detail=exc.error_code,
                )
                raise ToolError(f"{exc.error_code}: {exc.detail}") from exc

            await _record_mcp_audit(
                session,
                user_id=user.id,
                action="mcp.tool_executed",
                tool_name="frameforge.export_project",
                resource_type="generation",
                resource_id=params.generation_id,
            )
            return _json_text(
                {
                    "export_id": str(export_res.export_id),
                    "object_key": export_res.object_key,
                    "download_url": export_res.download_url,
                    "sha256": export_res.sha256,
                    "byte_size": export_res.byte_size,
                    "file_count": export_res.file_count,
                }
            )

    return mcp


def main() -> None:
    """Run FrameForge internal MCP server over stdio (default) for local MCP Inspector."""
    transport = "stdio"
    if "--transport" in sys.argv:
        idx = sys.argv.index("--transport")
        if idx + 1 < len(sys.argv):
            transport = sys.argv[idx + 1]
    server = create_frameforge_mcp_server()
    if transport == "streamable-http":
        server.run(transport="streamable-http")
    else:
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
