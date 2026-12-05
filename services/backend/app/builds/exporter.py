from __future__ import annotations

import io
import zipfile
from pathlib import PurePosixPath

DEFAULT_MAX_EXPORT_FILE_BYTES = 1024 * 1024
DEFAULT_MAX_EXPORT_TOTAL_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_EXPORT_FILES = 64

_EXCLUDED_EXPORT_DIRS = frozenset(
    {
        "node_modules",
        ".git",
        ".vite",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
    }
)
_FORBIDDEN_FILENAMES = frozenset(
    {
        ".env",
        "build.log",
        "con",
        "prn",
        "aux",
        "nul",
        "com1",
        "lpt1",
    }
)
_FORBIDDEN_EXTENSIONS = frozenset({".pem", ".key", ".p12", ".pfx", ".log"})
_ALLOWED_EXPORT_EXTENSIONS = frozenset({".json", ".ts", ".tsx", ".css", ".html", ".md"})


class ExportSecurityError(ValueError):
    """Raised when an export archive candidate fails path, secret, or size hygiene."""


def validate_export_member_path(raw_path: str) -> str:
    """Validate relative archive member paths, blocking secrets, caches, logs, and traversal."""
    if not raw_path or "\x00" in raw_path or "\\" in raw_path or raw_path.startswith("/"):
        raise ExportSecurityError(f"Unsafe ZIP archive path: {raw_path!r}")
    pure = PurePosixPath(raw_path)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ExportSecurityError(f"Path traversal rejected in export: {raw_path!r}")
    if ":" in pure.parts[0]:
        raise ExportSecurityError(f"Drive prefix rejected in export: {raw_path!r}")

    for part in pure.parts[:-1]:
        lowered_dir = part.lower()
        if lowered_dir in _EXCLUDED_EXPORT_DIRS or lowered_dir.startswith("."):
            raise ExportSecurityError(f"Excluded directory in ZIP export: {raw_path!r}")

    filename = pure.name.lower()
    if filename in _FORBIDDEN_FILENAMES or filename.startswith(".env"):
        raise ExportSecurityError(f"Forbidden file in ZIP export: {raw_path!r}")

    ext = pure.suffix.lower()
    if ext in _FORBIDDEN_EXTENSIONS or ext not in _ALLOWED_EXPORT_EXTENSIONS:
        raise ExportSecurityError(f"Disallowed file extension in ZIP export: {raw_path!r}")
    return pure.as_posix()


def build_safe_zip_bytes(
    files: dict[str, bytes],
    *,
    max_file_bytes: int = DEFAULT_MAX_EXPORT_FILE_BYTES,
    max_total_bytes: int = DEFAULT_MAX_EXPORT_TOTAL_BYTES,
    max_files: int = DEFAULT_MAX_EXPORT_FILES,
) -> tuple[bytes, list[str]]:
    """Build a deterministic ZIP archive containing strictly validated project files."""
    if not files:
        raise ExportSecurityError("Export cannot be created from an empty file set.")
    if len(files) > max_files:
        raise ExportSecurityError("Export exceeds maximum allowed file count.")

    validated_entries: list[tuple[str, bytes]] = []
    total_bytes = 0
    for raw_path, payload in sorted(files.items()):
        rel_path = validate_export_member_path(raw_path)
        if not isinstance(payload, bytes):
            raise ExportSecurityError(f"Invalid payload type for {rel_path!r}")
        if len(payload) > max_file_bytes:
            raise ExportSecurityError(f"File exceeds export byte cap: {rel_path!r}")
        total_bytes += len(payload)
        if total_bytes > max_total_bytes:
            raise ExportSecurityError("Export uncompressed total exceeds allowed budget.")
        validated_entries.append((rel_path, payload))

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, payload in validated_entries:
            info = zipfile.ZipInfo(filename=rel_path, date_time=(1980, 1, 1, 0, 0, 0))
            # Regular file 0644 permissions without symlink mode bits
            info.external_attr = (0o100644 & 0xFFFF) << 16
            zf.writestr(info, payload)

    return buffer.getvalue(), [name for name, _ in validated_entries]
