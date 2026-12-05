from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.jobs import JobResponse

GENERATION_JOB_TYPE = "design_generation"


class GenerationCreateRequest(BaseModel):
    """Request to create a new immutable DesignSpec + React render generation."""

    analysis_id: UUID


class GenerationRefinementRequest(BaseModel):
    """Request to create an immutable refined version derived from an existing generation."""

    instruction: str = Field(min_length=3, max_length=1000)


class GenerationResponse(BaseModel):
    """Immutable versioned DesignSpec generation record returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    analysis_id: UUID | None
    parent_generation_id: UUID | None
    job_id: UUID | None
    version: int
    spec_schema_version: str
    generator_version: str
    provider_name: str
    model_version: str
    prompt_version: str
    status: Literal["pending", "running", "completed", "failed"] | str
    refinement_notes: str | None = None
    clarification_notes: list[str] = Field(default_factory=list)
    repair_iterations: int = 0
    token_usage: dict[str, Any] = Field(default_factory=dict, validation_alias="token_usage_json")
    design_spec: dict[str, Any] = Field(default_factory=dict)
    rendered_prefix: str | None = None
    rendered_manifest: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias="rendered_manifest_json",
    )
    error_code: str | None = None
    duration_ms: int | None = None
    created_at: datetime
    updated_at: datetime


class GenerationEnqueueResponse(BaseModel):
    """Immediate response returned when queueing a generation or refinement job."""

    generation: GenerationResponse
    job: JobResponse


class GenerationListResponse(BaseModel):
    """Paginated/complete list of immutable generations for a project."""

    items: list[GenerationResponse]
    total: int


class GenerationSourceResponse(BaseModel):
    """Safely retrieved deterministic React template source snapshot."""

    generation_id: UUID
    version: int
    app_tsx: str
    design_spec_json: str
    files: list[dict[str, Any]]
