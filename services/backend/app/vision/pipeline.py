from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from pathlib import Path

from app.domain.analyses import (
    CandidateRole,
    DetectedRegionObservation,
    HorizontalBandObservation,
    LayoutObservationsPayload,
    NormalizedBBox,
    OCRBlockObservation,
    OCROutputPayload,
    RuntimeVersionsPayload,
    SemanticInterpretations,
    SemanticRoleCandidate,
    VisionAnalysisBundle,
)
from app.vision.cv_utils import clamp01, measure_whitespace_ratio
from app.vision.interfaces import (
    OCRProviderPort,
    OrderedOCRBlock,
    RawRegionObservation,
    RegionDetectorPort,
)
from app.vision.ocr import sort_ocr_reading_order


def _safe_pkg_version(name: str) -> str:
    try:
        return pkg_version(name)
    except PackageNotFoundError:
        return "not-installed"


def collect_runtime_versions(
    *,
    ocr_provider: OCRProviderPort,
    region_detector: RegionDetectorPort,
) -> RuntimeVersionsPayload:
    """Capture exact package and model identifiers used for reproducibility."""
    return RuntimeVersionsPayload(
        pillow=_safe_pkg_version("pillow"),
        opencv=_safe_pkg_version("opencv-python-headless"),
        paddleocr=_safe_pkg_version("paddleocr"),
        paddlepaddle=_safe_pkg_version("paddlepaddle"),
        ocr_provider=ocr_provider.provider_name,
        ocr_model_version=ocr_provider.model_version,
        detector_provider=region_detector.detector_name,
        detector_version=region_detector.model_version,
    )


def _infer_semantic_role(
    region: RawRegionObservation,
    ocr_by_id: dict[str, OrderedOCRBlock],
) -> tuple[CandidateRole, float, str]:
    x, y, w, h = region.bbox
    texts = [ocr_by_id[oid].text for oid in region.contained_ocr_ids if oid in ocr_by_id]
    text_count = len(texts)
    joined_len = sum(len(t) for t in texts)

    # Full-width horizontal thin divider
    if h <= 0.015 and w >= 0.35:
        return "Divider", 0.78, "Full-width thin horizontal contour"

    # Top horizontal navigation bar
    if y <= 0.14 and w >= 0.55 and 0.03 <= h <= 0.16:
        return "Navbar", 0.72, "Top-edge wide horizontal container band"

    # Bottom footer band
    if y >= 0.80 and w >= 0.55 and h <= 0.22:
        return "Footer", 0.70, "Bottom-edge wide horizontal container band"

    # Input field vs compact button
    if region.has_border and 0.03 <= h <= 0.10 and 0.06 <= w <= 0.45 and text_count <= 2:
        if region.mean_luminance >= 225 and joined_len <= 28:
            return "Input", 0.54, "Light bordered compact rectangle consistent with input field"
        if 1 <= joined_len <= 24:
            return "Button", 0.64, "Compact high-contrast rectangle containing short action label"

    # Badges / pills
    if h <= 0.05 and w <= 0.18 and text_count == 1 and joined_len <= 18:
        return "Badge", 0.55, "Small compact tag with single short OCR label"

    # Hero / large top section
    if 0.08 <= y <= 0.38 and w >= 0.45 and h >= 0.18:
        return "Hero", 0.58, "Large primary above-the-fold layout section"

    # Bordered medium multi-text box -> Card
    if region.has_border and 0.12 <= w <= 0.58 and 0.10 <= h <= 0.60 and text_count >= 1:
        return "Card", 0.61, "Bounded rectangular surface grouping text/control spans"

    # Wide structural container
    if w >= 0.55 and h >= 0.12:
        return "Section", 0.55, "Wide layout region spanning multiple columns"

    # Borderless pure-text block vs media box
    if text_count > 0:
        return "Text", 0.60, "Text-dominated region without distinct control border"

    if region.area_ratio >= 0.02:
        return "Image", 0.48, "Text-free visual area consistent with media or illustration"

    return "Container", 0.42, "Generic geometric region candidate"


