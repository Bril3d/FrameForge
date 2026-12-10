import json
from pathlib import Path
from uuid import UUID

import mlflow
import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.evals.runner import (
    EvaluationSuiteRunner,
    compare_benchmark_runs,
    render_benchmark_markdown_report,
)
from app.evals.tracker import MLflowExperimentTracker
from app.infrastructure.models import EvaluationRun, Generation


def _create_mini_dataset(root: Path) -> Path:
    images_dir = root / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    import hashlib

    samples = []
    for idx, (split, color) in enumerate(
        [("train", (20, 40, 60)), ("validation", (80, 100, 120)), ("test", (140, 160, 180))],
        start=1,
    ):
        img_path = images_dir / f"sample_{idx}.png"
        Image.new("RGB", (320, 180), color=color).save(img_path, format="PNG")
        digest = hashlib.sha256(img_path.read_bytes()).hexdigest()
        samples.append(
            {
                "id": f"s-{idx}",
                "split": split,
                "image_path": f"images/sample_{idx}.png",
                "sha256": digest,
                "width": 320,
                "height": 180,
                "license": "MIT",
                "source": "Synthetic unit dataset",
                "ground_truth_texts": [
                    {
                        "order": 1,
                        "text": "Sample Heading",
                        "bbox": {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.1},
                    }
                ],
                "ground_truth_regions": [
                    {
                        "id": "gt-1",
                        "role": "Card",
                        "bbox": {"x": 0.05, "y": 0.05, "w": 0.9, "h": 0.8},
                    }
                ],
                "expected_components": ["Page", "Hero"],
            }
        )

    manifest = {
        "dataset_name": "unit_eval_v1",
        "dataset_version": "1.0.0",
        "license": "MIT",
        "source": "Synthetic unit test",
        "samples": samples,
    }
    manifest_path = root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


@pytest.mark.asyncio
async def test_evaluation_runner_compares_baseline_vs_enhanced_and_logs_mlflow(
    tmp_path: Path,
) -> None:
    manifest_path = _create_mini_dataset(tmp_path / "dataset")
    tracking_dir = tmp_path / "mlruns"
    tracker = MLflowExperimentTracker(
        tracking_uri=tracking_dir.as_uri(),
        experiment_name="frameforge-phase9-unit",
    )
    runner = EvaluationSuiteRunner(tracker=tracker)

    comparison = await runner.run_comparison(
        manifest_path=manifest_path,
        split="test",
        ocr_mode="stub",
        llm_mode="fake",
        output_dir=tmp_path / "artifacts",
    )

    assert comparison.dataset_name == "unit_eval_v1"
    assert comparison.dataset_version == "1.0.0"
    assert comparison.split == "test"
    assert comparison.leakage_check_passed is True
    assert comparison.baseline.sample_count == 1
    assert comparison.enhanced.sample_count == 1
    assert comparison.enhanced.design_spec_valid_rate == 1.0
    assert comparison.enhanced.build_success_rate == 1.0
    assert comparison.enhanced.a11y_pass_rate == 1.0
    assert comparison.enhanced.mlflow_run_id is not None

    # Verify MLflow logged params, metrics, and artifacts cleanly
    mlflow.set_tracking_uri(tracking_dir.as_uri())
    run_info = mlflow.get_run(comparison.enhanced.mlflow_run_id)
    assert run_info.data.params["dataset_version"] == "1.0.0"
    assert run_info.data.params["split"] == "test"
    assert "design_spec_valid_rate" in run_info.data.metrics
    assert "estimated_cost_usd" in run_info.data.metrics

    deltas = compare_benchmark_runs(comparison.baseline, comparison.enhanced)
    assert "cer_delta" in deltas
    assert "latency_delta_ms" in deltas

    report_md = render_benchmark_markdown_report(comparison)
    assert "unit_eval_v1" in report_md
    assert comparison.enhanced.mlflow_run_id in report_md
    assert "Limitations" in report_md


@pytest.mark.asyncio
async def test_evaluations_api_lists_owned_runs_and_benchmarks(
    client: AsyncClient,
    auth_client_a: AsyncClient,
    auth_client_b: AsyncClient,
    db_session: AsyncSession,
) -> None:
    assert (await client.get("/api/v1/evaluations")).status_code == 401
    assert (await client.get("/api/v1/evaluations/benchmarks")).status_code == 401

    resp_a = await auth_client_a.get("/api/v1/evaluations")
    assert resp_a.status_code == 200
    assert resp_a.json()["total"] == 0

    proj_resp = await auth_client_a.post(
        "/api/v1/projects",
        json={"name": "Eval Owned Project"},
    )
    assert proj_resp.status_code == 201
    project_id = UUID(proj_resp.json()["id"])

    generation = Generation(
        project_id=project_id,
        version=1,
        generator_version="frameforge-renderer-1.0.0",
        model_version="fake-designspec-v1",
        status="completed",
    )
    db_session.add(generation)
    await db_session.flush()

    eval_run = EvaluationRun(
        generation_id=generation.id,
        metrics={"ssim": 0.85, "a11y_pass": True},
        test_results={"checks_passed": 7, "checks_total": 7},
        evaluator_version="phase9-v1",
        dataset_version="phase9_ui_eval:1.0.0",
    )
    db_session.add(eval_run)
    await db_session.commit()

    own_runs = await auth_client_a.get("/api/v1/evaluations")
    assert own_runs.status_code == 200
    assert own_runs.json()["total"] == 1
    assert own_runs.json()["items"][0]["evaluator_version"] == "phase9-v1"

    other_runs = await auth_client_b.get("/api/v1/evaluations")
    assert other_runs.status_code == 200
    assert other_runs.json()["total"] == 0

    bench_resp = await auth_client_a.get("/api/v1/evaluations/benchmarks")
    assert bench_resp.status_code == 200
    benchmarks = bench_resp.json()["benchmarks"]
    assert len(benchmarks) >= 1
    assert benchmarks[0]["dataset_name"] == "phase9_ui_eval"
