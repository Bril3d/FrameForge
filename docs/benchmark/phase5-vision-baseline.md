# Phase 5 Vision Engine Baseline Benchmark Report

- **Dataset**: `phase5_ui_baseline` (`N = 6` Chromium-rendered synthetic HTML/CSS reference captures: five `1280×720` desktop layouts and one `390×844` mobile layout, MIT project-owned; see [SOURCES_AND_LICENSES.md](../../evals/datasets/phase5_ui_baseline/SOURCES_AND_LICENSES.md)).
- **Harness**: [run_phase5_benchmark.py](../../evals/run_phase5_benchmark.py), raw output recorded in [phase5-baseline.json](../../evals/results/phase5-baseline.json).
- **Runtime & Package Versions**:
  - Python `3.12.10` (CPU inference, `enable_mkldnn=False`)
  - `pillow` `13.0.0`
  - `opencv-python-headless` `5.1.0.95`
  - `paddleocr` `3.8.0` (`PP-OCRv6_en`, `PP-OCRv6_medium_det` + `PP-OCRv6_medium_rec`)
  - `paddlepaddle` `3.3.1`
  - `heuristic_cv_ocr` `0.1.0` (`ocr_geometry_heuristic_v1`)

## Summary Comparison (`N = 6`)

| Metric | Baseline A (`contour_only_no_ocr`) | Baseline B (`paddleocr_ppocrv6_cv_heuristic`) |
| --- | ---: | ---: |
| Mean OCR CER (lower is better) | `1.0000` | `0.0714` |
| Region Recall @ IoU ≥ 0.50 | `0.8710` | `0.8710` |
| Region Precision @ IoU ≥ 0.50 | `0.4909` | `0.4426` |
| Mean Best IoU | `0.8277` | `0.8316` |
| Semantic Role Accuracy (matched regions) | `0.1481` | `0.6667` |
| Latency Mean / p50 / Max (ms) | `39.2` / `42.8` / `46.4` | `16,076.6` / `15,185.4` / `21,744.4` |

*(Cold PaddleOCR model load/warmup measured separately: `28,165.6 ms`.)*

## Per-Sample Measurements (Baseline B: `paddleocr_ppocrv6_cv_heuristic`)

| Sample | OCR Blocks | Mean CER | GT Regions | Pred Regions | Hits (IoU≥0.5) | Mean Best IoU | Duration (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `01_landing_desktop` | 11 | `0.0829` | 8 | 19 | 5 | `0.5708` | `21,744.4` |
| `02_auth_signin_desktop` | 7 | `0.0063` | 4 | 5 | 4 | `0.9599` | `13,900.7` |
| `03_dashboard_metrics_desktop` | 15 | `0.1023` | 6 | 11 | 5 | `0.8131` | `16,397.1` |
| `04_pricing_cards_desktop` | 11 | `0.2371` | 4 | 11 | 4 | `0.9670` | `21,554.0` |
| `05_settings_form_desktop` | 7 | `0.0000` | 4 | 8 | 4 | `0.9591` | `13,973.7` |
| `06_checkout_mobile` | 8 | `0.0000` | 5 | 7 | 5 | `0.9582` | `8,889.9` |

## Findings & Known Limitations

1. **OCR + Geometry vs Contour-Only**: Adding PaddleOCR (`PP-OCRv6_en`) cuts text error rate from `1.00` to `0.0714` CER and lifts heuristic semantic role accuracy on matched regions from `0.1481` to `0.6667`.
2. **Reading-order splits in multi-column cards**: In `04_pricing_cards_desktop`, global row clustering interleaves left/right card paragraphs at similar vertical coordinates (`CER = 0.2371`), indicating future layout inference should group text inside container columns before ordering lines.
3. **Borderless sections & over-segmentation**: Pure OpenCV contours miss borderless wrappers (e.g., `Hero` in `01_landing_desktop`) while splitting inner text/icon elements (`precision = 0.4426`).
4. **Heuristic role ceiling & latency**: Heuristic rules misclassify subtle widgets (`Input` vs `Button` vs `Card`, `66.67%` accuracy) and `PP-OCRv6` medium models with `enable_mkldnn=False` take ~`9–22 s` per CPU pass (justifying background worker execution and future mobile OCR + custom UI YOLO benchmarking).
