from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "services" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.evals.runner import EvaluationSuiteRunner, render_benchmark_markdown_report
from app.evals.tracker import MLflowExperimentTracker


async def _main() -> int:
    parser = argparse.ArgumentParser(
        description="Run reproducible FrameForge Phase 9 benchmark evaluation with MLflow tracking."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=REPO_ROOT / "evals" / "datasets" / "phase9_ui_eval" / "manifest.json",
        help="Path to dataset manifest.json",
    )
    parser.add_argument(
        "--split",
        choices=("train", "validation", "test"),
        default="test",
        help="Dataset split to evaluate",
    )
    parser.add_argument(
        "--ocr-mode",
        choices=("auto", "paddleocr", "stub"),
        default="paddleocr",
        help="OCR provider mode for enhanced pipeline",
    )
    parser.add_argument(
        "--llm-mode",
        choices=("fake", "gemini"),
        default="fake",
        help="DesignSpec provider mode for enhanced pipeline",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "evals" / "results",
        help="Directory to write comparison JSON and summary artifacts",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=REPO_ROOT / "docs" / "benchmark" / "phase9-evaluation-report.md",
        help="Markdown report output file path",
    )
    parser.add_argument(
        "--tracking-uri",
        type=str,
        default=None,
        help="Optional MLflow tracking URI (defaults to local .tmp/mlflow/mlflow.db)",
    )
    args = parser.parse_args()

    split: Literal["train", "validation", "test"] = args.split
    ocr_mode: Literal["auto", "paddleocr", "stub"] = args.ocr_mode
    llm_mode: Literal["fake", "gemini"] = args.llm_mode

    tracker = MLflowExperimentTracker(tracking_uri=args.tracking_uri)
    runner = EvaluationSuiteRunner(tracker=tracker)
    comparison = await runner.run_comparison(
        manifest_path=args.manifest,
        split=split,
        ocr_mode=ocr_mode,
        llm_mode=llm_mode,
        output_dir=args.output_dir,
    )

    report_md = render_benchmark_markdown_report(comparison)
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(report_md, encoding="utf-8")

    print(
        f"Completed Phase 9 eval on {comparison.dataset_name} "
        f"({comparison.split}, N={comparison.enhanced.sample_count})\n"
        f"  Baseline MLflow run : {comparison.baseline.mlflow_run_id}\n"
        f"  Enhanced MLflow run : {comparison.enhanced.mlflow_run_id}\n"
        f"  OCR CER (Base -> Enh): {comparison.baseline.mean_cer:.4f}"
        f" -> {comparison.enhanced.mean_cer:.4f}\n"
        f"  Region F1 (@0.5 IoU) : {comparison.baseline.region_f1:.4f}"
        f" -> {comparison.enhanced.region_f1:.4f}\n"
        f"  DesignSpec Valid Rate: {comparison.enhanced.design_spec_valid_rate:.4f}\n"
        f"  Report written to    : {args.report_out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