def _build_layout_and_semantics(
    *,
    width: int,
    height: int,
    whitespace_ratio: float,
    ocr_blocks: list[OrderedOCRBlock],
    regions: list[RawRegionObservation],
) -> LayoutObservationsPayload:
    aspect = round(float(width) / float(max(1, height)), 4)
    viewport_class = "desktop" if aspect >= 1.15 else "mobile" if aspect <= 0.85 else "square"

    ocr_coverage = clamp01(sum(b.bbox[2] * b.bbox[3] for b in ocr_blocks))
    ocr_by_id = {blk.id: blk for blk in ocr_blocks}

    # Build vertical bands by clustering regions along Y
    bands: list[HorizontalBandObservation] = []
    sorted_regs = sorted(regions, key=lambda r: (r.bbox[1], r.bbox[0]))
    band_groups: list[list[RawRegionObservation]] = []
    for reg in sorted_regs:
        ry1, rh = reg.bbox[1], reg.bbox[3]
        ryc = ry1 + rh / 2.0
        if not band_groups:
            band_groups.append([reg])
            continue
        prev_group = band_groups[-1]
        prev_y_start = min(item.bbox[1] for item in prev_group)
        prev_y_end = max(item.bbox[1] + item.bbox[3] for item in prev_group)
        if prev_y_start - 0.02 <= ryc <= prev_y_end + 0.02:
            prev_group.append(reg)
        else:
            band_groups.append([reg])

    max_cols = 1
    for idx, group in enumerate(band_groups):
        y_start = min(item.bbox[1] for item in group)
        y_end = max(item.bbox[1] + item.bbox[3] for item in group)
        group_ocr_ids = [
            blk.id
            for blk in ocr_blocks
            if y_start - 0.01 <= (blk.bbox[1] + blk.bbox[3] / 2.0) <= y_end + 0.01
        ]
        # Estimate horizontal column count by distinct non-overlapping x ranges in band
        x_sorted = sorted(
            [r for r in group if r.area_ratio < 0.45 and r.bbox[2] < 0.75],
            key=lambda r: r.bbox[0],
        )
        col_buckets: list[tuple[float, float]] = []
        for r in x_sorted:
            rx1, rx2 = r.bbox[0], r.bbox[0] + r.bbox[2]
            if not col_buckets or rx1 >= col_buckets[-1][1] - 0.02:
                col_buckets.append((rx1, rx2))
            else:
                prev_s, prev_e = col_buckets[-1]
                col_buckets[-1] = (prev_s, max(prev_e, rx2))
        max_cols = max(max_cols, len(col_buckets))
        bands.append(
            HorizontalBandObservation(
                band_index=idx,
                y_start=round(clamp01(y_start), 4),
                y_end=round(clamp01(y_end), 4),
                ocr_block_ids=group_ocr_ids,
                region_ids=[item.id for item in group],
            )
        )

    candidates: list[SemanticRoleCandidate] = []
    for region in regions:
        role, conf, rationale = _infer_semantic_role(region, ocr_by_id)
        candidates.append(
            SemanticRoleCandidate(
                region_id=region.id,
                candidate_role=role,
                confidence=round(conf, 4),
                bbox=NormalizedBBox(
                    x=region.bbox[0],
                    y=region.bbox[1],
                    w=region.bbox[2],
                    h=region.bbox[3],
                ),
                rationale=rationale,
                supporting_ocr_ids=list(region.contained_ocr_ids),
                provenance="heuristic:geometry+ocr",
            )
        )

    primary_axis = "split" if max_cols >= 2 else "vertical"
    return LayoutObservationsPayload(
        image_width=width,
        image_height=height,
        aspect_ratio=aspect,
        viewport_class=viewport_class,
        estimated_columns=max_cols,
        primary_axis=primary_axis,
        whitespace_ratio=whitespace_ratio,
        ocr_coverage_ratio=round(ocr_coverage, 4),
        horizontal_bands=bands,
        semantic_interpretations=SemanticInterpretations(
            interpretation_method="ocr_geometry_heuristic_v1",
            is_learned_detector=False,
            candidates=candidates,
        ),
    )


class VisionPipeline:
    """Provider-neutral pipeline: normalized image -> OCR -> regions -> layout + semantics."""

    def __init__(
        self,
        *,
        ocr_provider: OCRProviderPort,
        region_detector: RegionDetectorPort,
    ) -> None:
        self.ocr_provider = ocr_provider
        self.region_detector = region_detector

    def run(self, image_path: Path, *, width: int, height: int) -> VisionAnalysisBundle:
        """Execute synchronous CPU-bound vision analysis and return validated bundle."""
        raw_ocr = self.ocr_provider.extract_text(image_path, width=width, height=height)
        ordered_ocr = sort_ocr_reading_order(raw_ocr)
        raw_regions = self.region_detector.detect(
            image_path,
            ordered_ocr,
            width=width,
            height=height,
        )
        whitespace_ratio = measure_whitespace_ratio(image_path)

        ocr_payload = OCROutputPayload(
            provider=self.ocr_provider.provider_name,
            model_version=self.ocr_provider.model_version,
            block_count=len(ordered_ocr),
            blocks=[
                OCRBlockObservation(
                    id=blk.id,
                    text=blk.text,
                    confidence=blk.confidence,
                    reading_order=blk.reading_order,
                    bbox=NormalizedBBox(
                        x=blk.bbox[0],
                        y=blk.bbox[1],
                        w=blk.bbox[2],
                        h=blk.bbox[3],
                    ),
                    polygon_normalized=blk.polygon_normalized,
                    provenance=blk.provenance,
                )
                for blk in ordered_ocr
            ],
        )

        region_payloads = [
            DetectedRegionObservation(
                id=reg.id,
                geometry_type=reg.geometry_type,  # type: ignore[arg-type]
                bbox=NormalizedBBox(
                    x=reg.bbox[0],
                    y=reg.bbox[1],
                    w=reg.bbox[2],
                    h=reg.bbox[3],
                ),
                area_ratio=reg.area_ratio,
                aspect_ratio=reg.aspect_ratio,
                confidence=reg.confidence,
                contained_ocr_ids=reg.contained_ocr_ids,
                mean_luminance=reg.mean_luminance,
                edge_density=reg.edge_density,
                has_border=reg.has_border,
                provenance=reg.provenance,
            )
            for reg in raw_regions
        ]

        layout_payload = _build_layout_and_semantics(
            width=width,
            height=height,
            whitespace_ratio=whitespace_ratio,
            ocr_blocks=ordered_ocr,
            regions=raw_regions,
        )
        runtime_versions = collect_runtime_versions(
            ocr_provider=self.ocr_provider,
            region_detector=self.region_detector,
        )
        vision_model_version = (
            f"{self.ocr_provider.provider_name}:{self.ocr_provider.model_version}"
            f"+{self.region_detector.detector_name}:{self.region_detector.model_version}"
        )

        return VisionAnalysisBundle(
            vision_model_version=vision_model_version,
            ocr_output=ocr_payload,
            detected_regions=region_payloads,
            layout_observations=layout_payload,
            runtime_versions=runtime_versions,
        )
