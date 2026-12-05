from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WorkflowStartRequest(BaseModel):
    """Request to launch an explicit LangGraph end-to-end orchestration workflow."""

    model_config = ConfigDict(extra="forbid")

    asset_id: UUID
    require_approval: bool = True
    max_repairs: int = Field(default=2, ge=0, le=5)


class WorkflowApprovalRequest(BaseModel):
    """Explicit user approval/rejection decision for paused consequential build/publish."""

    model_config = ConfigDict(extra="forbid")

    approved: bool
    reason: str | None = Field(default=None, max_length=500)


class WorkflowRunResponse(BaseModel):
    """Durable workflow run state, progress, stage timings, and approval gate status."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    owner_id: UUID
    asset_id: UUID | None = None
    analysis_id: UUID | None = None
    generation_id: UUID | None = None
    build_id: UUID | None = None
    thread_id: str
    status: (
        Literal[
            "queued",
            "running",
            "awaiting_approval",
            "completed",
            "cancelled",
            "failed",
        ]
        | str
    )
    current_stage: str
    progress: int
    repair_attempt: int
    max_repairs: int
    retry_count: int
    approval_required: bool
    approval_status: str
    approval_payload: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias="approval_payload_json",
    )
    cancelled: bool
    error_code: str | None = None
    error_detail: str | None = None
    stage_timings: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias="stage_timings_json",
    )
    created_at: datetime
    updated_at: datetime


class WorkflowRunListResponse(BaseModel):
    """List of workflow runs scoped to an owned project."""

    items: list[WorkflowRunResponse]
    total: int
