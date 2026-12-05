# Custom UI-Specific YOLO Detector & Dataset Plan

> **Why generic pretrained YOLO/COCO weights are rejected**: Pretrained COCO-80 checkpoints detect physical-world categories (`person`, `bicycle`, `chair`, `laptop`) and have zero training signal for web/mobile UI components (`Navbar`, `Hero`, `Card`, `Button`, `Input`, `Badge`, `Divider`, `Footer`). Using COCO weights in production would generate misleading labels or silently miss UI widgets.

## 1. Target UI Widget Taxonomy (MVP Scope)

Aligned with the allowlisted FrameForge component catalog (`GEMINI.md` §3):

1. `Navbar`
2. `Hero`
3. `Section`
4. `Card`
5. `Button`
6. `Input`
7. `Badge`
8. `Divider`
9. `Image`
10. `Text`
11. `Footer`

## 2. Dataset Sources & Licensing Policy

- **Prohibited**: Unlicensed scraping of proprietary design sites/apps, private user screenshots uploaded by FrameForge users without explicit consent, or datasets lacking clear redistribution/training terms.
- **Permitted**:
  1. Synthetic HTML/Tailwind reference renders across responsive breakpoints (`1280×720`, `1440×900`, `390×844`) with automated exact DOM bounding-box export (`build_dataset.mjs` pattern, MIT project-owned).
  2. Publicly licensed open-source UI datasets (e.g., MIT / Apache-2.0 / CC-BY verified subsets only) audited for annotation quality and license compatibility before ingestion.
  3. Clean, human-verified internal QA reference screens created specifically for FrameForge.

## 3. Annotation & Dataset Split Standard

- **Format**: Normalized `(class_id, x_center, y_center, width, height)` in `0..1` YOLO format paired with COCO JSON master manifests versioned with **DVC**.
- **Anti-leakage split rule**: Split by **template/app origin (`group_id`)**, never by individual screenshot/crop, across `70% train / 15% val / 15% test`. Desktop and mobile views of the same screen must remain in the same split.
- **Scale target before Phase 6+ fine-tuning**:
  - Stage 1 synthetic bootstrap: `>= 1,500` labeled screens (`~15,000+` component boxes).
  - Stage 2 real open-license audit set: `>= 300` human-reviewed real web UI screenshots (`val`/`test` evaluation gold set).

## 4. Acceptance Criteria to Replace `heuristic_cv_ocr`

A custom YOLO model exported behind `RegionDetectorPort` (`app/vision/detector.py`) promotes from shadow/experimental mode to default only when benchmarked on the held-out `test` split against `paddleocr_ppocrv6_cv_heuristic` showing:

- `mAP@0.5 >= 0.70` overall and recall `>= 0.75` on interactive controls (`Button`, `Input`).
- `mAP@0.5:0.95 >= 0.45` across all 11 taxonomy classes.
- CPU inference latency `<= 400 ms` per normalized `1280×720` screenshot on target Hetzner 4-vCPU VM (PyTorch baseline vs ONNX Runtime INT8/FP32 measured).
- Experiment parameters, dataset SHA-256/DVC rev, confusion matrices, and latencies logged in **MLflow**.
