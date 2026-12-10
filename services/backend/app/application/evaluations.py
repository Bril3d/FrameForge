from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.evals.runner import ComparisonBenchmarkResult
from app.infrastructure.models import EvaluationRun, Generation, Project, User

logger = logging.getLogger(__name__)


def _default_benchmark_results_dir() -> Path:
    return Path(__file__).resolve().parents[4] / "evals" / "results"


async def list_owned_evaluation_runs(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[EvaluationRun], int]:
    """List EvaluationRun rows strictly scoped to projects owned by the caller."""
    filters = [Project.owner_id == owner.id]
    if project_id is not None:
        filters.append(Project.id == project_id)

    total_stmt = (
        select(func.count())
        .select_from(EvaluationRun)
        .join(Generation, EvaluationRun.generation_id == Generation.id)
        .join(Project, Generation.project_id == Project.id)
        .where(*filters)
    )
    total = int((await session.execute(total_stmt)).scalar_one())

    items_stmt = (
        select(EvaluationRun)
        .join(Generation, EvaluationRun.generation_id == Generation.id)
        .join(Project, Generation.project_id == Project.id)
        .where(*filters)
        .order_by(EvaluationRun.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(items_stmt)).scalars().all())
    return items, total


def load_recorded_benchmarks(
    *,
    results_dir: Path | None = None,
) -> list[ComparisonBenchmarkResult]:
    """Read validated ComparisonBenchmarkResult JSON snapshots from evals/results."""
    target_dir = results_dir if results_dir is not None else _default_benchmark_results_dir()
    if not target_dir.is_dir():
        return []

    benchmarks: list[ComparisonBenchmarkResult] = []
    for candidate in sorted(target_dir.glob("*.json")):
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
            if (
                not isinstance(payload, dict)
                or "baseline" not in payload
                or "enhanced" not in payload
            ):
                continue
            benchmarks.append(ComparisonBenchmarkResult.model_validate(payload))
        except Exception as exc:
            logger.warning("Skipping non-benchmark JSON artifact %s: %s", candidate.name, exc)

    benchmarks.sort(key=lambda item: item.generated_at, reverse=True)
    return benchmarks
