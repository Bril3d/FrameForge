from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class RawOCRObservation:
    """Raw OCR detection prior to reading-order indexing and layout interpretation."""

    text: str
    confidence: float
    bbox: tuple[float, float, float, float]
    polygon_normalized: list[list[float]] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OrderedOCRBlock:
    """OCR observation assigned deterministic top-to-bottom, left-to-right reading order."""

    id: str
    text: str
    confidence: float
    reading_order: int
    bbox: tuple[float, float, float, float]
    polygon_normalized: list[list[float]]
    provenance: dict[str, Any]


@dataclass(frozen=True, slots=True)
class RawRegionObservation:
    """Raw visual/geometric bounding region without UI component semantic claims."""

    id: str
    geometry_type: str
    bbox: tuple[float, float, float, float]
    area_ratio: float
    aspect_ratio: float
    confidence: float
    contained_ocr_ids: list[str]
    mean_luminance: float
    edge_density: float
    has_border: bool
    provenance: dict[str, Any]


class OCRProviderPort(Protocol):
    """Pluggable OCR provider interface for benchmarking and model replacement."""

    provider_name: str
    model_version: str

    def extract_text(
        self,
        image_path: Path,
        *,
        width: int,
        height: int,
    ) -> list[RawOCRObservation]: ...


class RegionDetectorPort(Protocol):
    """Pluggable UI region detector interface (heuristic baseline or future custom YOLO)."""

    detector_name: str
    model_version: str

    def detect(
        self,
        image_path: Path,
        ocr_blocks: list[OrderedOCRBlock],
        *,
        width: int,
        height: int,
    ) -> list[RawRegionObservation]: ...
