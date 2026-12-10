from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity

from app.domain.design_spec import DesignSpec
from app.vision.cv_utils import compute_iou


def _levenshtein(seq_a: Sequence[str], seq_b: Sequence[str]) -> int:
    """Compute exact Levenshtein edit distance between two character or token sequences."""
    len_a = len(seq_a)
    len_b = len(seq_b)
    if len_a == 0:
        return len_b
    if len_b == 0:
        return len_a

    prev = list(range(len_b + 1))
    for i, item_a in enumerate(seq_a, start=1):
        curr = [i]
        for j, item_b in enumerate(seq_b, start=1):
            cost = 0 if item_a == item_b else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _normalize_whitespace(value: str) -> str:
    return " ".join(value.split())


def compute_cer(reference: str, hypothesis: str) -> float:
    """Compute Character Error Rate (edit_distance / ref_chars)."""
    ref = _normalize_whitespace(reference)
    hyp = _normalize_whitespace(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return _levenshtein(ref, hyp) / len(ref)


def compute_wer(reference: str, hypothesis: str) -> float:
    """Compute Word Error Rate (word_edit_distance / ref_words)."""
    ref_words = _normalize_whitespace(reference).split()
    hyp_words = _normalize_whitespace(hypothesis).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return _levenshtein(ref_words, hyp_words) / len(ref_words)


@dataclass(frozen=True)
class RegionDetectionMetrics:
    """Precision/recall/F1 and localization IoU summary for predicted regions."""

    precision: float
    recall: float
    f1: float
    mean_best_iou: float
    semantic_role_accuracy: float
    gt_count: int
    pred_count: int
    matched_count: int


def compute_region_detection_metrics(
    gt_boxes: Sequence[tuple[float, float, float, float]],
    pred_boxes: Sequence[tuple[float, float, float, float]],
    *,
    iou_threshold: float = 0.5,
    gt_roles: Sequence[str] | None = None,
    pred_roles: Sequence[str] | None = None,
) -> RegionDetectionMetrics:
    """Evaluate UI region localization using greedy 1-to-1 IoU matching."""
    gt_count = len(gt_boxes)
    pred_count = len(pred_boxes)

    if gt_count == 0 and pred_count == 0:
        return RegionDetectionMetrics(
            precision=1.0,
            recall=1.0,
            f1=1.0,
            mean_best_iou=1.0,
            semantic_role_accuracy=1.0,
            gt_count=0,
            pred_count=0,
            matched_count=0,
        )

    best_ious: list[float] = []
    candidate_pairs: list[tuple[float, int, int]] = []
    for gt_idx, gt_box in enumerate(gt_boxes):
        best_for_gt = 0.0
        for pred_idx, pred_box in enumerate(pred_boxes):
            iou = compute_iou(gt_box, pred_box)
            if iou > best_for_gt:
                best_for_gt = iou
            if iou >= iou_threshold:
                candidate_pairs.append((iou, gt_idx, pred_idx))
        best_ious.append(best_for_gt)

    candidate_pairs.sort(key=lambda item: item[0], reverse=True)
    matched_gt: set[int] = set()
    matched_pred: set[int] = set()
    matched_pairs: list[tuple[int, int]] = []
    for _, gt_idx, pred_idx in candidate_pairs:
        if gt_idx in matched_gt or pred_idx in matched_pred:
            continue
        matched_gt.add(gt_idx)
        matched_pred.add(pred_idx)
        matched_pairs.append((gt_idx, pred_idx))

    matched_count = len(matched_pairs)
    precision = matched_count / pred_count if pred_count > 0 else 0.0
    recall = matched_count / gt_count if gt_count > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    mean_best_iou = (sum(best_ious) / len(best_ious)) if best_ious else 0.0

    role_acc = 0.0
    if matched_pairs and gt_roles is not None and pred_roles is not None:
        role_matches = sum(
            1
            for gt_idx, pred_idx in matched_pairs
            if gt_idx < len(gt_roles)
            and pred_idx < len(pred_roles)
            and gt_roles[gt_idx].lower() == pred_roles[pred_idx].lower()
        )
        role_acc = role_matches / len(matched_pairs)

    return RegionDetectionMetrics(
        precision=precision,
        recall=recall,
        f1=f1,
        mean_best_iou=mean_best_iou,
        semantic_role_accuracy=role_acc,
        gt_count=gt_count,
        pred_count=pred_count,
        matched_count=matched_count,
    )


def compute_ssim(image_a_path: Path, image_b_path: Path) -> float:
    """Compute Structural Similarity Index (SSIM) between two raster screenshots.

    Limitation: SSIM compares pixel-level luminance, contrast, and structure on resized RGB
    canvases. It penalizes minor spatial shifts even when layout semantics are preserved.
    """
    with Image.open(image_a_path) as img_a, Image.open(image_b_path) as img_b:
        rgb_a = img_a.convert("RGB")
        rgb_b = img_b.convert("RGB")
        if rgb_b.size != rgb_a.size:
            rgb_b = rgb_b.resize(rgb_a.size, Image.Resampling.BICUBIC)
        arr_a = np.asarray(rgb_a, dtype=np.uint8)
        arr_b = np.asarray(rgb_b, dtype=np.uint8)

    min_dim = min(arr_a.shape[0], arr_a.shape[1])
    win_size = 7 if min_dim >= 7 else (min_dim if min_dim % 2 == 1 else max(3, min_dim - 1))
    score = structural_similarity(
        arr_a,
        arr_b,
        channel_axis=2,
        data_range=255,
        win_size=win_size,
    )
    return float(max(-1.0, min(1.0, score)))


@dataclass(frozen=True)
class A11yEvalResult:
    """Deterministic HTML and DesignSpec accessibility verification summary."""

    passed: bool
    checks_passed: int
    checks_total: int
    failures: list[str]


def _walk_spec_nodes(node: Any) -> list[Any]:
    nodes = [node]
    children = getattr(node, "children", None) or []
    for child in children:
        nodes.extend(_walk_spec_nodes(child))
    return nodes


def evaluate_html_accessibility(index_html: str, spec: DesignSpec) -> A11yEvalResult:
    """Run static accessibility invariants over generated HTML and DesignSpec components."""
    failures: list[str] = []
    checks_total = 0

    checks_total += 1
    lang_match = re.search(r'<html\b[^>]*\blang="([^"]+)"', index_html, flags=re.IGNORECASE)
    if not lang_match or not lang_match.group(1).strip():
        failures.append("missing_html_lang")

    checks_total += 1
    title_match = re.search(r"<title>(.*?)</title>", index_html, flags=re.IGNORECASE | re.DOTALL)
    if not title_match or not title_match.group(1).strip():
        failures.append("missing_document_title")

    checks_total += 1
    if 'name="viewport"' not in index_html:
        failures.append("missing_responsive_viewport_meta")

    checks_total += 1
    if 'id="root"' not in index_html:
        failures.append("missing_react_root_mount")

    all_nodes = _walk_spec_nodes(spec.root)

    checks_total += 1
    missing_alt = [
        getattr(node, "src", "image")
        for node in all_nodes
        if getattr(node, "type", None) == "Image" and not (getattr(node, "alt", "") or "").strip()
    ]
    if missing_alt:
        failures.append(f"image_missing_alt:{len(missing_alt)}")

    checks_total += 1
    missing_input_label = [
        getattr(node, "name", "input")
        for node in all_nodes
        if getattr(node, "type", None) == "Input" and not (getattr(node, "label", "") or "").strip()
    ]
    if missing_input_label:
        failures.append(f"input_missing_label:{len(missing_input_label)}")

    checks_total += 1
    missing_button_label = [
        idx
        for idx, node in enumerate(all_nodes)
        if getattr(node, "type", None) == "Button"
        and not (getattr(node, "label", "") or "").strip()
    ]
    if missing_button_label:
        failures.append(f"button_missing_label:{len(missing_button_label)}")

    checks_passed = checks_total - len(failures)
    return A11yEvalResult(
        passed=len(failures) == 0,
        checks_passed=checks_passed,
        checks_total=checks_total,
        failures=failures,
    )
