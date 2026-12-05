from pathlib import Path

import cv2
import numpy as np

from app.vision.interfaces import RawRegionObservation


def clamp01(value: float) -> float:
    """Clamp floating-point coordinate to normalized [0.0, 1.0] bounds."""
    return max(0.0, min(1.0, float(value)))


def normalize_bbox(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    width: int,
    height: int,
) -> tuple[float, float, float, float]:
    """Convert pixel corners (x1, y1, x2, y2) into normalized (x, y, w, h) within 0..1."""
    if width <= 0 or height <= 0:
        raise ValueError("Image dimensions must be positive for normalization.")
    nx1 = clamp01(min(x1, x2) / width)
    ny1 = clamp01(min(y1, y2) / height)
    nx2 = clamp01(max(x1, x2) / width)
    ny2 = clamp01(max(y1, y2) / height)
    return (
        round(nx1, 6),
        round(ny1, 6),
        round(max(0.0, nx2 - nx1), 6),
        round(max(0.0, ny2 - ny1), 6),
    )


def compute_iou(
    box_a: tuple[float, float, float, float],
    box_b: tuple[float, float, float, float],
) -> float:
    """Compute Intersection-over-Union for two normalized (x, y, w, h) boxes."""
    ax1, ay1, aw, ah = box_a
    bx1, by1, bw, bh = box_b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh

    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)
    inter_w = max(0.0, inter_x2 - inter_x1)
    inter_h = max(0.0, inter_y2 - inter_y1)
    inter_area = inter_w * inter_h
    if inter_area <= 0.0:
        return 0.0
    union_area = (aw * ah) + (bw * bh) - inter_area
    return inter_area / union_area if union_area > 0.0 else 0.0


def load_bgr_image(image_path: Path) -> np.ndarray:
    """Load raster image from disk using OpenCV and raise on decode failure."""
    img = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"OpenCV failed to decode image at {image_path.name}")
    return img


def measure_whitespace_ratio(image_path: Path) -> float:
    """Estimate background/flat-region ratio from local gradient smoothness."""
    img = load_bgr_image(image_path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 30, 100)
    dilated = cv2.dilate(edges, np.ones((7, 7), np.uint8), iterations=1)
    active_ratio = float(np.count_nonzero(dilated)) / float(dilated.size)
    return round(clamp01(1.0 - active_ratio), 4)


def detect_contour_regions(
    image_path: Path,
    *,
    width: int,
    height: int,
    max_regions: int = 80,
) -> list[RawRegionObservation]:
    """Detect rectangular UI container and control candidates via OpenCV edge contours."""
    img = load_bgr_image(image_path)
    actual_h, actual_w = img.shape[:2]
    img_w = width or actual_w
    img_h = height or actual_h

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 25, 90)
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    total_area = float(img_w * img_h)

    candidates: list[RawRegionObservation] = []
    seen_boxes: list[tuple[float, float, float, float]] = []

    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w <= 0 or h <= 0:
            continue

        area = float(w * h)
        area_ratio = area / total_area
        # Discard full-canvas outer border and tiny icon/glyph noise, keeping dividers
        is_divider = h <= 6 and w >= int(img_w * 0.35)
        if area_ratio > 0.94:
            continue
        if not is_divider and (w < 28 or h < 18 or area_ratio < 0.0005):
            continue

        rect_area = float(w * h)
        contour_area = float(cv2.contourArea(contour))
        rectangularity = contour_area / rect_area if rect_area > 0 else 0.0
        if not is_divider and rectangularity < 0.35:
            continue

        norm_box = normalize_bbox(x, y, x + w, y + h, width=img_w, height=img_h)
        if any(compute_iou(norm_box, prev) >= 0.82 for prev in seen_boxes):
            continue
        seen_boxes.append(norm_box)

        roi_gray = gray[y : y + h, x : x + w]
        roi_edges = edges[y : y + h, x : x + w]
        mean_lum = float(np.mean(roi_gray)) if roi_gray.size else 0.0
        edge_dens = float(np.count_nonzero(roi_edges)) / float(roi_edges.size or 1)

        border_strip = max(1, min(3, min(w, h) // 4))
        top_edge = float(np.mean(roi_edges[:border_strip, :] > 0))
        bot_edge = float(np.mean(roi_edges[-border_strip:, :] > 0))
        left_edge = float(np.mean(roi_edges[:, :border_strip] > 0))
        right_edge = float(np.mean(roi_edges[:, -border_strip:] > 0))
        has_border = is_divider or min(top_edge, bot_edge, left_edge, right_edge) >= 0.25

        conf = min(0.95, 0.45 + 0.35 * rectangularity + (0.15 if has_border else 0.0))
        candidates.append(
            RawRegionObservation(
                id=f"reg-{len(candidates) + 1}",
                geometry_type="contour_box",
                bbox=norm_box,
                area_ratio=round(clamp01(area_ratio), 6),
                aspect_ratio=round(float(w) / float(max(1, h)), 4),
                confidence=round(conf, 4),
                contained_ocr_ids=[],
                mean_luminance=round(mean_lum, 2),
                edge_density=round(clamp01(edge_dens), 4),
                has_border=has_border,
                provenance={
                    "detector": "heuristic_cv_ocr",
                    "method": "opencv_canny_contour",
                    "rectangularity": round(rectangularity, 4),
                },
            )
        )
        if len(candidates) >= max_regions:
            break

    # Sort deterministically top-to-bottom, left-to-right and re-number IDs
    candidates.sort(key=lambda item: (round(item.bbox[1], 3), round(item.bbox[0], 3)))
    return [
        RawRegionObservation(
            id=f"reg-{idx}",
            geometry_type=item.geometry_type,
            bbox=item.bbox,
            area_ratio=item.area_ratio,
            aspect_ratio=item.aspect_ratio,
            confidence=item.confidence,
            contained_ocr_ids=item.contained_ocr_ids,
            mean_luminance=item.mean_luminance,
            edge_density=item.edge_density,
            has_border=item.has_border,
            provenance=item.provenance,
        )
        for idx, item in enumerate(candidates, start=1)
    ]
