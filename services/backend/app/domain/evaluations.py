from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.evals.runner import ComparisonBenchmarkResult


class EvaluationRunResponse(BaseModel):
    """Serialized EvaluationRun database record owned by the caller's project."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    generation_id: UUID
    build_id: UUID | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    test_results: dict[str, Any] = Field(default_factory=dict)
    evaluator_version: str
    dataset_version: str | None = None
    created_at: datetime
    updated_at: datetime


class EvaluationRunListResponse(BaseModel):
    """Paginated list of evaluation runs owned by the authenticated user."""

    items: list[EvaluationRunResponse]
    total: int
    limit: int
    offset: int


class BenchmarkSummaryResponse(BaseModel):
    """Recorded reproducible baseline-vs-enhanced benchmark summaries."""

    benchmarks: list[ComparisonBenchmarkResult]
    total: int
