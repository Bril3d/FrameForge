import hashlib
import io
import uuid
from pathlib import Path

import pytest
from PIL import Image

from app.core.errors import AppError
from app.domain.assets import (
    build_normalized_object_key,
    build_raw_upload_object_key,
    sanitize_filename,
    validate_object_key,
)
from app.vision.normalize import ImageValidationError, normalize_raster_image_file


def _make_animated_gif_bytes() -> bytes:
    buf = io.BytesIO()
    frames = [
        Image.new("RGB", (20, 20), (255, 0, 0)),
        Image.new("RGB", (20, 20), (0, 255, 0)),
    ]
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=50, loop=0)
    return buf.getvalue()


def _make_animated_webp_bytes() -> bytes:
    buf = io.BytesIO()
    frames = [
        Image.new("RGBA", (24, 24), (15, 82, 186, 255)),
        Image.new("RGBA", (24, 24), (14, 124, 71, 255)),
    ]
    frames[0].save(
        buf,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=50,
        loop=0,
    )
    return buf.getvalue()


def _make_exif_rotated_jpeg_bytes(width: int = 80, height: int = 40, orientation: int = 6) -> bytes:
    """Create a JPEG with EXIF orientation tag (6 = 90 deg CW -> output dims swap)."""
    img = Image.new("RGB", (width, height), (15, 82, 186))
    exif = Image.Exif()
    exif[274] = orientation  # Orientation tag
    exif[271] = "TestCameraMaker"  # Make tag that must be stripped
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_object_key_validation_enforces_prefix_and_blocks_traversal() -> None:
    project_id = uuid.uuid4()
    asset_id = uuid.uuid4()
    raw_key = build_raw_upload_object_key(project_id, asset_id)
    assert raw_key.startswith(f"uploads/{project_id}/{asset_id}/")
    assert validate_object_key(raw_key, expected_prefix="uploads") == raw_key

    norm_key = build_normalized_object_key(project_id, asset_id, "a" * 64)
    assert norm_key.startswith(f"normalized/{project_id}/{asset_id}/")
    assert validate_object_key(norm_key, expected_prefix="normalized") == norm_key

    for unsafe in [
        "",
        "/uploads/leading-slash",
        "uploads/../secrets/key",
        "uploads\\backslash\\key",
        "uploads/foo?X-Amz-Signature=abc",
        "http://evil.example/uploads/key",
        "unknown-prefix/abc/def",
        "uploads/nul\x00byte",
    ]:
        with pytest.raises(AppError):
            validate_object_key(unsafe, expected_prefix="uploads")


def test_sanitize_filename_strips_paths_and_rejects_empty() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Users\\demo\\capture 01.png") == "capture 01.png"
    with pytest.raises(AppError):
        sanitize_filename("   ")


def test_normalize_exif_orientation_and_strips_metadata(tmp_path: Path) -> None:
    src = tmp_path / "exif.jpg"
    dest = tmp_path / "out.png"
    src.write_bytes(_make_exif_rotated_jpeg_bytes(width=80, height=40, orientation=6))

    result = normalize_raster_image_file(
        src,
        dest,
        max_width=4096,
        max_height=4096,
        max_pixels=16_000_000,
    )

    assert result.detected_mime_type == "image/jpeg"
    assert result.width == 40
    assert result.height == 80
    assert result.orientation_normalized is True
    assert result.exif_stripped is True
    assert result.color_mode == "RGB"
    assert result.byte_size == dest.stat().st_size
    assert result.checksum_sha256 == hashlib.sha256(dest.read_bytes()).hexdigest()

    with Image.open(dest) as normalized:
        assert normalized.format == "PNG"
        assert normalized.size == (40, 80)
        assert normalized.mode == "RGB"
        assert len(normalized.getexif()) == 0
        assert "exif" not in normalized.info


def test_normalize_rejects_svg_and_animated_images(tmp_path: Path) -> None:
    svg_file = tmp_path / "fake.png"
    svg_file.write_bytes(
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
    )
    with pytest.raises(ImageValidationError) as svg_exc:
        normalize_raster_image_file(
            svg_file,
            tmp_path / "svg_out.png",
            max_width=4096,
            max_height=4096,
            max_pixels=16_000_000,
        )
    assert svg_exc.value.error_code == "unsupported_image_format"

    gif_file = tmp_path / "anim.gif"
    gif_file.write_bytes(_make_animated_gif_bytes())
    with pytest.raises(ImageValidationError) as gif_exc:
        normalize_raster_image_file(
            gif_file,
            tmp_path / "gif_out.png",
            max_width=4096,
            max_height=4096,
            max_pixels=16_000_000,
        )
    assert gif_exc.value.error_code in {"unsupported_image_format", "animated_image_rejected"}

    webp_file = tmp_path / "anim.webp"
    webp_file.write_bytes(_make_animated_webp_bytes())
    with pytest.raises(ImageValidationError) as webp_exc:
        normalize_raster_image_file(
            webp_file,
            tmp_path / "webp_out.png",
            max_width=4096,
            max_height=4096,
            max_pixels=16_000_000,
        )
    assert webp_exc.value.error_code == "animated_image_rejected"


def test_normalize_rejects_malformed_and_oversized_dimensions(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"\x89PNG\r\n\x1a\nnot-valid-png-chunks")
    with pytest.raises(ImageValidationError) as corrupt_exc:
        normalize_raster_image_file(
            corrupt,
            tmp_path / "corrupt_out.png",
            max_width=4096,
            max_height=4096,
            max_pixels=16_000_000,
        )
    assert corrupt_exc.value.error_code == "malformed_image"

    too_wide = tmp_path / "wide.png"
    Image.new("RGB", (600, 100), (1, 2, 3)).save(too_wide, format="PNG")
    with pytest.raises(ImageValidationError) as dim_exc:
        normalize_raster_image_file(
            too_wide,
            tmp_path / "wide_out.png",
            max_width=500,
            max_height=500,
            max_pixels=16_000_000,
        )
    assert dim_exc.value.error_code == "image_dimensions_exceeded"

    too_many_pixels = tmp_path / "pixels.png"
    Image.new("RGB", (100, 100), (1, 2, 3)).save(too_many_pixels, format="PNG")
    with pytest.raises(ImageValidationError) as pix_exc:
        normalize_raster_image_file(
            too_many_pixels,
            tmp_path / "pixels_out.png",
            max_width=500,
            max_height=500,
            max_pixels=5_000,
        )
    assert pix_exc.value.error_code == "image_dimensions_exceeded"
