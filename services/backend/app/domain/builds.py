from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.jobs import JobResponse

BUILD_JOB_TYPE = "isolated_build"


class BuildResponse(BaseModel):
    """Persisted isolated build execution metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    generation_id: UUID
    job_id: UUID | None = None
    build_image_version: str
    sandbox_mode: str
    isolation_verified: bool
    status: Literal["pending", "running", "completed", "failed"] | str
    logs_object_key: str | None = None
    artifact_prefix: str | None = None
    artifact_object_key: str | None = None
    artifact_manifest: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias="artifact_manifest_json",
    )
    error_code: str | None = None
    duration_ms: int | None = None
    created_at: datetime
    updated_at: datetime


class BuildEnqueueResponse(BaseModel):
    """Immediate response returned when queueing an isolated build job."""

    build: BuildResponse
    job: JobResponse


class BuildListResponse(BaseModel):
    """List of builds associated with an owned project."""

    items: list[BuildResponse]
    total: int


class PreviewSessionResponse(BaseModel):
    """Short-lived signed preview session pointing to the isolated preview host."""

    build_id: UUID
    generation_id: UUID
    preview_url: str
    expires_at: datetime
    sandbox_attributes: list[str]
    csp_policy: str
    sandbox_mode: str
    isolation_verified: bool


class BuildLogsResponse(BaseModel):
    """Sanitized build log transcript retrieved from private artifact storage."""

    build_id: UUID
    log_text: str


class ExportResponse(BaseModel):
    """Safe ZIP export archive metadata and short-lived presigned download URL."""

    export_id: UUID
    generation_id: UUID
    project_id: UUID
    object_key: str
    download_url: str
    sha256: str
    byte_size: int
    file_count: int
    included_files: list[str]
    expires_at: datetime
