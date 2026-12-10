import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from app.domain.design_spec import DesignSpec
from app.evals.dataset import (
    DatasetIntegrityError,
    DatasetLeakageError,
    load_and_validate_dataset,
)
from app.evals.metrics import (
    compute_cer,
    compute_region_detection_metrics,
    compute_ssim,
    compute_wer,
    evaluate_html_accessibility,
)
from app.generation.renderer import DeterministicReactRenderer


def _make_png(path: Path, color: tuple[int, int, int]) -> str:
    img = Image.new("RGB", (128, 96), color=color)
    img.save(path, format="PNG")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_dataset_manifest_enforces_checksums_and_split_leakage_controls(tmp_path: Path) -> None:
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    h1 = _make_png(images_dir / "train_1.png", (10, 20, 30))
    h2 = _make_png(images_dir / "val_1.png", (40, 50, 60))
    h3 = _make_png(images_dir / "test_1.png", (70, 80, 90))

    manifest_path = tmp_path / "manifest.json"
    base_manifest = {
        "dataset_name": "test_ui_eval",
        "dataset_version": "1.0.0",
        "license": "MIT",
        "source": "Synthetic unit fixture",
        "samples": [
            {
                "id": "tr-1",
                "split": "train",
                "image_path": "images/train_1.png",
                "sha256": h1,
                "width": 128,
                "height": 96,
                "license": "MIT",
                "source": "Synthetic",
                "ground_truth_texts": [
                    {"order": 1, "text": "Hello", "bbox": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}}
                ],
                "ground_truth_regions": [
                    {"id": "gt-1", "role": "Card", "bbox": {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}}
                ],
                "expected_components": ["Page", "Card"],
            },
            {
                "id": "va-1",
                "split": "validation",
                "image_path": "images/val_1.png",
                "sha256": h2,
                "width": 128,
                "height": 96,
                "license": "MIT",
                "source": "Synthetic",
                "ground_truth_texts": [],
                "ground_truth_regions": [],
                "expected_components": ["Page"],
            },
            {
                "id": "te-1",
                "split": "test",
                "image_path": "images/test_1.png",
                "sha256": h3,
                "width": 128,
                "height": 96,
                "license": "MIT",
                "source": "Synthetic",
                "ground_truth_texts": [],
                "ground_truth_regions": [],
                "expected_components": ["Page"],
            },
        ],
    }
    manifest_path.write_text(json.dumps(base_manifest), encoding="utf-8")

    manifest = load_and_validate_dataset(manifest_path)
    assert len(manifest.samples_for_split("test")) == 1

    # Duplicate image hash across train & test splits MUST trigger DatasetLeakageError
    leaky = json.loads(json.dumps(base_manifest))
    leaky["samples"][2]["image_path"] = "images/train_1.png"
    leaky["samples"][2]["sha256"] = h1
    manifest_path.write_text(json.dumps(leaky), encoding="utf-8")
    with pytest.raises(DatasetLeakageError):
        load_and_validate_dataset(manifest_path)

    # Corrupted SHA-256 on disk MUST trigger DatasetIntegrityError
    bad_hash = json.loads(json.dumps(base_manifest))
    bad_hash["samples"][0]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(bad_hash), encoding="utf-8")
    with pytest.raises(DatasetIntegrityError):
        load_and_validate_dataset(manifest_path)


def test_ocr_region_ssim_and_a11y_metrics_behave_accurately(tmp_path: Path) -> None:
    assert compute_cer("FrameForge AI", "FrameForge AI") == 0.0
    assert 0.0 < compute_cer("FrameForge AI", "FrameForg AI") < 0.2
    assert compute_wer("Hello world today", "Hello world tomorrow") == pytest.approx(1 / 3)

    gt = [(0.1, 0.1, 0.4, 0.4), (0.6, 0.6, 0.3, 0.3)]
    pred = [(0.1, 0.1, 0.4, 0.4), (0.0, 0.0, 0.05, 0.05)]
    det = compute_region_detection_metrics(gt, pred, iou_threshold=0.5)
    assert det.precision == pytest.approx(0.5)
    assert det.recall == pytest.approx(0.5)
    assert det.f1 == pytest.approx(0.5)

    p1 = tmp_path / "a.png"
    p2 = tmp_path / "b.png"
    _make_png(p1, (30, 60, 90))
    _make_png(p2, (200, 210, 220))
    assert compute_ssim(p1, p1) == pytest.approx(1.0)
    assert compute_ssim(p1, p2) < 0.9

    spec = DesignSpec.model_validate(
        {
            "schema_version": "1.0",
            "page": {"title": "Eval Page", "language": "en"},
            "root": {
                "type": "Page",
                "children": [
                    {
                        "type": "Hero",
                        "heading": "Telemetry Hub",
                        "primary_cta_label": "Inspect",
                        "primary_cta_href": "#metrics",
                    }
                ],
            },
        }
    )
    rendered = DeterministicReactRenderer().render(spec)
    a11y = evaluate_html_accessibility(rendered.files["index.html"].decode("utf-8"), spec)
    assert a11y.passed is True
    assert a11y.checks_passed == a11y.checks_total
