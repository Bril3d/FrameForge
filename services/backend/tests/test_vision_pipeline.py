from pathlib import Path

import cv2
import numpy as np
import pytest

from app.domain.analyses import VisionAnalysisBundle
from app.vision.cv_utils import detect_contour_regions, measure_whitespace_ratio
from app.vision.detector import CustomYOLOUIDetectorStub, HeuristicGeometryDetector
from app.vision.interfaces import RawOCRObservation
from app.vision.ocr import PaddleOCRAdapter, sort_ocr_reading_order
from app.vision.pipeline import VisionPipeline


class FakeOCRProvider:
    """Deterministic OCR provider double for fast unit tests."""

    provider_name = "fake_ocr"
    model_version = "fake-1.0"

    def __init__(self, observations: list[RawOCRObservation]) -> None:
        self._observations = observations

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]:
        _ = (image_path, width, height)
        return list(self._observations)


def _make_synthetic_ui_png(path: Path, width: int = 1280, height: int = 720) -> None:
    canvas = np.full((height, width, 3), 247, dtype=np.uint8)
    # Top navbar band
    cv2.rectangle(canvas, (0, 0), (width, 64), (255, 255, 255), thickness=-1)
    cv2.line(canvas, (0, 64), (width, 64), (210, 210, 210), thickness=2)
    # Compact button in hero area
    cv2.rectangle(canvas, (80, 240), (240, 288), (15, 82, 186), thickness=-1)
    # Two bordered feature cards
    cv2.rectangle(canvas, (80, 360), (600, 600), (255, 255, 255), thickness=-1)
    cv2.rectangle(canvas, (80, 360), (600, 600), (180, 180, 180), thickness=2)
    cv2.rectangle(canvas, (660, 360), (1180, 600), (255, 255, 255), thickness=-1)
    cv2.rectangle(canvas, (660, 360), (1180, 600), (180, 180, 180), thickness=2)
    # Footer bar
    cv2.rectangle(canvas, (0, 650), (width, height), (235, 235, 235), thickness=-1)
    cv2.imwrite(str(path), canvas)


def test_sort_ocr_reading_order_orders_rows_then_columns() -> None:
    unsorted = [
        RawOCRObservation(
            text="Right Header",
            confidence=0.95,
            bbox=(0.75, 0.03, 0.12, 0.03),
            polygon_normalized=[[0.75, 0.03], [0.87, 0.03], [0.87, 0.06], [0.75, 0.06]],
            provenance={"source": "test"},
        ),
        RawOCRObservation(
            text="Footer Copy",
            confidence=0.92,
            bbox=(0.4, 0.92, 0.2, 0.03),
            polygon_normalized=[[0.4, 0.92], [0.6, 0.92], [0.6, 0.95], [0.4, 0.95]],
            provenance={"source": "test"},
        ),
        RawOCRObservation(
            text="Brand",
            confidence=0.99,
            bbox=(0.04, 0.03, 0.08, 0.03),
            polygon_normalized=[[0.04, 0.03], [0.12, 0.03], [0.12, 0.06], [0.04, 0.06]],
            provenance={"source": "test"},
        ),
    ]

    ordered = sort_ocr_reading_order(unsorted)
    assert [item.text for item in ordered] == ["Brand", "Right Header", "Footer Copy"]
    assert [item.reading_order for item in ordered] == [1, 2, 3]


def test_cv_utils_extracts_normalized_contours_and_whitespace(tmp_path: Path) -> None:
    png_path = tmp_path / "ui.png"
    _make_synthetic_ui_png(png_path)

    contours = detect_contour_regions(png_path, width=1280, height=720)
    assert len(contours) >= 3
    for region in contours:
        x, y, w, h = region.bbox
        assert 0.0 <= x <= 1.0
        assert 0.0 <= y <= 1.0
        assert 0.0 < w <= 1.0
        assert 0.0 < h <= 1.0

    whitespace = measure_whitespace_ratio(png_path)
    assert 0.1 <= whitespace <= 0.99


