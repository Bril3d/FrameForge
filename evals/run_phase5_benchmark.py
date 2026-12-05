import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "services" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.vision.cv_utils import compute_iou  # noqa: E402
from app.vision.detector import HeuristicGeometryDetector  # noqa: E402
from app.vision.interfaces import RawOCRObservation  # noqa: E402
from app.vision.ocr import PaddleOCRAdapter  # noqa: E402
from app.vision.pipeline import VisionPipeline  # noqa: E402


class EmptyOCRProvider:
    """Abstaining OCR provider used to isolate geometry-only baseline behavior."""

    provider_name = "none"
    model_version = "0.0"

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]:
        _ = (image_path, width, height)
        return []


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _normalize_text(text: str) -> str:
    return " ".join(text.lower().split())


def _evaluate_method(
    name: str,
    pipeline: VisionPipeline,
    samples: list[dict[str, Any]],
    dataset_dir: Path,
) -> dict[str, Any]:
    durations_ms: list[float] = []
    cer_scores: list[float] = []
    gt_region_best_ious: list[float] = []
    matched_gt_count = 0
    total_gt_regions = 0
    total_pred_regions = 0
    matched_pred_count = 0
    role_matches = 0
    role_eval_count = 0
    per_sample: list[dict[str, Any]] = []
    runtime_versions: dict[str, Any] = {}

    for sample in samples:
        img_path = dataset_dir / sample["image_path"]
        w = int(sample["width"])
        h = int(sample["height"])

        t0 = time.perf_counter()
        bundle = pipeline.run(img_path, width=w, height=h)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        durations_ms.append(elapsed_ms)
        runtime_versions = bundle.runtime_versions.model_dump()

        # OCR CER on concatenated reading-order text vs DOM ground truth
        gt_full = _normalize_text(" ".join(t["text"] for t in sample["ground_truth_texts"]))
        pred_full = _normalize_text(" ".join(b.text for b in bundle.ocr_output.blocks))
        cer = _levenshtein(gt_full, pred_full) / max(1, len(gt_full))
        cer_scores.append(cer)

        # Region detection IoU matching (1-to-1 greedy threshold >= 0.5)
        gt_regions = sample["ground_truth_regions"]
        pred_regions = bundle.detected_regions
        total_gt_regions += len(gt_regions)
        total_pred_regions += len(pred_regions)

        pred_boxes = [(r.bbox.x, r.bbox.y, r.bbox.w, r.bbox.h) for r in pred_regions]
        sem_by_reg = {
            c.region_id: c.candidate_role
            for c in bundle.layout_observations.semantic_interpretations.candidates
        }

        used_preds: set[int] = set()
        sample_ious: list[float] = []
        sample_hits = 0
        for gt in gt_regions:
            gb = gt["bbox"]
            gt_box = (float(gb["x"]), float(gb["y"]), float(gb["w"]), float(gb["h"]))
            best_iou = 0.0
            best_idx = -1
            for idx, pbox in enumerate(pred_boxes):
                iou = compute_iou(gt_box, pbox)
                if iou > best_iou:
                    best_iou = iou
                    best_idx = idx
            sample_ious.append(best_iou)
            gt_region_best_ious.append(best_iou)
            if best_iou >= 0.5 and best_idx >= 0 and best_idx not in used_preds:
                used_preds.add(best_idx)
                sample_hits += 1
                matched_gt_count += 1
                matched_pred_count += 1
                role_eval_count += 1
                if sem_by_reg.get(pred_regions[best_idx].id) == gt["role"]:
                    role_matches += 1

        per_sample.append(
            {
                "id": sample["id"],
                "duration_ms": round(elapsed_ms, 1),
                "ocr_blocks": bundle.ocr_output.block_count,
                "cer": round(cer, 4),
                "gt_regions": len(gt_regions),
                "pred_regions": len(pred_regions),
                "region_hits_iou50": sample_hits,
                "mean_best_iou": round(statistics.mean(sample_ious) if sample_ious else 0.0, 4),
            }
        )

    recall = matched_gt_count / max(1, total_gt_regions)
    precision = matched_pred_count / max(1, total_pred_regions)
    return {
        "method": name,
        "sample_count": len(samples),
        "runtime_versions": runtime_versions,
        "ocr_mean_cer": round(statistics.mean(cer_scores), 4),
        "region_recall_iou50": round(recall, 4),
        "region_precision_iou50": round(precision, 4),
        "region_mean_best_iou": round(statistics.mean(gt_region_best_ious), 4),
        "semantic_role_accuracy_on_matched": (
            round(role_matches / role_eval_count, 4) if role_eval_count else 0.0
        ),
        "latency_mean_ms": round(statistics.mean(durations_ms), 1),
        "latency_p50_ms": round(statistics.median(durations_ms), 1),
        "latency_max_ms": round(max(durations_ms), 1),
        "per_sample": per_sample,
    }


def main() -> None:
    dataset_dir = ROOT / "evals" / "datasets" / "phase5_ui_baseline"
    manifest_path = dataset_dir / "manifest.jsonl"
    samples = [
        json.loads(line)
        for line in manifest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    contour_only = VisionPipeline(
        ocr_provider=EmptyOCRProvider(),
        region_detector=HeuristicGeometryDetector(),
    )
    ocr_plus_cv = VisionPipeline(
        ocr_provider=PaddleOCRAdapter(lang="en", ocr_version="PP-OCRv6"),
        region_detector=HeuristicGeometryDetector(),
    )

    # Warm up PaddleOCR once outside steady-state sample timings, while recording warmup separately
    t_warm = time.perf_counter()
    ocr_plus_cv.run(
        dataset_dir / samples[0]["image_path"],
        width=int(samples[0]["width"]),
        height=int(samples[0]["height"]),
    )
    warmup_ms = round((time.perf_counter() - t_warm) * 1000.0, 1)

    baseline_a = _evaluate_method("contour_only_no_ocr", contour_only, samples, dataset_dir)
    baseline_b = _evaluate_method("paddleocr_ppocrv6_cv_heuristic", ocr_plus_cv, samples, dataset_dir)

    report = {
        "dataset": "phase5_ui_baseline",
        "sample_count": len(samples),
        "paddleocr_warmup_ms": warmup_ms,
        "results": [baseline_a, baseline_b],
    }

    out_path = ROOT / "evals" / "results" / "phase5-baseline.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
