import os
import statistics
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.vision.cv_utils import clamp01, load_bgr_image, normalize_bbox
from app.vision.interfaces import OCRProviderPort, OrderedOCRBlock, RawOCRObservation


def sort_ocr_reading_order(observations: Sequence[RawOCRObservation]) -> list[OrderedOCRBlock]:
    """Assign deterministic reading order (top-to-bottom bands, left-to-right within band)."""
    if not observations:
        return []

    heights = [max(0.005, item.bbox[3]) for item in observations]
    median_h = statistics.median(heights) if heights else 0.02
    row_tolerance = max(0.015, median_h * 0.55)

    # Sort initially by vertical center, then cluster into rows
    sorted_by_y = sorted(
        observations,
        key=lambda item: (item.bbox[1] + item.bbox[3] / 2.0, item.bbox[0]),
    )

    rows: list[list[RawOCRObservation]] = []
    row_centers: list[float] = []
    for obs in sorted_by_y:
        yc = obs.bbox[1] + obs.bbox[3] / 2.0
        if not rows or abs(yc - row_centers[-1]) > row_tolerance:
            rows.append([obs])
            row_centers.append(yc)
        else:
            rows[-1].append(obs)
            # Keep running average vertical center of current visual row
            row_centers[-1] = sum(o.bbox[1] + o.bbox[3] / 2.0 for o in rows[-1]) / len(rows[-1])

    ordered: list[OrderedOCRBlock] = []
    counter = 1
    for row in rows:
        row.sort(key=lambda item: (item.bbox[0], item.bbox[1]))
        for obs in row:
            ordered.append(
                OrderedOCRBlock(
                    id=f"ocr-{counter}",
                    text=obs.text,
                    confidence=round(clamp01(obs.confidence), 4),
                    reading_order=counter,
                    bbox=obs.bbox,
                    polygon_normalized=obs.polygon_normalized,
                    provenance=obs.provenance,
                )
            )
            counter += 1
    return ordered


class PaddleOCRAdapter:
    """OCRProviderPort adapter wrapping PaddleOCR 3.x CPU inference."""

    provider_name = "paddleocr"

    def __init__(self, *, lang: str = "en", ocr_version: str = "PP-OCRv6") -> None:
        self._lang = lang
        self._ocr_version = ocr_version
        self.model_version = f"{ocr_version}_{lang}"
        self._engine: Any = None
        self._lock = threading.Lock()

    def _get_engine(self) -> Any:
        if self._engine is None:
            with self._lock:
                if self._engine is None:
                    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
                    from paddleocr import PaddleOCR

                    self._engine = PaddleOCR(
                        lang=self._lang,
                        ocr_version=self._ocr_version,
                        use_doc_orientation_classify=False,
                        use_doc_unwarping=False,
                        use_textline_orientation=False,
                        enable_mkldnn=False,
                    )
        return self._engine

    @staticmethod
    def parse_predict_results(
        results: Iterable[Any],
        *,
        width: int,
        height: int,
        model_version: str,
    ) -> list[RawOCRObservation]:
        """Parse PaddleOCR 3.x `predict()` payloads into normalized RawOCRObservation items."""
        observations: list[RawOCRObservation] = []
        for page in results:
            if not isinstance(page, dict) and not hasattr(page, "__getitem__"):
                continue
            texts = list(page["rec_texts"]) if "rec_texts" in page else []
            scores = list(page["rec_scores"]) if "rec_scores" in page else []
            polys = list(page["rec_polys"]) if "rec_polys" in page else []

            for text, score, poly in zip(texts, scores, polys, strict=False):
                clean_text = str(text).strip()
                if not clean_text:
                    continue
                points = poly.tolist() if hasattr(poly, "tolist") else list(poly)
                if not points:
                    continue

                xs = [float(pt[0]) for pt in points]
                ys = [float(pt[1]) for pt in points]
                norm_box = normalize_bbox(
                    min(xs),
                    min(ys),
                    max(xs),
                    max(ys),
                    width=width,
                    height=height,
                )
                norm_poly = [
                    [
                        round(clamp01(float(pt[0]) / width), 6),
                        round(clamp01(float(pt[1]) / height), 6),
                    ]
                    for pt in points
                ]
                observations.append(
                    RawOCRObservation(
                        text=clean_text,
                        confidence=round(clamp01(float(score)), 4),
                        bbox=norm_box,
                        polygon_normalized=norm_poly,
                        provenance={
                            "source": "paddleocr",
                            "model_version": model_version,
                            "raw_box_px": [
                                [round(float(pt[0]), 1), round(float(pt[1]), 1)] for pt in points
                            ],
                        },
                    )
                )
        return observations

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]:
        """Run PaddleOCR CPU inference on normalized raster image and return normalized boxes."""
        img = load_bgr_image(image_path)
        actual_h, actual_w = img.shape[:2]
        img_w = width or actual_w
        img_h = height or actual_h

        engine = self._get_engine()
        results = list(engine.predict(img))
        return self.parse_predict_results(
            results,
            width=img_w,
            height=img_h,
            model_version=self.model_version,
        )


def get_ocr_provider(settings: Settings) -> OCRProviderPort:
    """Resolve configured OCRProviderPort implementation."""
    return PaddleOCRAdapter(lang=settings.ocr_lang, ocr_version=settings.ocr_model_version)
