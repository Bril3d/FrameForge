import hashlib
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo

from app.core.errors import UnprocessableEntityError
from app.domain.assets import FORMAT_TO_MIME, AllowedRasterMime


class ImageValidationError(UnprocessableEntityError):
    """Raised when decoded image bytes violate format, integrity, or size policies."""

    def __init__(self, detail: str, *, error_code: str) -> None:
        super().__init__(detail, error_code=error_code)


@dataclass(frozen=True, slots=True)
class NormalizedImageInfo:
    """Metadata produced after decoding, validating, and normalizing a raster asset."""

    detected_mime_type: AllowedRasterMime
    normalized_mime_type: AllowedRasterMime
    width: int
    height: int
    byte_size: int
    checksum_sha256: str
    color_mode: str
    exif_stripped: bool
    orientation_normalized: bool


def _looks_like_svg(source_path: Path) -> bool:
    with source_path.open("rb") as handle:
        head = handle.read(512).lstrip().lower()
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:].lstrip()
    return head.startswith((b"<svg", b"<?xml", b"<!doctype svg")) or b"<svg" in head[:256]


def _file_sha256(path: Path) -> tuple[int, str]:
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            total += len(chunk)
            hasher.update(chunk)
    return total, hasher.hexdigest()


def normalize_raster_image_file(
    source_path: Path,
    dest_path: Path,
    *,
    max_width: int,
    max_height: int,
    max_pixels: int,
) -> NormalizedImageInfo:
    """Decode and validate an untrusted image file, transpose EXIF orientation, strip metadata,
    normalize color mode, and write a clean PNG to `dest_path`.
    """
    if _looks_like_svg(source_path):
        raise ImageValidationError(
            "SVG images are not supported in the MVP.",
            error_code="unsupported_image_format",
        )

    try:
        try:
            with Image.open(source_path) as probe:
                fmt = (probe.format or "").upper()
                if fmt not in FORMAT_TO_MIME:
                    raise ImageValidationError(
                        "Only PNG, JPEG, and WebP raster screenshots are supported.",
                        error_code="unsupported_image_format",
                    )

                if (
                    bool(getattr(probe, "is_animated", False))
                    or int(getattr(probe, "n_frames", 1)) > 1
                ):
                    raise ImageValidationError(
                        "Animated images are rejected for the MVP.",
                        error_code="animated_image_rejected",
                    )

                width, height = probe.size
                if (
                    width <= 0
                    or height <= 0
                    or width > max_width
                    or height > max_height
                    or (width * height) > max_pixels
                ):
                    raise ImageValidationError(
                        f"Image dimensions ({width}x{height}) exceed allowed limits.",
                        error_code="image_dimensions_exceeded",
                    )

                detected_mime = FORMAT_TO_MIME[fmt]

            # Strict structural verification before loading full pixel buffer
            with Image.open(source_path) as verifier:
                verifier.verify()

            with Image.open(source_path) as img:
                img.load()
                exif = img.getexif()
                raw_orientation = int(exif.get(274, 1)) if exif else 1
                orientation_normalized = raw_orientation != 1
                had_metadata = bool(exif) or bool(
                    set(img.info.keys()) - {"gamma", "chromaticity", "srgb"}
                )

                transposed = ImageOps.exif_transpose(img)
                if transposed is not img:
                    img.close()

                target_mode = (
                    "RGBA"
                    if transposed.mode in {"RGBA", "LA", "PA"}
                    or (transposed.mode == "P" and "transparency" in transposed.info)
                    else "RGB"
                )
                converted = (
                    transposed
                    if transposed.mode == target_mode
                    else transposed.convert(target_mode)
                )
                if converted is not transposed:
                    transposed.close()

                # Write freshly encoded PNG with empty metadata to guarantee zero EXIF/ICC remnants
                clean_info = PngInfo()
                converted.save(
                    dest_path,
                    format="PNG",
                    pnginfo=clean_info,
                    optimize=False,
                )
                final_width, final_height = converted.size
                converted.close()

        except ImageValidationError:
            raise
        except Image.DecompressionBombError as exc:
            raise ImageValidationError(
                "Image pixel count exceeds safety limit.",
                error_code="image_dimensions_exceeded",
            ) from exc
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError) as exc:
            raise ImageValidationError(
                "Uploaded file could not be decoded as a valid raster image.",
                error_code="malformed_image",
            ) from exc
    except Exception:
        raise

    out_bytes, sha256_hex = _file_sha256(dest_path)
    return NormalizedImageInfo(
        detected_mime_type=detected_mime,
        normalized_mime_type="image/png",
        width=final_width,
        height=final_height,
        byte_size=out_bytes,
        checksum_sha256=sha256_hex,
        color_mode=target_mode,
        exif_stripped=had_metadata or orientation_normalized or detected_mime == "image/jpeg",
        orientation_normalized=orientation_normalized,
    )