def test_vision_pipeline_separates_observations_from_semantic_interpretations(
    tmp_path: Path,
) -> None:
    png_path = tmp_path / "ui_full.png"
    _make_synthetic_ui_png(png_path)

    fake_ocr = FakeOCRProvider(
        observations=[
            RawOCRObservation(
                text="Get started",
                confidence=0.98,
                bbox=(95 / 1280, 252 / 720, 120 / 1280, 24 / 720),
                polygon_normalized=[
                    [95 / 1280, 252 / 720],
                    [215 / 1280, 252 / 720],
                    [215 / 1280, 276 / 720],
                    [95 / 1280, 276 / 720],
                ],
                provenance={"source": "fake_ocr", "model_version": "fake-1.0"},
            ),
            RawOCRObservation(
                text="FrameForge",
                confidence=0.99,
                bbox=(40 / 1280, 20 / 720, 140 / 1280, 24 / 720),
                polygon_normalized=[
                    [40 / 1280, 20 / 720],
                    [180 / 1280, 20 / 720],
                    [180 / 1280, 44 / 720],
                    [40 / 1280, 44 / 720],
                ],
                provenance={"source": "fake_ocr", "model_version": "fake-1.0"},
            ),
            RawOCRObservation(
                text="Card One Title",
                confidence=0.96,
                bbox=(110 / 1280, 400 / 720, 160 / 1280, 24 / 720),
                polygon_normalized=[
                    [110 / 1280, 400 / 720],
                    [270 / 1280, 400 / 720],
                    [270 / 1280, 424 / 720],
                    [110 / 1280, 424 / 720],
                ],
                provenance={"source": "fake_ocr", "model_version": "fake-1.0"},
            ),
            RawOCRObservation(
                text="Card Two Title",
                confidence=0.96,
                bbox=(690 / 1280, 400 / 720, 160 / 1280, 24 / 720),
                polygon_normalized=[
                    [690 / 1280, 400 / 720],
                    [850 / 1280, 400 / 720],
                    [850 / 1280, 424 / 720],
                    [690 / 1280, 424 / 720],
                ],
                provenance={"source": "fake_ocr", "model_version": "fake-1.0"},
            ),
        ]
    )

    pipeline = VisionPipeline(
        ocr_provider=fake_ocr,
        region_detector=HeuristicGeometryDetector(),
    )
    bundle: VisionAnalysisBundle = pipeline.run(png_path, width=1280, height=720)

    # Observations preserve reading order & provenance
    assert bundle.ocr_output.block_count == 4
    assert bundle.ocr_output.blocks[0].text == "FrameForge"
    assert bundle.ocr_output.blocks[0].reading_order == 1
    assert bundle.ocr_output.blocks[0].provenance["source"] == "fake_ocr"

    # Raw detected regions hold geometry without semantic UI role claims
    assert len(bundle.detected_regions) >= 3
    for region in bundle.detected_regions:
        dumped = region.model_dump()
        assert "candidate_role" not in dumped
        assert region.geometry_type in {"contour_box", "text_cluster", "horizontal_band"}
        assert region.provenance["detector"] == "heuristic_cv_ocr"

    # Semantic interpretations live explicitly isolated in layout_observations
    sem = bundle.layout_observations.semantic_interpretations
    assert sem.is_learned_detector is False
    assert sem.interpretation_method == "ocr_geometry_heuristic_v1"
    roles = {cand.candidate_role for cand in sem.candidates}
    assert "Button" in roles or "Card" in roles or "Navbar" in roles
    assert bundle.runtime_versions.ocr_provider == "fake_ocr"
    assert bundle.runtime_versions.detector_provider == "heuristic_cv_ocr"
    assert bundle.runtime_versions.opencv
    assert bundle.runtime_versions.pillow


def test_paddleocr_adapter_parses_v3_dict_and_empty_results() -> None:
    empty = PaddleOCRAdapter.parse_predict_results(
        [], width=1000, height=500, model_version="PP-OCRv6_en"
    )
    assert empty == []

    sample = [
        {
            "rec_texts": ["Sign in", "   "],
            "rec_scores": [0.985, 0.12],
            "rec_polys": [
                np.array([[100, 50], [300, 50], [300, 100], [100, 100]]),
                np.array([[10, 10], [20, 10], [20, 20], [10, 20]]),
            ],
        }
    ]
    parsed = PaddleOCRAdapter.parse_predict_results(
        sample, width=1000, height=500, model_version="PP-OCRv6_en"
    )
    assert len(parsed) == 1
    assert parsed[0].text == "Sign in"
    assert parsed[0].confidence == pytest.approx(0.985)
    assert parsed[0].bbox == pytest.approx((0.1, 0.1, 0.2, 0.1))


def test_yolo_stub_refuses_pretrained_coco_for_ui_components(tmp_path: Path) -> None:
    stub = CustomYOLOUIDetectorStub(checkpoint_path=None)
    png_path = tmp_path / "empty.png"
    _make_synthetic_ui_png(png_path, width=320, height=240)

    with pytest.raises(NotImplementedError):
        stub.detect(png_path, ocr_blocks=[], width=320, height=240)
