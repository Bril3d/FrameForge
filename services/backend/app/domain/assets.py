import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError

AllowedRasterMime = Literal["image/png", "image/jpeg", "image/webp"]

ALLOWED_RASTER_MIME_TYPES: tuple[str, ...] = ("image/png", "image/jpeg", "image/webp")
FORMAT_TO_MIME: dict[str, AllowedRasterMime] = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
}

ALLOWED_OBJECT_KEY_PREFIXES: tuple[str, ...] = (
    "uploads",
    "normalized",
    "generated",
    "artifacts",
    "exports",
)

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9._ -]+")


def sanitize_filename(filename: str) -> str:
    """Extract a safe basename for display metadata; never used in object keys."""
    normalized = filename.replace("\\", "/").strip()
    basename = normalized.rsplit("/", 1)[-1].strip()
    cleaned = _UNSAFE_FILENAME_CHARS_RE.sub("_", basename).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        raise AppError("Invalid filename.", error_code="invalid_filename")
    return cleaned[:160]


def validate_object_key(key: str, *, expected_prefix: str | None = None) -> str:
    """Verify object storage key stays within allowlisted prefixes and has no traversal."""
    if not key or len(key) > 512:
        raise AppError("Invalid object key length.", error_code="invalid_object_key")
    if key.startswith("/") or "\\" in key or "://" in key or "?" in key or "#" in key:
        raise AppError("Unsafe object key characters.", error_code="invalid_object_key")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in key):
        raise AppError(
            "Control characters are forbidden in object keys.",
            error_code="invalid_object_key",
        )

    segments = key.split("/")
    if any(seg in {"", ".", ".."} for seg in segments):
        raise AppError(
            "Path traversal segments are forbidden in object keys.",
            error_code="invalid_object_key",
        )
    if any(not _SAFE_SEGMENT_RE.match(seg) for seg in segments):
        raise AppError(
            "Object key segment contains disallowed characters.",
            error_code="invalid_object_key",
        )

    prefix = segments[0]
    if prefix not in ALLOWED_OBJECT_KEY_PREFIXES:
        raise AppError("Object key prefix is not allowlisted.", error_code="invalid_object_key")
    if expected_prefix is not None and prefix != expected_prefix:
        raise AppError("Unexpected object key prefix.", error_code="invalid_object_key")
    return key


def build_raw_upload_object_key(project_id: UUID, asset_id: UUID) -> str:
    """Construct immutable server-assigned key prefix for raw screenshot uploads."""
    return validate_object_key(
        f"uploads/{project_id}/{asset_id}/original",
        expected_prefix="uploads",
    )


def build_normalized_object_key(project_id: UUID, asset_id: UUID, sha256_hex: str) -> str:
    """Construct immutable key for EXIF-stripped, normalized PNG assets."""
    return validate_object_key(
        f"normalized/{project_id}/{asset_id}/{sha256_hex[:16]}.png",
        expected_prefix="normalized",
    )


class UploadIntentCreate(BaseModel):
    """Request payload to issue a short-lived presigned upload URL for a screenshot."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    project_id: UUID
    filename: str = Field(min_length=1, max_length=255)
    content_type: AllowedRasterMime
    byte_size: int = Field(ge=1)


class UploadIntentResponse(BaseModel):
    """Short-lived direct-to-object-storage presigned upload contract."""

    asset_id: UUID
    project_id: UUID
    object_key: str
    upload_url: str
    upload_method: Literal["PUT"] = "PUT"
    required_headers: dict[str, str]
    expires_at: datetime
    max_bytes: int


class AssetResponse(BaseModel):
    """Persisted asset metadata and optional short-lived normalized preview URL."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    owner_id: UUID
    object_key: str
    original_filename: str | None = None
    mime_type: str
    byte_size: int
    width: int | None = None
    height: int | None = None
    checksum_sha256: str | None = None
    normalized_object_key: str | None = None
    normalized_mime_type: str | None = None
    normalized_byte_size: int | None = None
    color_mode: str | None = None
    exif_stripped: bool = False
    orientation_normalized: bool = False
    processing_status: str
    error_code: str | None = None
    preview_url: str | None = None
    created_at: datetime
    updated_at: datetime


class AssetListResponse(BaseModel):
    """List of assets belonging to an owned project."""

    items: list[AssetResponse]
    total: int
