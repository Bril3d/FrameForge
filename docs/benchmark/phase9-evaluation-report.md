# FrameForge Phase 9 Evaluation Report — phase9_ui_eval

## Dataset & Experiment Metadata
- **Dataset**: `phase9_ui_eval` (version `1.0.0`)
- **Evaluated Split**: `test` (`N = 3`)
- **Cross-Split Leakage Check**: `PASS`
- **Generated At (UTC)**: `2026-12-05T16:11:15.359244+00:00`
- **Baseline MLflow Run ID**: `d9dad6f2a8d44cc0956a74a730c0fa98`
- **Enhanced MLflow Run ID**: `a63e5331fa6e430a88298bdd8a94cd3e`
- **Environment**: Python `3.12.10` on `Windows-11-10.0.26100-SP0`

## Baseline vs Enhanced Comparison

| Metric | Contour Baseline | Enhanced CV + OCR + DesignSpec | Delta (Enhanced - Baseline) |
| --- | ---: | ---: | ---: |
| OCR CER (lower is better) | 1.0000 | 0.0000 | -1.0000 |
| OCR WER (lower is better) | 1.0000 | 0.0000 | -1.0000 |
| UI Region Precision (@0.5 IoU) | 0.2911 | 0.2911 | +0.0000 |
| UI Region Recall (@0.5 IoU) | 1.0000 | 1.0000 | +0.0000 |
| UI Region F1 (@0.5 IoU) | 0.4506 | 0.4506 | +0.0000 |
| Mean Best IoU | 0.9711 | 0.9711 | +0.0000 |
| DesignSpec Schema-Valid Rate | 1.0000 | 1.0000 | +0.0000 |
| Template Render / Build Rate | 1.0000 | 1.0000 | +0.0000 |
| Visual Similarity (SSIM) | 0.8324 | 0.8159 | -0.0165 |
| Accessibility Check Pass Rate | 1.0000 | 1.0000 | +0.0000 |
| Mean End-to-End Latency (ms) | 704.4 | 11623.5 | +10919.0 |
| P95 Latency (ms) | 829.1 | 17469.2 | +16640.1 |
| Estimated Cost per Run (USD) | $0.000000 | $0.000000 | $+0.000000 |

## Pipeline Configuration
- **Baseline**: OCR=`none`, Detector=`heuristic_cv_ocr`, LLM=`none`
- **Enhanced**: OCR=`paddleocr`, Detector=`heuristic_cv_ocr`, LLM=`fake` (`fake-designspec-v1`)
- **Visual Similarity Method**: `SSIM (skimage)` (`spec_layout_wireframe_proxy`)

## Known Limitations
- **Synthetic benchmark fixture**: Results reflect controlled synthetic UI renders; they must not be presented as general in-the-wild accuracy across arbitrary external screenshots.
- **Visual similarity source**: In offline evaluation mode without a running headless Vite/Chromium container per sample, SSIM compares target screenshots against a deterministic DesignSpec wireframe proxy rather than compiled browser pixels.
- **Region detector**: Uses OpenCV contour + OCR spatial clustering (`HeuristicGeometryDetector`) rather than a fine-tuned UI YOLO model; generic COCO weights are intentionally disabled.
- **Static accessibility evaluation**: Checks HTML landmarks, language, viewport metadata, and component alt/label contracts deterministically; full WCAG contrast and keyboard tab-order audits require live Playwright browser checks.
