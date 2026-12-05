from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.jobs import JobResponse

VISION_ANALYSIS_JOB_TYPE = "vision_analysis"

CandidateRole = Literal[
    "Navbar",
    "Hero",
    "Section",
    "Container",
    "Card",
    "Button",
    "Input",
    "Badge",
    "Text",
    "Image",
    "Divider",
    "Footer",
]


class NormalizedBBox(BaseModel):
    """Axis-aligned bounding box in normalized image coordinates (0..1)."""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(ge=0.0, le=1.0)
    h: float = Field(ge=0.0, le=1.0)


class OCRBlockObservation(BaseModel):
    """Single OCR observation with reading order, confidence, and provenance."""

    model_config = ConfigDict(extra="forbid")

    id: str
    text: str
    confidence: float = Field(ge=0.0, le=1.0)
    reading_order: int = Field(ge=1)
    bbox: NormalizedBBox
    polygon_normalized: list[list[float]] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)


class OCROutputPayload(BaseModel):
    """Structured raw OCR observation output stored separately from semantics."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model_version: str
    block_count: int = Field(ge=0)
    blocks: list[OCRBlockObservation] = Field(default_factory=list)


class DetectedRegionObservation(BaseModel):
    """Raw visual/geometric region observation without UI semantic role labels."""

    model_config = ConfigDict(extra="forbid")

    id: str
    geometry_type: Literal["contour_box", "text_cluster", "horizontal_band"]
    bbox: NormalizedBBox
    area_ratio: float = Field(ge=0.0, le=1.0)
    aspect_ratio: float = Field(gt=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    contained_ocr_ids: list[str] = Field(default_factory=list)
    mean_luminance: float = Field(ge=0.0, le=255.0)
    edge_density: float = Field(ge=0.0, le=1.0)
    has_border: bool
    provenance: dict[str, Any] = Field(default_factory=dict)


class SemanticRoleCandidate(BaseModel):
    """Heuristic UI component candidate inferred from geometry + OCR observations."""

    model_config = ConfigDict(extra="forbid")

    region_id: str
    candidate_role: CandidateRole
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: NormalizedBBox
    rationale: str
    supporting_ocr_ids: list[str] = Field(default_factory=list)
    provenance: str


class SemanticInterpretations(BaseModel):
    """Explicitly separated container for non-raw heuristic/semantic inferences."""

    model_config = ConfigDict(extra="forbid")

    interpretation_method: str
    is_learned_detector: bool = False
    candidates: list[SemanticRoleCandidate] = Field(default_factory=list)


class HorizontalBandObservation(BaseModel):
    """Vertical page band grouping horizontally aligned regions and OCR spans."""

    model_config = ConfigDict(extra="forbid")

    band_index: int = Field(ge=0)
    y_start: float = Field(ge=0.0, le=1.0)
    y_end: float = Field(ge=0.0, le=1.0)
    ocr_block_ids: list[str] = Field(default_factory=list)
    region_ids: list[str] = Field(default_factory=list)


class LayoutObservationsPayload(BaseModel):
    """Pure geometric layout observations plus isolated semantic candidates."""

    model_config = ConfigDict(extra="forbid")

    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    aspect_ratio: float = Field(gt=0.0)
    viewport_class: Literal["desktop", "mobile", "square"]
    estimated_columns: int = Field(ge=1)
    primary_axis: Literal["vertical", "split"]
    whitespace_ratio: float = Field(ge=0.0, le=1.0)
    ocr_coverage_ratio: float = Field(ge=0.0, le=1.0)
    horizontal_bands: list[HorizontalBandObservation] = Field(default_factory=list)
    semantic_interpretations: SemanticInterpretations


class RuntimeVersionsPayload(BaseModel):
    """Exact package and model identifiers recorded on each analysis execution."""

    model_config = ConfigDict(extra="forbid")

    pillow: str
    opencv: str
    paddleocr: str
    paddlepaddle: str
    ocr_provider: str
    ocr_model_version: str
    detector_provider: str
    detector_version: str


class VisionAnalysisBundle(BaseModel):
    """Complete validated output produced by VisionPipeline."""

    model_config = ConfigDict(extra="forbid")

    vision_model_version: str
    ocr_output: OCROutputPayload
    detected_regions: list[DetectedRegionObservation]
    layout_observations: LayoutObservationsPayload
    runtime_versions: RuntimeVersionsPayload


class AnalysisCreateRequest(BaseModel):
    """Request payload to enqueue an asynchronous Vision Engine analysis job."""

    model_config = ConfigDict(extra="forbid")

    asset_id: UUID


class AnalysisResponse(BaseModel):
    """Persisted vision analysis record returned to API clients."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    asset_id: UUID
    job_id: UUID | None = None
    vision_model_version: str
    ocr_output: dict[str, Any] = Field(default_factory=dict)
    detected_regions: list[Any] = Field(default_factory=list)
    layout_observations: dict[str, Any] = Field(default_factory=dict)
    runtime_versions: dict[str, Any] = Field(default_factory=dict)
    status: str
    error_code: str | None = None
    duration_ms: int | None = None
    created_at: datetime
    updated_at: datetime


class AnalysisListResponse(BaseModel):
    """List of analyses belonging to an owned project."""

    items: list[AnalysisResponse]
    total: int


class AnalysisEnqueueResponse(BaseModel):
    """Response returned immediately when a Vision analysis job is queued."""

    analysis: AnalysisResponse
    job: JobResponse
