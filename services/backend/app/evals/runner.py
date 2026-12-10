from __future__ import annotations

import asyncio
import json
import platform
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.domain.analyses import VisionAnalysisBundle
from app.domain.design_spec import DesignSpec
from app.evals.dataset import DatasetManifest, DatasetSample, load_and_validate_dataset
from app.evals.metrics import (
    compute_cer,
    compute_region_detection_metrics,
    compute_ssim,
    compute_wer,
    evaluate_html_accessibility,
)
from app.evals.tracker import MLflowExperimentTracker
from app.generation.gemini import FakeDesignSpecProvider, GeminiDesignSpecProvider
from app.generation.interfaces import GenerationContext, GenerationProviderResult
from app.generation.renderer import DeterministicReactRenderer, RenderSecurityError
from app.vision.detector import HeuristicGeometryDetector
from app.vision.interfaces import OCRProviderPort, RawOCRObservation
from app.vision.ocr import PaddleOCRAdapter
from app.vision.pipeline import VisionPipeline

# Gemini 2.5 Flash published reference rate (USD per 1M tokens) used only for live API runs.
_GEMINI_INPUT_USD_PER_1M = 0.15
_GEMINI_OUTPUT_USD_PER_1M = 0.60


class EmptyOCRProvider:
    """Zero-OCR baseline provider isolating pure geometry/contour heuristics."""

    provider_name = "none"
    model_version = "0.0.0"

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]:
        return []


class StubManifestOCRProvider:
    """Offline test OCR stub seeded from ground-truth boxes; used ONLY when ocr_mode='stub'."""

    provider_name = "stub_test_ocr"
    model_version = "stub-1.0"

    def __init__(self, observations_by_path: dict[str, list[RawOCRObservation]]) -> None:
        self._observations_by_path = observations_by_path

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]:
        return list(self._observations_by_path.get(str(image_path.resolve()), []))


class PipelineRunSummary(BaseModel):
    """Aggregated quantitative metrics for one evaluation pipeline run."""

    pipeline_name: str
    ocr_provider: str
    detector_name: str
    llm_provider: str
    model_version: str
    sample_count: int
    design_spec_valid_rate: float
    build_success_rate: float
    a11y_pass_rate: float
    mean_cer: float
    mean_wer: float
    region_precision: float
    region_recall: float
    region_f1: float
    mean_best_iou: float
    mean_ssim: float
    visual_similarity_metric: str
    visual_similarity_source: str
    mean_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    total_tokens: int
    estimated_cost_usd: float
    mlflow_run_id: str | None = None
    per_sample_results: list[dict[str, Any]] = Field(default_factory=list)


class ComparisonBenchmarkResult(BaseModel):
    """Side-by-side baseline vs enhanced evaluation summary with leakage verification."""

    dataset_name: str
    dataset_version: str
    split: Literal["train", "validation", "test"]
    leakage_check_passed: bool
    baseline: PipelineRunSummary
    enhanced: PipelineRunSummary
    deltas: dict[str, float]
    generated_at: str
    environment: dict[str, str]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lower = int(idx)
    upper = min(lower + 1, len(ordered) - 1)
    frac = idx - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * frac)


def _estimate_cost_usd(token_usage: dict[str, int], *, llm_mode: str) -> float:
    if llm_mode != "gemini":
        return 0.0
    input_tokens = max(0, int(token_usage.get("input_tokens", 0)))
    output_tokens = max(0, int(token_usage.get("output_tokens", 0)))
    cost = (input_tokens / 1_000_000.0) * _GEMINI_INPUT_USD_PER_1M + (
        output_tokens / 1_000_000.0
    ) * _GEMINI_OUTPUT_USD_PER_1M
    return round(cost, 6)


