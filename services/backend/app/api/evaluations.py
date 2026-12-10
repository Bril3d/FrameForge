from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.dependencies import CurrentUserDep, DbSessionDep
from app.application import evaluations as evaluation_service
from app.core.errors import ErrorResponse
from app.domain.evaluations import (
    BenchmarkSummaryResponse,
    EvaluationRunListResponse,
    EvaluationRunResponse,
)

evaluations_router = APIRouter(
    prefix="/evaluations",
    tags=["evaluations"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@evaluations_router.get(
    "",
    summary="List persisted evaluation runs owned by caller",
)
async def list_evaluation_runs(
    current_user: CurrentUserDep,
    session: DbSessionDep,
    project_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EvaluationRunListResponse:
    """List owned evaluation runs across projects or scoped to a single owned project."""
    items, total = await evaluation_service.list_owned_evaluation_runs(
        session,
        owner=current_user,
        project_id=project_id,
        limit=limit,
        offset=offset,
    )
    return EvaluationRunListResponse(
        items=[EvaluationRunResponse.model_validate(row) for row in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@evaluations_router.get(
    "/benchmarks",
    summary="List recorded Phase 9 comparison benchmark summaries",
)
async def list_benchmark_summaries(
    _current_user: CurrentUserDep,
) -> BenchmarkSummaryResponse:
    """Return recorded baseline-vs-enhanced benchmark summaries and MLflow run identifiers."""
    benchmarks = evaluation_service.load_recorded_benchmarks()
    return BenchmarkSummaryResponse(benchmarks=benchmarks, total=len(benchmarks))
