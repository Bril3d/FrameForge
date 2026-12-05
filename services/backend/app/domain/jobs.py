from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

DEMO_JOB_TYPE = "demo_asset_pipeline"


class DemoJobCreateRequest(BaseModel):
    """Request payload to enqueue a Phase 4 harmless demo background job."""

    model_config = ConfigDict(extra="forbid")

    asset_id: UUID | None = None
    simulate_failures: int = Field(default=0, ge=0, le=5)
    step_delay_ms: int = Field(default=250, ge=0, le=2000)


class JobResponse(BaseModel):
    """Serialized durable background job representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    project_id: UUID | None = None
    asset_id: UUID | None = None
    job_type: str
    status: str
    stage: str
    progress: int
    retries: int
    max_retries: int
    error_code: str | None = None
    error_detail: str | None = None
    result_json: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class JobListResponse(BaseModel):
    """Paginated list of jobs scoped to an owned project."""

    items: list[JobResponse]
    total: int
    limit: int
    offset: int
