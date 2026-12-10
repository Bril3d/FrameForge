from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr


class DatasetIntegrityError(ValueError):
    """Raised when a manifest is malformed or sample files fail SHA-256 verification."""


class DatasetLeakageError(ValueError):
    """Raised when sample IDs or identical image hashes appear across splits."""


class NormalizedBox(BaseModel):
    """Normalized [0, 1] bounding box."""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(ge=0.0, le=1.0)
    h: float = Field(ge=0.0, le=1.0)

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.w, self.h)


class GroundTruthTextSpan(BaseModel):
    """Annotated ground-truth text span for OCR evaluation."""

    model_config = ConfigDict(extra="forbid")

    order: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=500)
    bbox: NormalizedBox


class GroundTruthRegion(BaseModel):
    """Annotated UI container/region box and semantic role."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    role: str = Field(min_length=1, max_length=64)
    bbox: NormalizedBox


class DatasetSample(BaseModel):
    """Single labeled evaluation sample with split assignment and checksum."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    split: Literal["train", "validation", "test"]
    image_path: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    width: int = Field(ge=1, le=8192)
    height: int = Field(ge=1, le=8192)
    license: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1, max_length=256)
    ground_truth_texts: list[GroundTruthTextSpan] = Field(default_factory=list)
    ground_truth_regions: list[GroundTruthRegion] = Field(default_factory=list)
    expected_components: list[str] = Field(default_factory=list)


class DatasetManifest(BaseModel):
    """Versioned benchmark dataset manifest with split and provenance metadata."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=64)
    license: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1, max_length=256)
    samples: list[DatasetSample] = Field(min_length=1)

    _manifest_dir: Path = PrivateAttr(default_factory=lambda: Path("."))

    def samples_for_split(
        self, split: Literal["train", "validation", "test"]
    ) -> list[DatasetSample]:
        """Return all samples belonging to the requested dataset split."""
        return [sample for sample in self.samples if sample.split == split]

    def resolve_image_path(self, sample: DatasetSample) -> Path:
        """Resolve and validate a sample's relative image path inside the manifest root."""
        return _resolve_safe_relative_path(self._manifest_dir, sample.image_path)


def _resolve_safe_relative_path(root_dir: Path, raw_rel_path: str) -> Path:
    if "\\" in raw_rel_path or raw_rel_path.startswith("/"):
        raise DatasetIntegrityError(
            f"Sample image_path must be clean relative POSIX: {raw_rel_path!r}"
        )
    pure = PurePosixPath(raw_rel_path)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise DatasetIntegrityError(f"Unsafe traversal in sample image_path: {raw_rel_path!r}")
    root_resolved = root_dir.resolve()
    candidate = (root_resolved / raw_rel_path).resolve()
    if root_resolved not in candidate.parents:
        raise DatasetIntegrityError(
            f"Sample image_path escapes manifest directory: {raw_rel_path!r}"
        )
    if candidate.is_symlink():
        raise DatasetIntegrityError(f"Symlink image_path is not permitted: {raw_rel_path!r}")
    if not candidate.is_file():
        raise DatasetIntegrityError(f"Missing dataset image file: {candidate}")
    return candidate


def load_and_validate_dataset(manifest_path: Path) -> DatasetManifest:
    """Load dataset manifest, verify file SHA-256 digests, and enforce zero cross-split leakage."""
    resolved_manifest = manifest_path.resolve()
    if not resolved_manifest.is_file():
        raise DatasetIntegrityError(f"Dataset manifest does not exist: {resolved_manifest}")

    try:
        raw_payload = json.loads(resolved_manifest.read_text(encoding="utf-8"))
        manifest = DatasetManifest.model_validate(raw_payload)
    except Exception as exc:
        raise DatasetIntegrityError(f"Invalid dataset manifest {resolved_manifest}: {exc}") from exc

    manifest._manifest_dir = resolved_manifest.parent

    seen_ids: dict[str, str] = {}
    split_by_sha256: dict[str, set[str]] = {}

    for sample in manifest.samples:
        if sample.id in seen_ids:
            raise DatasetLeakageError(
                f"Duplicate sample id {sample.id!r} across splits "
                f"({seen_ids[sample.id]} vs {sample.split})."
            )
        seen_ids[sample.id] = sample.split

        image_file = manifest.resolve_image_path(sample)
        actual_sha256 = hashlib.sha256(image_file.read_bytes()).hexdigest()
        if actual_sha256 != sample.sha256:
            raise DatasetIntegrityError(
                f"SHA-256 mismatch for {sample.id} ({image_file}): "
                f"expected {sample.sha256}, got {actual_sha256}."
            )

        splits = split_by_sha256.setdefault(actual_sha256, set())
        splits.add(sample.split)
        if len(splits) > 1:
            raise DatasetLeakageError(
                f"Image SHA-256 {actual_sha256} appears in multiple splits ({sorted(splits)})."
            )

    return manifest
