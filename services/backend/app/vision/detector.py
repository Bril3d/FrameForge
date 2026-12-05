from pathlib import Path

from app.core.config import Settings
from app.vision.cv_utils import clamp01, detect_contour_regions
from app.vision.interfaces import OrderedOCRBlock, RawRegionObservation, RegionDetectorPort


def _ocr_inside_region(
    ocr_box: tuple[float, float, float, float],
    reg_box: tuple[float, float, float, float],
) -> bool:
    ox, oy, ow, oh = ocr_box
    rx, ry, rw, rh = reg_box
    cx = ox + ow / 2.0
    cy = oy + oh / 2.0
    return rx - 0.005 <= cx <= rx + rw + 0.005 and ry - 0.005 <= cy <= ry + rh + 0.005


class HeuristicGeometryDetector:
    """OpenCV contour + OCR-cluster baseline detector (no generic COCO YOLO weights)."""

    detector_name = "heuristic_cv_ocr"
    model_version = "0.1.0"

    def detect(
        self,
        image_path: Path,
        ocr_blocks: list[OrderedOCRBlock],
        *,
        width: int,
        height: int,
    ) -> list[RawRegionObservation]:
        """Combine visual contour extraction with uncovered OCR spatial clusters."""
        contours = detect_contour_regions(image_path, width=width, height=height)

        covered_ocr_ids: set[str] = set()
        enriched: list[RawRegionObservation] = []

        # Link OCR spans to enclosing contours (smaller contours claim coverage)
        for region in contours:
            contained = [blk.id for blk in ocr_blocks if _ocr_inside_region(blk.bbox, region.bbox)]
            if region.area_ratio < 0.45:
                covered_ocr_ids.update(contained)
            enriched.append(
                RawRegionObservation(
                    id=region.id,
                    geometry_type=region.geometry_type,
                    bbox=region.bbox,
                    area_ratio=region.area_ratio,
                    aspect_ratio=region.aspect_ratio,
                    confidence=region.confidence,
                    contained_ocr_ids=contained,
                    mean_luminance=region.mean_luminance,
                    edge_density=region.edge_density,
                    has_border=region.has_border,
                    provenance=region.provenance,
                )
            )

        # Group uncovered OCR blocks into spatial text_cluster regions
        uncovered = [blk for blk in ocr_blocks if blk.id not in covered_ocr_ids]
        clusters: list[list[OrderedOCRBlock]] = []
        for blk in uncovered:
            bx, by, bw, bh = blk.bbox
            placed = False
            for cluster in clusters:
                last = cluster[-1]
                lx, ly, lw, lh = last.bbox
                same_band = abs(by - ly) <= max(0.035, bh * 1.8)
                x_close = abs(bx - (lx + lw)) <= 0.12 or abs(bx - lx) <= 0.08
                if same_band and x_close:
                    cluster.append(blk)
                    placed = True
                    break
            if not placed:
                clusters.append([blk])

        next_idx = len(enriched) + 1
        for cluster in clusters:
            xs1 = [b.bbox[0] for b in cluster]
            ys1 = [b.bbox[1] for b in cluster]
            xs2 = [b.bbox[0] + b.bbox[2] for b in cluster]
            ys2 = [b.bbox[1] + b.bbox[3] for b in cluster]
            x1, y1, x2, y2 = min(xs1), min(ys1), max(xs2), max(ys2)
            w_norm = clamp01(x2 - x1)
            h_norm = clamp01(y2 - y1)
            if w_norm <= 0.0 or h_norm <= 0.0:
                continue

            mean_conf = sum(b.confidence for b in cluster) / len(cluster)
            enriched.append(
                RawRegionObservation(
                    id=f"reg-{next_idx}",
                    geometry_type="text_cluster",
                    bbox=(round(x1, 6), round(y1, 6), round(w_norm, 6), round(h_norm, 6)),
                    area_ratio=round(clamp01(w_norm * h_norm), 6),
                    aspect_ratio=round(w_norm / max(0.001, h_norm), 4),
                    confidence=round(min(0.9, 0.55 + 0.35 * mean_conf), 4),
                    contained_ocr_ids=[b.id for b in cluster],
                    mean_luminance=240.0,
                    edge_density=0.05,
                    has_border=False,
                    provenance={
                        "detector": self.detector_name,
                        "method": "ocr_spatial_cluster",
                        "ocr_count": len(cluster),
                    },
                )
            )
            next_idx += 1

        enriched.sort(key=lambda r: (round(r.bbox[1], 3), round(r.bbox[0], 3)))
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
            for idx, item in enumerate(enriched, start=1)
        ]


class CustomYOLOUIDetectorStub:
    """Explicit placeholder for a future custom-trained UI YOLO detector.

    Generic COCO-80 YOLO weights are intentionally excluded because COCO categories
    (person, chair, bottle, etc.) do not detect UI primitives like buttons, inputs,
    navbars, or cards.
    """

    detector_name = "custom_yolo_ui"
    model_version = "untrained-stub"

    def __init__(self, checkpoint_path: Path | None = None) -> None:
        self.checkpoint_path = checkpoint_path

    def detect(
        self,
        image_path: Path,
        ocr_blocks: list[OrderedOCRBlock],
        *,
        width: int,
        height: int,
    ) -> list[RawRegionObservation]:
        _ = (image_path, ocr_blocks, width, height)
        raise NotImplementedError(
            "Custom UI-specific YOLO weights are not trained or loaded yet. "
            "Pretrained COCO weights are disallowed for UI detection; see "
            "docs/vision-yolo-dataset-plan.md and use heuristic_cv_ocr."
        )


def get_region_detector(settings: Settings) -> RegionDetectorPort:
    """Resolve configured RegionDetectorPort implementation."""
    if settings.vision_detector_provider == "custom_yolo":
        ckpt = (
            Path(settings.vision_yolo_checkpoint_path)
            if settings.vision_yolo_checkpoint_path
            else None
        )
        return CustomYOLOUIDetectorStub(checkpoint_path=ckpt)
    return HeuristicGeometryDetector()