def _render_spec_wireframe_proxy(
    spec: DesignSpec,
    output_path: Path,
    *,
    width: int,
    height: int,
) -> None:
    """Render a deterministic block wireframe PNG from a validated DesignSpec for offline SSIM."""
    canvas_w = max(64, width)
    canvas_h = max(64, height)
    bg_color = (248, 250, 252) if spec.page.theme_mode == "light" else (15, 23, 42)
    card_color = (255, 255, 255) if spec.page.theme_mode == "light" else (30, 41, 59)
    border_color = (203, 213, 225) if spec.page.theme_mode == "light" else (71, 85, 105)
    accent_color = (15, 118, 110)

    img = Image.new("RGB", (canvas_w, canvas_h), color=bg_color)
    draw = ImageDraw.Draw(img)

    children = list(getattr(spec.root, "children", []) or [])
    y_cursor = max(8, int(canvas_h * 0.04))
    pad_x = max(8, int(canvas_w * 0.05))
    inner_w = max(24, canvas_w - 2 * pad_x)

    for node in children:
        node_type = getattr(node, "type", "Section")
        if node_type == "Navbar":
            bar_h = max(24, int(canvas_h * 0.10))
            draw.rectangle(
                [pad_x, y_cursor, pad_x + inner_w, min(canvas_h - 4, y_cursor + bar_h)],
                fill=card_color,
                outline=border_color,
                width=2,
            )
            y_cursor += bar_h + max(8, int(canvas_h * 0.03))
        elif node_type == "Hero":
            hero_h = max(40, int(canvas_h * 0.24))
            draw.rectangle(
                [pad_x, y_cursor, pad_x + inner_w, min(canvas_h - 4, y_cursor + hero_h)],
                fill=card_color,
                outline=accent_color,
                width=2,
            )
            btn_w = max(36, int(inner_w * 0.18))
            btn_h = max(14, int(hero_h * 0.22))
            draw.rectangle(
                [
                    pad_x + 12,
                    y_cursor + hero_h - btn_h - 10,
                    pad_x + 12 + btn_w,
                    y_cursor + hero_h - 10,
                ],
                fill=accent_color,
            )
            y_cursor += hero_h + max(8, int(canvas_h * 0.03))
        elif node_type == "Footer":
            foot_h = max(20, int(canvas_h * 0.09))
            top = max(y_cursor, canvas_h - foot_h - 8)
            draw.rectangle(
                [pad_x, top, pad_x + inner_w, min(canvas_h - 4, top + foot_h)],
                fill=card_color,
                outline=border_color,
                width=1,
            )
            y_cursor = top + foot_h
        else:
            sec_h = max(36, int(canvas_h * 0.28))
            cols = max(1, min(3, len(getattr(node, "children", []) or []) or 2))
            gap = max(6, int(inner_w * 0.02))
            col_w = max(16, (inner_w - gap * (cols - 1)) // cols)
            for idx in range(cols):
                cx1 = pad_x + idx * (col_w + gap)
                draw.rectangle(
                    [cx1, y_cursor, cx1 + col_w, min(canvas_h - 8, y_cursor + sec_h)],
                    fill=card_color,
                    outline=border_color,
                    width=2,
                )
            y_cursor += sec_h + max(8, int(canvas_h * 0.03))

    img.save(output_path, format="PNG")


def _build_contour_only_baseline_spec(
    sample: DatasetSample,
    vision_bundle: VisionAnalysisBundle,
) -> DesignSpec:
    """Build an interpretable contour-only template DesignSpec without OCR or Gemini calls."""
    region_count = len(vision_bundle.detected_regions)
    card_count = max(1, min(3, region_count or 1))
    cards = [
        {
            "type": "Card",
            "title": f"Detected Region {idx + 1}",
            "subtitle": "Contour-only heuristic baseline block",
            "variant": "outlined",
            "padding": "md",
            "children": [
                {
                    "type": "Text",
                    "content": "No OCR text available in contour baseline.",
                    "variant": "caption",
                    "tone": "muted",
                }
            ],
        }
        for idx in range(card_count)
    ]
    return DesignSpec.model_validate(
        {
            "schema_version": "1.0",
            "page": {
                "title": f"Baseline Reconstruction ({sample.id})",
                "description": "Contour-only template baseline without OCR or Gemini reasoning.",
                "language": "en",
                "theme_mode": "light",
            },
            "tokens": {
                "surface": "slate",
                "accent": "emerald",
                "density": "comfortable",
                "radius": "md",
                "font_family": "sans",
            },
            "root": {
                "type": "Page",
                "children": [
                    {
                        "type": "Navbar",
                        "brand_name": "Baseline",
                        "brand_href": "/",
                        "links": [{"label": "Overview", "href": "#overview"}],
                    },
                    {
                        "type": "Section",
                        "id": "overview",
                        "children": [
                            {
                                "type": "Grid",
                                "columns": card_count,
                                "mobile_columns": 1,
                                "tablet_columns": min(2, card_count),
                                "gap": "md",
                                "children": cards,
                            }
                        ],
                    },
                    {
                        "type": "Footer",
                        "copyright_text": "Contour-only baseline reconstruction",
                        "links": [],
                    },
                ],
            },
        }
    )


def compare_benchmark_runs(
    baseline: PipelineRunSummary,
    enhanced: PipelineRunSummary,
) -> dict[str, float]:
    """Compute signed deltas (enhanced - baseline) across tracked evaluation metrics."""
    return {
        "cer_delta": round(enhanced.mean_cer - baseline.mean_cer, 6),
        "wer_delta": round(enhanced.mean_wer - baseline.mean_wer, 6),
        "region_f1_delta": round(enhanced.region_f1 - baseline.region_f1, 6),
        "mean_best_iou_delta": round(enhanced.mean_best_iou - baseline.mean_best_iou, 6),
        "design_spec_valid_rate_delta": round(
            enhanced.design_spec_valid_rate - baseline.design_spec_valid_rate, 6
        ),
        "build_success_rate_delta": round(
            enhanced.build_success_rate - baseline.build_success_rate, 6
        ),
        "ssim_delta": round(enhanced.mean_ssim - baseline.mean_ssim, 6),
        "a11y_pass_rate_delta": round(enhanced.a11y_pass_rate - baseline.a11y_pass_rate, 6),
        "latency_delta_ms": round(enhanced.mean_latency_ms - baseline.mean_latency_ms, 3),
        "cost_delta_usd": round(enhanced.estimated_cost_usd - baseline.estimated_cost_usd, 6),
    }


def _write_text_artifact(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def render_benchmark_markdown_report(comparison: ComparisonBenchmarkResult) -> str:
    """Render a transparent Markdown evaluation report from a ComparisonBenchmarkResult."""
    b = comparison.baseline
    e = comparison.enhanced
    d = comparison.deltas
    leak_status = "PASS" if comparison.leakage_check_passed else "FAIL"
    py_ver = comparison.environment.get("python_version", "unknown")
    plat = comparison.environment.get("platform", "unknown")
    prec_delta = e.region_precision - b.region_precision
    rec_delta = e.region_recall - b.region_recall
    p95_delta = e.p95_latency_ms - b.p95_latency_ms

    lines = [
        f"# FrameForge Phase 9 Evaluation Report — {comparison.dataset_name}",
        "",
        "## Dataset & Experiment Metadata",
        f"- **Dataset**: `{comparison.dataset_name}` (version `{comparison.dataset_version}`)",
        f"- **Evaluated Split**: `{comparison.split}` (`N = {e.sample_count}`)",
        f"- **Cross-Split Leakage Check**: `{leak_status}`",
        f"- **Generated At (UTC)**: `{comparison.generated_at}`",
        f"- **Baseline MLflow Run ID**: `{b.mlflow_run_id or 'not-logged'}`",
        f"- **Enhanced MLflow Run ID**: `{e.mlflow_run_id or 'not-logged'}`",
        f"- **Environment**: Python `{py_ver}` on `{plat}`",
        "",
        "## Baseline vs Enhanced Comparison",
        "",
        "| Metric | Contour Baseline | Enhanced CV + OCR + DesignSpec | Delta |",
        "| --- | ---: | ---: | ---: |",
        f"| OCR CER (lower is better) | {b.mean_cer:.4f} | {e.mean_cer:.4f}"
        f" | {d['cer_delta']:+.4f} |",
        f"| OCR WER (lower is better) | {b.mean_wer:.4f} | {e.mean_wer:.4f}"
        f" | {d['wer_delta']:+.4f} |",
        f"| UI Region Precision (@0.5 IoU) | {b.region_precision:.4f}"
        f" | {e.region_precision:.4f} | {prec_delta:+.4f} |",
        f"| UI Region Recall (@0.5 IoU) | {b.region_recall:.4f}"
        f" | {e.region_recall:.4f} | {rec_delta:+.4f} |",
        f"| UI Region F1 (@0.5 IoU) | {b.region_f1:.4f} | {e.region_f1:.4f}"
        f" | {d['region_f1_delta']:+.4f} |",
        f"| Mean Best IoU | {b.mean_best_iou:.4f} | {e.mean_best_iou:.4f}"
        f" | {d['mean_best_iou_delta']:+.4f} |",
        f"| DesignSpec Schema-Valid Rate | {b.design_spec_valid_rate:.4f}"
        f" | {e.design_spec_valid_rate:.4f} | {d['design_spec_valid_rate_delta']:+.4f} |",
        f"| Template Render / Build Rate | {b.build_success_rate:.4f}"
        f" | {e.build_success_rate:.4f} | {d['build_success_rate_delta']:+.4f} |",
        f"| Visual Similarity (SSIM) | {b.mean_ssim:.4f} | {e.mean_ssim:.4f}"
        f" | {d['ssim_delta']:+.4f} |",
        f"| Accessibility Check Pass Rate | {b.a11y_pass_rate:.4f}"
        f" | {e.a11y_pass_rate:.4f} | {d['a11y_pass_rate_delta']:+.4f} |",
        f"| Mean End-to-End Latency (ms) | {b.mean_latency_ms:.1f}"
        f" | {e.mean_latency_ms:.1f} | {d['latency_delta_ms']:+.1f} |",
        f"| P95 Latency (ms) | {b.p95_latency_ms:.1f}"
        f" | {e.p95_latency_ms:.1f} | {p95_delta:+.1f} |",
        f"| Estimated Cost per Run (USD) | ${b.estimated_cost_usd:.6f}"
        f" | ${e.estimated_cost_usd:.6f} | ${d['cost_delta_usd']:+.6f} |",
        "",
        "## Pipeline Configuration",
        f"- **Baseline**: OCR=`{b.ocr_provider}`, Detector=`{b.detector_name}`,"
        f" LLM=`{b.llm_provider}`",
        f"- **Enhanced**: OCR=`{e.ocr_provider}`, Detector=`{e.detector_name}`,"
        f" LLM=`{e.llm_provider}` (`{e.model_version}`)",
        f"- **Visual Similarity Method**: `{e.visual_similarity_metric}`"
        f" (`{e.visual_similarity_source}`)",
        "",
        "## Known Limitations",
        "- **Synthetic benchmark fixture**: Results reflect controlled synthetic UI renders;"
        " they must not be presented as general in-the-wild accuracy across external screenshots.",
        "- **Visual similarity source**: In offline evaluation without a headless Vite/Chromium"
        " container per sample, SSIM compares target images against a DesignSpec wireframe proxy"
        " rather than compiled browser pixels.",
        "- **Region detector**: Uses OpenCV contour + OCR clustering"
        " (`HeuristicGeometryDetector`) instead of a fine-tuned UI YOLO model; generic COCO"
        " weights are disabled.",
        "- **Static accessibility evaluation**: Checks HTML landmarks, language, viewport meta,"
        " and component alt/label contracts deterministically; full WCAG contrast and keyboard"
        " tab-order checks require live Playwright verification.",
    ]
    return "\n".join(lines) + "\n"


class EvaluationSuiteRunner:
    """Reproducible runner evaluating Baseline vs Enhanced pipelines with MLflow logging."""

    def __init__(self, *, tracker: MLflowExperimentTracker | None = None) -> None:
        self._tracker = tracker
        self._renderer = DeterministicReactRenderer()

    def _resolve_enhanced_ocr(
        self,
        *,
        manifest: DatasetManifest,
        samples: list[DatasetSample],
        ocr_mode: Literal["auto", "paddleocr", "stub"],
    ) -> OCRProviderPort:
        if ocr_mode == "stub":
            seeded: dict[str, list[RawOCRObservation]] = {}
            for sample in samples:
                img_path = str(manifest.resolve_image_path(sample).resolve())
                seeded[img_path] = [
                    RawOCRObservation(
                        text=span.text,
                        confidence=0.99,
                        bbox=span.bbox.as_tuple(),
                        polygon_normalized=[],
                        provenance={"source": "stub_test_ocr"},
                    )
                    for span in sample.ground_truth_texts
                ]
            return StubManifestOCRProvider(seeded)

        settings = get_settings()
        return PaddleOCRAdapter(lang=settings.ocr_lang, ocr_version=settings.ocr_model_version)

    async def _evaluate_single_pipeline(
        self,
        *,
        pipeline_name: str,
        manifest: DatasetManifest,
        samples: list[DatasetSample],
        ocr_provider: OCRProviderPort,
        use_llm: bool,
        llm_mode: Literal["fake", "gemini"],
        output_dir: Path | None,
    ) -> PipelineRunSummary:
        detector = HeuristicGeometryDetector()
        vision_pipeline = VisionPipeline(ocr_provider=ocr_provider, region_detector=detector)
        settings = get_settings()

        llm_provider = None
        if use_llm:
            llm_provider = (
                GeminiDesignSpecProvider(settings=settings)
                if llm_mode == "gemini"
                else FakeDesignSpecProvider()
            )

        cers: list[float] = []
        wers: list[float] = []
        precisions: list[float] = []
        recalls: list[float] = []
        f1s: list[float] = []
        best_ious: list[float] = []
        ssims: list[float] = []
        latencies_ms: list[float] = []
        valid_specs = 0
        builds_ok = 0
        a11y_ok = 0
        total_tokens = 0
        total_cost_usd = 0.0
        model_version = "contour-baseline-v1"
        per_sample: list[dict[str, Any]] = []

        with tempfile.TemporaryDirectory(prefix="ff-eval-ssim-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            for sample in samples:
                started = time.perf_counter()
                img_path = manifest.resolve_image_path(sample)
                bundle = vision_pipeline.run(img_path, width=sample.width, height=sample.height)

                # OCR accuracy vs ground-truth reading-order concatenation
                if sample.ground_truth_texts:
                    gt_text = " ".join(
                        item.text
                        for item in sorted(sample.ground_truth_texts, key=lambda s: s.order)
                    )
                    pred_text = " ".join(blk.text for blk in bundle.ocr_output.blocks)
                    sample_cer = compute_cer(gt_text, pred_text)
                    sample_wer = compute_wer(gt_text, pred_text)
                    cers.append(sample_cer)
                    wers.append(sample_wer)
                else:
                    sample_cer = 0.0
                    sample_wer = 0.0

                # UI Region detection vs annotated bounding boxes
                if sample.ground_truth_regions:
                    gt_boxes = [reg.bbox.as_tuple() for reg in sample.ground_truth_regions]
                    pred_boxes = [
                        (reg.bbox.x, reg.bbox.y, reg.bbox.w, reg.bbox.h)
                        for reg in bundle.detected_regions
                    ]
                    det = compute_region_detection_metrics(gt_boxes, pred_boxes, iou_threshold=0.5)
                    precisions.append(det.precision)
                    recalls.append(det.recall)
                    f1s.append(det.f1)
                    best_ious.append(det.mean_best_iou)
                else:
                    det = None

                # DesignSpec synthesis & validation
                spec: DesignSpec | None = None
                gen_result: GenerationProviderResult | None = None
                spec_valid = False
                if llm_provider is not None:
                    ctx = GenerationContext(
                        project_id=uuid4(),
                        project_name=f"{manifest.dataset_name}-{sample.id}",
                        asset_id=uuid4(),
                        asset_mime_type="image/png",
                        image_bytes=img_path.read_bytes(),
                        vision_bundle=bundle,
                    )
                    gen_result = await llm_provider.generate_design_spec(ctx)
                    model_version = gen_result.model_version
                    spec = gen_result.spec
                    spec_valid = True
                    total_tokens += int(gen_result.token_usage.get("total_tokens", 0))
                    total_cost_usd += _estimate_cost_usd(gen_result.token_usage, llm_mode=llm_mode)
                else:
                    spec = _build_contour_only_baseline_spec(sample, bundle)
                    spec_valid = True

                if spec_valid:
                    valid_specs += 1

                # Deterministic render + static build checks + a11y + wireframe SSIM
                build_passed = False
                a11y_passed = False
                sample_ssim = 0.0
                if spec is not None:
                    try:
                        rendered = self._renderer.render(spec)
                        build_passed = (
                            "src/App.tsx" in rendered.files and "index.html" in rendered.files
                        )
                        a11y_res = evaluate_html_accessibility(
                            rendered.files["index.html"].decode("utf-8"), spec
                        )
                        a11y_passed = a11y_res.passed

                        wireframe_path = tmp_root / f"{pipeline_name}_{sample.id}.png"
                        _render_spec_wireframe_proxy(
                            spec,
                            wireframe_path,
                            width=sample.width,
                            height=sample.height,
                        )
                        sample_ssim = compute_ssim(img_path, wireframe_path)
                    except RenderSecurityError:
                        build_passed = False

                if build_passed:
                    builds_ok += 1
                if a11y_passed:
                    a11y_ok += 1
                ssims.append(sample_ssim)

                elapsed_ms = (time.perf_counter() - started) * 1000.0
                latencies_ms.append(elapsed_ms)

                per_sample.append(
                    {
                        "sample_id": sample.id,
                        "cer": round(sample_cer, 4),
                        "wer": round(sample_wer, 4),
                        "region_f1": round(det.f1, 4) if det else None,
                        "mean_best_iou": round(det.mean_best_iou, 4) if det else None,
                        "design_spec_valid": spec_valid,
                        "build_passed": build_passed,
                        "a11y_passed": a11y_passed,
                        "ssim": round(sample_ssim, 4),
                        "latency_ms": round(elapsed_ms, 2),
                    }
                )

        n = len(samples)
        summary = PipelineRunSummary(
            pipeline_name=pipeline_name,
            ocr_provider=ocr_provider.provider_name,
            detector_name=detector.detector_name,
            llm_provider=(llm_mode if use_llm else "none"),
            model_version=model_version,
            sample_count=n,
            design_spec_valid_rate=round(valid_specs / n, 4),
            build_success_rate=round(builds_ok / n, 4),
            a11y_pass_rate=round(a11y_ok / n, 4),
            mean_cer=round(statistics.fmean(cers), 4) if cers else 0.0,
            mean_wer=round(statistics.fmean(wers), 4) if wers else 0.0,
            region_precision=round(statistics.fmean(precisions), 4) if precisions else 0.0,
            region_recall=round(statistics.fmean(recalls), 4) if recalls else 0.0,
            region_f1=round(statistics.fmean(f1s), 4) if f1s else 0.0,
            mean_best_iou=round(statistics.fmean(best_ious), 4) if best_ious else 0.0,
            mean_ssim=round(statistics.fmean(ssims), 4) if ssims else 0.0,
            visual_similarity_metric="SSIM (skimage)",
            visual_similarity_source="spec_layout_wireframe_proxy",
            mean_latency_ms=round(statistics.fmean(latencies_ms), 2) if latencies_ms else 0.0,
            p50_latency_ms=round(_percentile(latencies_ms, 0.50), 2),
            p95_latency_ms=round(_percentile(latencies_ms, 0.95), 2),
            total_tokens=total_tokens,
            estimated_cost_usd=round(total_cost_usd, 6),
            per_sample_results=per_sample,
        )

        if self._tracker is not None:
            run_id = self._tracker.log_run(
                run_name=f"{manifest.dataset_name}-{manifest.dataset_version}-{pipeline_name}",
                params={
                    "dataset_name": manifest.dataset_name,
                    "dataset_version": manifest.dataset_version,
                    "split": samples[0].split if samples else "unknown",
                    "pipeline_name": pipeline_name,
                    "ocr_provider": summary.ocr_provider,
                    "detector_name": summary.detector_name,
                    "llm_provider": summary.llm_provider,
                    "model_version": summary.model_version,
                    "sample_count": summary.sample_count,
                    "visual_similarity_source": summary.visual_similarity_source,
                },
                metrics={
                    "ocr_cer": summary.mean_cer,
                    "ocr_wer": summary.mean_wer,
                    "region_precision": summary.region_precision,
                    "region_recall": summary.region_recall,
                    "region_f1": summary.region_f1,
                    "mean_best_iou": summary.mean_best_iou,
                    "design_spec_valid_rate": summary.design_spec_valid_rate,
                    "build_success_rate": summary.build_success_rate,
                    "mean_ssim": summary.mean_ssim,
                    "a11y_pass_rate": summary.a11y_pass_rate,
                    "mean_latency_ms": summary.mean_latency_ms,
                    "p50_latency_ms": summary.p50_latency_ms,
                    "p95_latency_ms": summary.p95_latency_ms,
                    "total_tokens": float(summary.total_tokens),
                    "estimated_cost_usd": summary.estimated_cost_usd,
                },
                tags={
                    "phase": "9",
                    "pipeline": pipeline_name,
                    "dataset": manifest.dataset_name,
                },
                artifacts={
                    f"{pipeline_name}_summary.json": summary.model_dump_json(indent=2),
                },
            )
            summary.mlflow_run_id = run_id

        if output_dir is not None:
            await asyncio.to_thread(
                _write_text_artifact,
                output_dir / f"{pipeline_name}_summary.json",
                summary.model_dump_json(indent=2),
            )

        return summary

    async def run_comparison(
        self,
        *,
        manifest_path: Path,
        split: Literal["train", "validation", "test"] = "test",
        ocr_mode: Literal["auto", "paddleocr", "stub"] = "auto",
        llm_mode: Literal["fake", "gemini"] = "fake",
        output_dir: Path | None = None,
    ) -> ComparisonBenchmarkResult:
        """Run baseline vs enhanced comparison over a verified dataset split."""
        manifest = load_and_validate_dataset(manifest_path)
        samples = manifest.samples_for_split(split)
        if not samples:
            raise ValueError(
                f"Dataset {manifest.dataset_name} has zero samples in split={split!r}."
            )

        baseline = await self._evaluate_single_pipeline(
            pipeline_name="contour_only_template_baseline",
            manifest=manifest,
            samples=samples,
            ocr_provider=EmptyOCRProvider(),
            use_llm=False,
            llm_mode=llm_mode,
            output_dir=output_dir,
        )
        enhanced_ocr = self._resolve_enhanced_ocr(
            manifest=manifest,
            samples=samples,
            ocr_mode=ocr_mode,
        )
        enhanced = await self._evaluate_single_pipeline(
            pipeline_name="enhanced_cv_ocr_gemini_pipeline",
            manifest=manifest,
            samples=samples,
            ocr_provider=enhanced_ocr,
            use_llm=True,
            llm_mode=llm_mode,
            output_dir=output_dir,
        )

        comparison = ComparisonBenchmarkResult(
            dataset_name=manifest.dataset_name,
            dataset_version=manifest.dataset_version,
            split=split,
            leakage_check_passed=True,
            baseline=baseline,
            enhanced=enhanced,
            deltas=compare_benchmark_runs(baseline, enhanced),
            generated_at=datetime.now(UTC).isoformat(),
            environment={
                "python_version": sys.version.split()[0],
                "platform": platform.platform(),
                "ocr_mode": ocr_mode,
                "llm_mode": llm_mode,
            },
        )

        if output_dir is not None:
            await asyncio.to_thread(
                _write_text_artifact,
                output_dir / "comparison.json",
                json.dumps(comparison.model_dump(mode="json"), indent=2),
            )
            await asyncio.to_thread(
                _write_text_artifact,
                output_dir / "report.md",
                render_benchmark_markdown_report(comparison),
            )

        return comparison
