# FrameForge Evaluation Report Template (Phase 9)

> Copy or generate via `uv run --project services/backend python evals/run_phase9_eval.py`.

## Dataset & Experiment Metadata
- **Dataset**: `<dataset_name>` (version `<dataset_version>`)
- **Evaluated Split**: `<train|validation|test>` (`N = <sample_count>`)
- **Cross-Split Leakage Check**: `<PASS|FAIL>`
- **Generated At (UTC)**: `<iso_timestamp>`
- **Baseline MLflow Run ID**: `<mlflow_run_id>`
- **Enhanced MLflow Run ID**: `<mlflow_run_id>`
- **Environment**: Python `<version>` on `<os_platform>`

## Baseline vs Enhanced Comparison

| Metric | Contour Baseline | Enhanced CV + OCR + DesignSpec | Delta (Enhanced - Baseline) |
| --- | ---: | ---: | ---: |
| OCR CER (lower is better) | | | |
| OCR WER (lower is better) | | | |
| UI Region Precision (@0.5 IoU) | | | |
| UI Region Recall (@0.5 IoU) | | | |
| UI Region F1 (@0.5 IoU) | | | |
| Mean Best IoU | | | |
| DesignSpec Schema-Valid Rate | | | |
| Template Render / Build Rate | | | |
| Visual Similarity (SSIM) | | | |
| Accessibility Check Pass Rate | | | |
| Mean End-to-End Latency (ms) | | | |
| P95 Latency (ms) | | | |
| Estimated Cost per Run (USD) | | | |

## Known Limitations
- Document sample size (`N`), synthetic vs real-world source domain, visual comparison method (wireframe proxy vs headless browser pixel screenshot), detector assumptions, and offline provider settings explicitly.
